"""Run trusted replay scenarios in disposable POSIX worker processes."""
import asyncio
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import sysconfig
import time
from tempfile import TemporaryDirectory, TemporaryFile

from ._redaction import key_set
from .scenario import _prepare_suite, _report, resolve_agent, run_suite, run_suite_async


# -I excludes the caller's cwd, environment-based Python paths and user site.
# Load this copy of the runner before making the explicit agent root importable.
_BOOT = (
    "import sys; sys.path.insert(len(sys.path) if sys.flags.no_site else 0, sys.argv[1]); "
    "from agentblackbox.isolation import _worker; _worker(int(sys.argv[2]))"
)
_REASONS = {"pass", "agent_error", "policy_violation", "unhandled_boundary_failure",
            "divergence", "output_mismatch", "agent_load_error", "worker_restrictions_unavailable"}


def _worker(report_fd):
    os.set_inheritable(report_fd, False)
    request = json.load(sys.stdin)
    with os.fdopen(report_fd, "w", encoding="ascii") as output:
        if request["restricted"]:
            sys.stdin.close()
            try:
                from ._linux_worker import restrict_worker
                restrict_worker(request["root"], request["site_dirs"])
            except (OSError, ImportError, AttributeError, ValueError):
                json.dump(["worker_restrictions_unavailable", 0], output)
                return
            sys.path.extend(request["site_dirs"])
        sys.path.insert(0, request["root"])
        try:
            agent = resolve_agent(request["agent"])
            if not callable(agent):
                raise TypeError("Expected a callable agent")
        except Exception:
            summary = ["agent_load_error", 0]
        else:
            suite = {"schema": 1, "scenarios": [request["scenario"]]}
            keys = request["keys"]
            if request["async"]:
                report = asyncio.run(run_suite_async(suite, agent, redact_keys=keys))
            else:
                report = run_suite(suite, agent, redact_keys=keys)
            case = report["results"][0]
            summary = [case["reason"], case["consumed"]]
        json.dump(summary, output)


def _wait_for_exit(pid, timeout):
    # Keep the leader waitable until its group is cleaned up. This prevents
    # accidentally signalling a reused PID when an agent exits before its children.
    deadline = time.monotonic() + timeout
    flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
    while os.waitid(os.P_PID, pid, flags) is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(remaining, 0.02))
    return True


def _run_worker(request, timeout):
    with TemporaryDirectory(prefix="agentblackbox-") as workdir, TemporaryFile() as report, TemporaryFile() as fixture:
        command = [sys.executable, "-I", "-B", "-c", _BOOT, str(Path(__file__).resolve().parent.parent),
                   str(report.fileno())]
        if request["restricted"]:
            command.insert(2, "-S")  # Avoid site hooks before the policy is active.
        env = {"HOME": workdir, "TMPDIR": workdir, "PATH": os.defpath}
        fixture.write(json.dumps(request, allow_nan=False).encode("ascii"))
        fixture.seek(0)
        with subprocess.Popen(command, cwd=workdir, env=env, start_new_session=True,
                              pass_fds=(report.fileno(),), stdin=fixture,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as worker:
            try:
                finished = _wait_for_exit(worker.pid, timeout)
            finally:
                try:
                    os.killpg(worker.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                worker.wait()
            if not finished:
                return "worker_timeout", None
            if worker.returncode:
                return "worker_error", None

        # Only accept a small status record. Never forward child diagnostics.
        report.seek(0)
        payload = report.read(129)
        if len(payload) <= 128:
            try:
                reason, consumed = json.loads(payload)
                if (reason in _REASONS and type(consumed) is int and
                        0 <= consumed <= len(request["scenario"]["calls"]) and
                        (reason != "pass" or consumed == len(request["scenario"]["calls"]))):
                    return reason, consumed
            except (TypeError, ValueError):
                pass
        return "worker_error", None


def run_suite_isolated(suite, agent, *, timeout=30, async_agent=False, agent_root=None,
                       redact_keys=(), restricted=True):
    """Run each case in a fresh worker, requiring kernel restrictions by default."""
    if os.name != "posix" or not hasattr(os, "waitid") or not hasattr(os, "WNOWAIT"):
        raise RuntimeError("Isolated replay requires POSIX process groups and waitid")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    if type(agent) is not str or agent.count(":") != 1 or not all(agent.split(":")):
        raise ValueError("Use a trusted module:function reference")
    root = Path.cwd() if agent_root is None else Path(agent_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("agent_root must be a directory")
    if type(restricted) is not bool:
        raise TypeError("restricted must be a boolean")
    site_dirs = []
    if restricted:
        candidates = {sysconfig.get_path(key) for key in ("purelib", "platlib")}
        site_dirs = sorted(path for path in candidates if Path(path).is_dir())
    keys = key_set(redact_keys)
    cases = _prepare_suite(suite, keys)["scenarios"]
    results = []
    for case in cases:
        request = {"scenario": case, "root": str(root), "agent": agent,
                   "async": async_agent, "keys": sorted(keys), "restricted": restricted, "site_dirs": site_dirs}
        reason, consumed = _run_worker(request, timeout)
        results.append({"name": case["name"], "passed": reason == "pass", "reason": reason,
                        "consumed": consumed, "expected_calls": len(case["calls"])})
    return _report(results)
