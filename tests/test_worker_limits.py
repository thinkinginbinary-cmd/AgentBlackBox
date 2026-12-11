import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agentblackbox.isolation import run_suite_isolated


def cases(*names):
    return {"schema": 1, "scenarios": [
        {"name": name, "calls": [{"name": "which", "input": {}, "output": name}],
         "expect": {"output": name}} for name in names
    ]}


MEMORY_AGENT = """
def agent(box):
    name = box.call("which", {})
    if name == "full":
        payload = bytearray(96 * 1024 * 1024)
    return name
"""


@unittest.skipUnless(sys.platform == "linux", "requires Linux workers")
class WorkerLimitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.module = self.root / "limits_agent.py"

    def run_case(self, source, suite, **kwargs):
        self.module.write_text(source)
        return run_suite_isolated(suite, "limits_agent:agent", agent_root=self.root, **kwargs)

    def test_memory_exhaustion_and_next_worker(self):
        result = self.run_case(MEMORY_AGENT, cases("full", "small"), restricted=False, memory_mib=96)
        self.assertFalse(result["passed"])
        self.assertEqual([(r["reason"], r["consumed"]) for r in result["results"]],
                         [("worker_memory_limit", 1), ("pass", 1)])

    def test_cap_below_interpreter_footprint_fails_before_import(self):
        marker = self.root / "imported"
        report = self.run_case(f"open({str(marker)!r}, 'x').close()", cases("tiny"),
                               restricted=False, memory_mib=1)
        self.assertFalse(marker.exists())
        self.assertEqual(report["results"][0]["reason"], "worker_memory_limit")

    def test_memory_exhaustion_during_import(self):
        source = "import mmap\nregion = mmap.mmap(-1, 96 * 1024 * 1024)\n" + MEMORY_AGENT
        result = self.run_case(source, cases("import"), restricted=False, memory_mib=96)["results"][0]
        self.assertEqual((result["reason"], result["consumed"]), ("worker_memory_limit", 0))

    def test_invalid_budgets_rejected_before_launch(self):
        with patch("agentblackbox.isolation.subprocess.Popen") as launch:
            for option in ("memory_mib", "disk_mib"):
                for value in (0, -1, True, 0.5, sys.maxsize):
                    with self.subTest(option=option, value=value), self.assertRaises(ValueError):
                        self.run_case("", cases("invalid"), **{option: value})
            with self.assertRaises(ValueError):
                self.run_case("", cases("invalid"), restricted=False, disk_mib=2)
            launch.assert_not_called()

    def test_trusted_worker_cannot_raise_inherited_ceiling(self):
        source = """
import resource
from agentblackbox.isolation import _cap_resource
resource.setrlimit(resource.RLIMIT_AS, (128 * 1024**2, 160 * 1024**2))
_cap_resource(resource.RLIMIT_AS, 256 * 1024**2)
assert resource.getrlimit(resource.RLIMIT_AS) == (128 * 1024**2,) * 2
"""
        subprocess.run([sys.executable, "-c", source], check=True, timeout=10)

    def test_missing_scratch_launcher_fails_closed(self):
        marker = self.root / "imported"
        with patch("agentblackbox.isolation.shutil.which", return_value=None):
            report = self.run_case(f"open({str(marker)!r}, 'x').close()", cases("missing"))
        self.assertFalse(marker.exists())
        self.assertEqual(report["results"][0]["reason"], "worker_restrictions_unavailable")


@unittest.skipUnless(sys.platform == "linux", "requires restricted Linux workers")
class RestrictedQuotaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "agent.py").write_text('def agent(box): return box.call("which", {})')
            result = run_suite_isolated(cases("probe"), "agent:agent", agent_root=directory)
        reason = result["results"][0]["reason"]
        if reason == "worker_restrictions_unavailable" and not os.environ.get("ABB_REQUIRE_RESTRICTED_WORKERS"):
            raise unittest.SkipTest("Restricted scratch backend unavailable")
        if not result["passed"]:
            raise AssertionError(f"Restricted worker preflight failed: {reason}")

    def test_memory_and_aggregate_disk_exhaustion_via_installed_or_source_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "agent.py").write_text("""
from pathlib import Path

async def agent(box):
    name = await box.call("which", {})
    if name == "memory":
        payload = bytearray(96 * 1024**2)
    if name == "sparse":
        with open("sparse", "wb") as output:
            output.truncate(3 * 1024**2)
    # Each file fits the per-file ceiling. Together these consume the entire
    # 2 MiB scratch budget. A new case must have the full quota available.
    chunk = b"x" * 1024**2
    Path("one").write_bytes(chunk)
    Path("two").write_bytes(chunk)
    if name == "disk":
        Path("three").write_bytes(b"x")
    return name
""")
            suite = root / "suite.json"
            suite.write_text(json.dumps(cases("memory", "disk", "sparse", "healthy")))
            result = subprocess.run([sys.executable, "-m", "agentblackbox.scenario", str(suite),
                                     "--agent", "agent:agent", "--agent-root", str(root),
                                     "--isolated", "--async-agent", "--memory-mib", "96", "--disk-mib", "2"],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertFalse(report["passed"])
            self.assertEqual([(r["reason"], r["consumed"]) for r in report["results"]],
                             [("worker_memory_limit", 1), ("worker_disk_limit", 1),
                              ("worker_disk_limit", 1), ("pass", 1)])


@unittest.skipUnless(sys.platform == "linux", "requires POSIX worker supervision")
class SupervisorAuditTests(unittest.TestCase):
    def test_core_limit_and_normal_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "agent.py").write_text(
                'import resource\ndef agent(box):\n'
                '    assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)\n'
                '    return box.call("which", {})\n'
            )
            report = run_suite_isolated(cases("healthy"), "agent:agent", agent_root=directory,
                                        restricted=False)
            self.assertTrue(report["passed"], report)

    def test_already_reaped_leader_is_not_signalled(self):
        from agentblackbox.isolation import _run_worker

        def reap(pid, timeout):
            os.waitpid(pid, 0)
            raise ChildProcessError

        request = {"restricted": False, "root": ".", "agent": "unknown:missing"}
        with patch("agentblackbox.isolation._wait_for_exit", reap), patch("os.killpg") as signal_group:
            self.assertEqual(_run_worker(request, 2, 0, 0), ("worker_error", None))
            signal_group.assert_not_called()
