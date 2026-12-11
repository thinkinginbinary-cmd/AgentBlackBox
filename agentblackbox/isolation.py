"""Run trusted replay scenarios in disposable POSIX worker processes."""
import asyncio
from contextlib import contextmanager
import errno
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import sysconfig
import time
from tempfile import TemporaryDirectory

from ._redaction import key_set
from .scenario import _prepare_suite, _report, _run_async_case, _run_case, resolve_agent


# -I excludes the caller's cwd, environment-based Python paths and user site.
# Load this copy of the runner before making the explicit agent root importable.
_BOOT = (
    "import sys; sys.path.insert(len(sys.path) if sys.flags.no_site else 0, sys.argv[1]); "
    "from agentblackbox.isolation import _worker_main; _worker_main()"
)
_REASONS = {"pass", "unsafe_retry", "unexpected_side_effect", "agent_error", "policy_violation", "unhandled_boundary_failure",
            "divergence", "output_mismatch", "agent_load_error", "worker_restrictions_unavailable",
            "worker_memory_limit", "worker_disk_limit"}
_MIB = 1024 * 1024
_DEFAULT_MEMORY_MIB = 256
_DEFAULT_DISK_MIB = 64


def _limit_bytes(value, name):
    if type(value) is not int or not 1 <= value <= sys.maxsize // _MIB:
        raise ValueError(f"{name} must be a positive, representable MiB count")
    return value * _MIB


def _cap_resource(resource_id, requested):
    import resource
    inherited = resource.getrlimit(resource_id)
    limit = min([requested] + [n for n in inherited if n != resource.RLIM_INFINITY])
    resource.setrlimit(resource_id, (limit, limit))
    return limit


def _worker_main():
    # A pipe bounds the status channel even when the agent exhausts scratch.
    # Keep ordinary agent stdout/stderr discarded. Mark successful launcher entry.
    fd = os.dup(1)
    os.dup2(2, 1)
    os.write(fd, b"!")
    _worker(fd, int(sys.argv[2]), int(sys.argv[3]))


def _worker(report_fd, memory_bytes=0, disk_bytes=0):
    import resource

    def classify_error(exc):
        number = exc.errno if isinstance(exc, OSError) else None
        if memory_bytes and (isinstance(exc, MemoryError) or number == errno.ENOMEM):
            return "worker_memory_limit"
        if disk_bytes and number in (errno.ENOSPC, errno.EFBIG, errno.EDQUOT):
            return "worker_disk_limit"
        return None

    os.set_inheritable(report_fd, False)
    try:
        try:
            _cap_resource(resource.RLIMIT_CORE, 0)
            if memory_bytes:
                ceiling = _cap_resource(resource.RLIMIT_AS, memory_bytes)
                if sys.platform == "linux":
                    pages = int(Path("/proc/self/statm").read_bytes().split()[0])
                    if pages * os.sysconf("SC_PAGE_SIZE") > ceiling:
                        os.write(report_fd, b'["worker_memory_limit",0]')
                        return
            if disk_bytes:
                _cap_resource(resource.RLIMIT_FSIZE, disk_bytes)
                volume = os.statvfs(".")
                if not 0 < volume.f_blocks * volume.f_frsize <= disk_bytes:
                    raise ValueError("Scratch capacity exceeds configured limit")
        except (OSError, AttributeError, ValueError, OverflowError) as exc:
            if classify_error(exc) == "worker_memory_limit":
                os.write(report_fd, b'["worker_memory_limit",0]')
                return
            os.write(report_fd, b'["worker_restrictions_unavailable",0]')
            return
        request = json.load(sys.stdin)
        if request["restricted"]:
            sys.stdin.close()
            try:
                from ._linux_worker import restrict_worker
                restrict_worker(request["root"], request["site_dirs"])
            except (OSError, ImportError, AttributeError, ValueError) as exc:
                if classify_error(exc) == "worker_memory_limit":
                    os.write(report_fd, b'["worker_memory_limit",0]')
                    return
                os.write(report_fd, b'["worker_restrictions_unavailable",0]')
                return
            sys.path.extend(request["site_dirs"])
        sys.path.insert(0, request["root"])
        try:
            agent = resolve_agent(request["agent"])
            if not callable(agent):
                raise TypeError("Expected a callable agent")
        except Exception as exc:
            summary = [classify_error(exc) or "agent_load_error", 0]
        else:
            result = {}
            args = (request["scenario"], agent, None, result, frozenset(request["keys"]), classify_error)
            if request["async"]:
                asyncio.run(_run_async_case(*args))
            else:
                _run_case(*args)
            summary = [result["reason"], result["consumed"]]
        os.write(report_fd, json.dumps(summary).encode("ascii"))
    except MemoryError:
        if not memory_bytes:
            raise
        # A literal can be sent even when fixture decoding or reporting cannot
        # allocate another object. The exact cursor may be unavailable.
        os.write(report_fd, b'["worker_memory_limit",null]')
    finally:
        os.close(report_fd)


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


