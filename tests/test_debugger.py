import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest

from agentblackbox import BlackBox
from agentblackbox.__main__ import main


class DebuggerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.page = self.root / "report.html"
        self.key = self.root / "key"
        self.key.write_bytes(bytes(range(32)))

    def trace(self, path, output):
        with BlackBox(path, "record", integrity_key=self.key.read_bytes()) as box:
            box.call("<script>boundary</script>", {"sensitive-input": 32}, lambda: output)

    def test_private_offline_html_and_comparison(self):
        path = self.root / "current"
        baseline = self.root / "baseline"
        self.trace(path, "private-output")
        self.trace(baseline, "old-value")
        args = [str(path), "--integrity-key-file", str(self.key), "--html", str(self.page),
                "--compare", str(baseline)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(args), 0)
        page = self.page.read_text()
        self.assertIn("&lt;script&gt;boundary", page)
        self.assertIn("First difference from baseline at #0000: output changed", page)
        for excluded in ("sensitive-input", "private-output", "old-value", "<script>"):
            self.assertNotIn(excluded, page)
        if os.name == "posix":
            self.assertEqual(self.page.stat().st_mode & 0o077, 0)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            main(args)
        self.assertEqual(self.page.read_text(), page)

    def test_rejects_invalid_baseline_before_creating_report(self):
        path = self.root / "current"
        self.trace(path, 1)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            main([str(path), "--integrity-key-file", str(self.key), "--html", str(self.page),
                  "--compare", str(self.root / "missing")])
        self.assertFalse(self.page.exists())
