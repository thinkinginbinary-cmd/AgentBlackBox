"""Recordings from 0.6.0rc1 (deaf805), captured before the rename."""
import unittest
from pathlib import Path

from ghoststar import BlackBox, Divergence, Ghoststar
from ghoststar.asyncio import AsyncBlackBox, AsyncGhoststar

FIXTURES = Path(__file__).parent / "legacy"


class LegacyTests(unittest.TestCase):
    def test_aliases(self):
        self.assertIs(BlackBox, Ghoststar)
        self.assertIs(AsyncBlackBox, AsyncGhoststar)

    def test_original_recordings(self):
        for name, key in (("plain", None), ("authenticated", bytes(range(32)))):
            with self.subTest(name=name):
                path = FIXTURES / (name + ".jsonl")
                with Ghoststar(path, "replay", integrity_key=key) as box:
                    self.assertEqual(box.call("lookup", {}), {"ok": True})

    def test_original_recording_rejects_wrong_key(self):
        with self.assertRaises(Divergence):
            Ghoststar(FIXTURES / "authenticated.jsonl", "replay", integrity_key=bytes(32))