@contextmanager
def _fixture_input(request, workdir):
    # The worker may inherit only a read-only descriptor to the parent file.
    path = Path(workdir, "fixture")
    with path.open("x", encoding="ascii") as stream:
        json.dump(request, stream, allow_nan=False)
    with path.open("rb") as stream:
        path.unlink()
        yield stream


def _run_worker(request, timeout, memory_bytes, disk_bytes):
    with TemporaryDirectory(prefix="agentblackbox-") as workdir, _fixture_input(request, workdir) as fixture:
        command = [sys.executable, "-I", "-B", "-c", _BOOT, str(Path(__file__).resolve().parent.parent),
                   str(memory_bytes), str(disk_bytes)]
        if request["restricted"]:
            command.insert(2, "-S")  # Avoid site hooks before the policy is active.
            launcher = shutil.which("bwrap", path=os.defpath)
            if not launcher:
                return "worker_restrictions_unavailable", 0
            # The mount exists only in this worker namespace and disappears on
            # exit (including timeout/SIGKILL). All scratch files share its blocks.
            command = [launcher, "--unshare-user", "--die-with-parent", "--cap-drop", "ALL",
                       "--ro-bind", "/", "/", "--size", str(disk_bytes), "--tmpfs", workdir,
                       "--chdir", workdir, "--", *command]
        env = {"HOME": workdir, "TMPDIR": workdir, "PATH": os.defpath}
        try:
            worker = subprocess.Popen(command, cwd=workdir, env=env, start_new_session=True,
                                      stdin=fixture, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            if request["restricted"]:
                return "worker_restrictions_unavailable", 0
            raise
        with worker:
            owns_leader = True
            try:
                finished = _wait_for_exit(worker.pid, timeout)
            except ChildProcessError:
                # An external reaper consumed the leader. Its numeric group ID
                # may be reused once the last group member exits.
                owns_leader = False
                return "worker_error", None
            finally:
                if owns_leader:
                    try:
                        os.killpg(worker.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    worker.wait()
            if not finished:
                return "worker_timeout", None
            os.set_blocking(worker.stdout.fileno(), False)
            payload = worker.stdout.read(130) or b""
            if request["restricted"] and not payload.startswith(b"!"):
                return "worker_restrictions_unavailable", 0
            if worker.returncode:
                return "worker_error", None

        if payload.startswith(b"!") and len(payload) <= 129:
            payload = payload[1:]
            try:
                reason, consumed = json.loads(payload)
                if reason == "worker_memory_limit" and consumed is None:
                    return reason, None
                if (reason in _REASONS and type(consumed) is int and
                        0 <= consumed <= len(request["scenario"]["calls"]) and
                        (reason != "pass" or consumed == len(request["scenario"]["calls"]))):
                    return reason, consumed
            except (TypeError, ValueError):
                pass
        return "worker_error", None


def run_suite_isolated(suite, agent, *, timeout=30, async_agent=False, agent_root=None,
                       redact_keys=(), restricted=True, memory_mib=None, disk_mib=None):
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
    if disk_mib is not None and not restricted:
        raise ValueError("Aggregate disk limits require restricted replay")
    if restricted:
        memory_mib = _DEFAULT_MEMORY_MIB if memory_mib is None else memory_mib
        disk_mib = _DEFAULT_DISK_MIB if disk_mib is None else disk_mib
    memory_bytes = _limit_bytes(memory_mib, "memory_mib") if memory_mib is not None else 0
    disk_bytes = _limit_bytes(disk_mib, "disk_mib") if disk_mib is not None else 0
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
        reason, consumed = _run_worker(request, timeout, memory_bytes, disk_bytes)
        results.append({"name": case["name"], "passed": reason == "pass", "reason": reason,
                        "consumed": consumed, "expected_calls": len(case["calls"])})
    return _report(results)
