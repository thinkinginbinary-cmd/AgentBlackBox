import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agentblackbox.isolation import _worker, run_suite_isolated


SUITE = {"schema": 1, "scenarios": [
    {"name": "offline", "calls": [{"name": "read", "input": {}, "output": "ok"}],
     "expect": {"output": "ok"}}
]}


class WorkerPolicySetupTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "requires Linux")
    def test_setup_failure_reports_before_resolving_agent(self):
        request = {"restricted": True, "root": "/unused", "site_dirs": []}
        with tempfile.TemporaryFile() as report, patch("sys.stdin", io.StringIO(json.dumps(request))):
            with patch("agentblackbox._linux_worker.restrict_worker", side_effect=OSError("unavailable")), \
                    patch("agentblackbox.isolation.resolve_agent") as resolve:
                with patch("agentblackbox.isolation._cap_resource"):
                    _worker(os.dup(report.fileno()))
            resolve.assert_not_called()
            report.seek(0)
            self.assertEqual(json.load(report), ["worker_restrictions_unavailable", 0])

    @unittest.skipUnless(sys.platform == "linux", "requires Linux")
    def test_network_filter_independently_of_landlock(self):
        # Install the irreversible filter in a child. Exercise asyncio's own wakeup
        # channel as well as network and named UNIX socket construction.
        source = """
import asyncio, socket
from agentblackbox._linux_worker import _libseccomp, _restrict_syscalls
try:
    lib = _libseccomp()
except OSError:
    raise SystemExit(77)
_restrict_syscalls(lib)
for family, kind in [(socket.AF_INET, socket.SOCK_STREAM), (socket.AF_INET6, socket.SOCK_DGRAM),
                     (socket.AF_UNIX, socket.SOCK_STREAM)]:
    try:
        with socket.socket(family, kind):
            raise AssertionError("socket creation unexpectedly permitted")
    except PermissionError:
        pass
async def wake():
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    loop.call_soon_threadsafe(future.set_result, True)
    assert await asyncio.wait_for(future, 1)
asyncio.run(wake())
"""
        check = subprocess.run([sys.executable, "-c", source], capture_output=True, text=True, timeout=10)
        if check.returncode == 77 and not os.environ.get("ABB_REQUIRE_RESTRICTED_WORKERS"):
            self.skipTest("libseccomp.so.2 unavailable")
        self.assertEqual(check.returncode, 0, check.stderr)


@unittest.skipUnless(sys.platform == "linux", "requires Linux worker restrictions")
class RestrictedWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "probe.py").write_text('def agent(box): return box.call("read", {})')
            report = run_suite_isolated(SUITE, "probe:agent", agent_root=directory)
        reason = report["results"][0]["reason"]
        if reason == "worker_restrictions_unavailable" and not os.environ.get("ABB_REQUIRE_RESTRICTED_WORKERS"):
            raise unittest.SkipTest("Host cannot enforce Landlock ABI 3 and seccomp")
        if not report["passed"]:
            raise AssertionError(f"Restricted worker preflight failed: {reason}")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.parent = Path(directory.name)
        self.root = self.parent / "agents"
        self.root.mkdir()
        self.agent = self.root / "sample.py"

    def run_agent(self, source, **options):
        self.agent.write_text(source)
        report = run_suite_isolated(SUITE, "sample:agent", agent_root=self.root, **options)
        self.assertTrue(report["passed"], report)

    def test_filesystem_permissions_apply_during_import_and_execution(self):
        private = self.parent / "private.txt"
        private.write_text("parent fixture")
        (self.root / "linked.txt").symlink_to(private)
        readonly = self.root / "data.txt"
        readonly.write_text("allowed input")
        (self.root / "helper.py").write_text("result = 'ok'")
        self.run_agent(f"""
import errno
from pathlib import Path
import helper
def denied(operation):
    try:
        operation()
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
            return
        raise
    raise AssertionError("operation unexpectedly permitted")
private = Path({str(private)!r})
source = Path(__file__).with_name("data.txt")
denied(private.read_text)
denied(source.with_name("linked.txt").read_text)
denied(lambda: private.write_text("changed"))
denied(lambda: source.write_text("changed"))
def agent(box):
    assert source.read_text() == "allowed input"
    scratch = Path("work")
    scratch.mkdir()
    item = scratch / "output"
    item.write_text("scratch value")
    assert item.read_text() == "scratch value"
    item.unlink()
    scratch.rmdir()
    denied(lambda: source.unlink())
    assert box.call("read", {{}}) == helper.result
    return helper.result
""")
        self.assertEqual(private.read_text(), "parent fixture")
        self.assertEqual(readonly.read_text(), "allowed input")

    def test_async_cli_with_network_denied_before_agent_import_completes(self):
        self.agent.write_text("""
import asyncio, socket
for family, kind in ((socket.AF_INET, socket.SOCK_STREAM), (socket.AF_INET6, socket.SOCK_DGRAM),
                     (socket.AF_UNIX, socket.SOCK_STREAM)):
    try:
        with socket.socket(family, kind):
            raise AssertionError("socket creation unexpectedly permitted")
    except PermissionError:
        pass

async def agent(box):
    await asyncio.sleep(0)
    return await box.call("read", {})
""")
        fixture = self.parent / "suite.json"
        fixture.write_text(json.dumps(SUITE))
        run = subprocess.run([sys.executable, "-m", "agentblackbox.scenario", str(fixture),
                              "--agent", "sample:agent", "--agent-root", str(self.root),
                              "--isolated", "--async-agent"], capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertTrue(json.loads(run.stdout)["passed"])
