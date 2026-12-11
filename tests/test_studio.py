import base64
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from agentblackbox.cli import main
from agentblackbox.studio import write_studio


class StudioTests(unittest.TestCase):
    def test_export_is_exclusive_and_embeds_engine_evidence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory, "studio.html")
            write_studio(path)
            html = path.read_text(encoding="utf-8")
            data = json.loads(re.search(r'id="demo-data" type="application/json">(.*?)</script>', html).group(1))
            self.assertEqual([event["name"] for event in data["events"]], ["receipt_preferences", "charge"])
            self.assertEqual(data["defective"]["reason"], "unsafe_retry")
            self.assertTrue(data["corrected"]["passed"])
            self.assertEqual(data["summary"]["remaining_mutations"], [1])
            self.assertEqual(len(data["results"]), 25)
            with self.assertRaises(FileExistsError):
                write_studio(path)
            self.assertEqual(path.read_text(encoding="utf-8"), html)

    def test_empty_launch_has_offline_policy_and_exact_inline_hashes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory, "studio.html")
            self.assertEqual(main(["studio", "--empty", "--no-open", "--output", str(path)]), 0)
            html = path.read_text(encoding="utf-8")
            self.assertIn('type="application/json">null</script>', html)
            self.assertIn("default-src 'none'", html)
            self.assertIn("connect-src 'none'", html)
            for tag in ("script", "style"):
                source = re.search(fr"<{tag}>(.*?)</{tag}>", html, re.DOTALL).group(1)
                digest = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
                self.assertIn(f"{tag}-src 'sha256-{digest}'", html)
            self.assertNotIn("unsafe-inline", html)
