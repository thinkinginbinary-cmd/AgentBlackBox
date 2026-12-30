import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from ghoststar.isolation import run_suite_isolated


def suite(*values):
    return {"schema": 1, "scenarios": [
        {"name": f"case-{i}", "calls": [{"name": "read", "input": {}, "output": value}],
         "expect": {"output": value}} for i, value in enumerate(values)
    ]}


@unittest.skipUnless(hasattr(os, "waitid") and hasattr(os, "WNOWAIT"), "requires POSIX waitid")
class IsolationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.module = self.root / "sample_agent.py"

    def execute(self, cases, **options):
        return run_suite_isolated(cases, "sample_agent:agent", agent_root=self.root, restricted=False, **options)

    def test_clean_worker_per_case_and_offline_boundary(self):
        self.module.write_text("""
import os
from pathlib import Path
calls = 0
def agent(box):
    global calls
    calls += 1
    value = box.call("read", {}, lambda: 1/0)
    assert calls == 1 and Path.cwd() == Path.home()
    assert "GHOSTSTAR_PARENT_SECRET" not in os.environ
    assert os.getpid() != value
    with Path("marker").open("x") as stream:
        stream.write("one worker")
    return value
""")
        with patch.dict(os.environ, GHOSTSTAR_PARENT_SECRET="credential"):
            report = self.execute(suite(os.getpid(), os.getpid()))
        self.assertTrue(report["passed"], report)
        self.assertFalse((self.root / "marker").exists())
        self.assertNotIn("sample_agent", sys.modules)

    def test_worker_crash_then_next_case(self):
        self.module.write_text("""
import os
def agent(box):
    value = box.call("read", {})
    if value == "crash":
        os._exit(11)
    return value
""")
        results = self.execute(suite("crash", "continue"))["results"]
        self.assertEqual([r["reason"] for r in results], ["worker_error", "pass"])
        self.assertIsNone(results[0]["consumed"])

    def test_timeout_and_normal_exit_reap_same_group_children(self):
        import fcntl
        lock = self.root / "lock"
        child_code = """import fcntl, sys, time
with open(sys.argv[1], "w") as stream:
    fcntl.flock(stream, fcntl.LOCK_EX)
    print("ready", flush=True)
    time.sleep(30)
"""
        self.module.write_text(f"""
import subprocess, sys, time
from pathlib import Path
def agent(box):
    value = box.call("read", {{}})
    command = [sys.executable, "-c", {child_code!r}, str(Path(__file__).with_name("lock"))]
    child = subprocess.Popen(command, stdout=subprocess.PIPE)
    assert child.stdout.readline().strip() == b"ready"
    if value == "hang":
        time.sleep(30)
    return value
""")
        for value, expected in (("return", "pass"), ("hang", "worker_timeout")):
            with self.subTest(value=value):
                report = self.execute(suite(value), timeout=2 if value == "hang" else 10)
                self.assertEqual(report["results"][0]["reason"], expected)
                with lock.open() as stream:
                    deadline = time.monotonic() + 2
                    while True:
                        try:
                            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                self.fail("Child still holds lock after worker cleanup")
                            time.sleep(0.01)

    def test_async_cli_redaction_and_private_diagnostics(self):
        self.module.write_text("""
import sys
async def agent(box):
    print("secret diagnostic", file=sys.stderr)
    print("secret diagnostic", flush=True)
    value = await box.call("read", {})
    assert value == {"token": "[REDACTED]"}
    return value
""")
        fixture = self.root / "suite.json"
        fixture.write_text(json.dumps(suite({"token": "original credential"})))
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        invocation = subprocess.run([sys.executable, "-m", "ghoststar.scenario", str(fixture),
                                     "--agent", "sample_agent:agent", "--async-agent", "--process-only",
                                     "--redact-key", "token"], cwd=self.root, env=env, capture_output=True,
                                    text=True, check=True)
        self.assertTrue(json.loads(invocation.stdout)["passed"])
        self.assertNotIn("credential", invocation.stdout)
        self.assertNotIn("diagnostic", invocation.stdout + invocation.stderr)

    def test_validate_all_fixtures_before_import(self):
        marker = self.root / "imported"
        self.module.write_text(f"open({str(marker)!r}, 'x').close()")
        data = suite(1, 2)
        del data["scenarios"][1]["expect"]
        with self.assertRaises(ValueError):
            self.execute(data)
        self.assertFalse(marker.exists())

    def test_timeout_must_be_positive_finite(self):
        for timeout in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.execute(suite(1), timeout=timeout)
