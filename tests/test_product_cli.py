from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agentblackbox.cli import main


class ProductCLITests(unittest.TestCase):
    def test_demo_replays_defective_then_corrected_and_exports(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory) / "demo"
            self.assertEqual(main(["demo", "--output-dir", str(root)]), 0)
            fixture = str(root / "regression.json")
            self.assertEqual(main(["inspect", str(root / "checkout.jsonl")]), 0)
            self.assertEqual(main([str(root / "checkout.jsonl")]), 0)
            agent = "agentblackbox._demo:"
            self.assertEqual(main(["replay", fixture, "--agent", agent + "defective"]), 1)
            self.assertEqual(main(["replay", fixture, "--agent", agent + "corrected"]), 0)
            source = json.loads(Path(fixture).read_text())
            case = source["scenarios"][0]
            output = root / "export.json"
            args = ["export", fixture, "--case", case["name"], "--output", str(output),
                    "--redact-key", "ORDER"]
            self.assertEqual(main(args), 0)
            exported = json.loads(output.read_text())
            self.assertEqual(exported["scenarios"][0]["calls"][1]["input"]["order"], "[REDACTED]")
            self.assertEqual(case["calls"][1]["input"]["order"], "demo")
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(args)
            self.assertEqual(error.exception.code, 2)

    def test_generate_and_benchmark_dispatch(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory) / "demo"
            self.assertEqual(main(["demo", "--output-dir", str(root)]), 0)
            expected = root / "expected.json"
            expected.write_text('"confirmed"')
            output = root / "generated.json"
            self.assertEqual(main(["generate", str(root / "checkout.jsonl"), "--expect", str(expected),
                                   "--output", str(output), "--budget", "2"]), 0)
            self.assertEqual(len(json.loads(output.read_text())["scenarios"]), 3)
            raw = root / "benchmark.json"
            self.assertEqual(main(["benchmark", "--output", str(raw), "--iterations", "2",
                                   "--repeats", "2"]), 0)
            self.assertEqual(len(json.loads(raw.read_text())["labels"]), 4)
