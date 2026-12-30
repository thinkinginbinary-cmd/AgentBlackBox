import asyncio
import tempfile
import unittest
from pathlib import Path
from ghoststar import Ghoststar, Divergence, RecordedFailure, PolicyViolation
from ghoststar.asyncio import AsyncGhoststar


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "trace.jsonl"

    async def record(self):
        async with AsyncGhoststar(self.path, "record") as b:
            async def tool(): return {"ok": True}
            return await b.call("tool", {"a": 1}, tool)

    async def test_record_and_replay(self):
        self.assertEqual(await self.record(), {"ok": True})
        async def forbidden(): self.fail("Live callback executed")
        async with AsyncGhoststar(self.path, "replay") as b:
            self.assertEqual(await b.call("tool", {"a": 1}, forbidden), {"ok": True})

    async def test_sync_compatibility(self):
        await self.record()
        with Ghoststar(self.path, "replay") as b:
            self.assertEqual(b.call("tool", {"a": 1}), {"ok": True})

    async def test_divergence(self):
        await self.record()
        with self.assertRaises(Divergence):
            async with AsyncGhoststar(self.path, "replay") as b:
                await b.call("tool", {"a": 2})

    async def test_fault(self):
        await self.record()
        async with AsyncGhoststar(self.path, "replay", faults=[{"seq": 0, "error": "Timeout"}]) as b:
            with self.assertRaisesRegex(RecordedFailure, "Timeout"):
                await b.call("tool", {"a": 1})

    async def test_callback_error(self):
        async def fail(): raise ValueError("secret")
        async with AsyncGhoststar(self.path, "record") as b:
            with self.assertRaisesRegex(RecordedFailure, "ValueError"):
                await b.call("tool", {}, fail)
        self.assertNotIn("secret", self.path.read_text())

    async def test_cancelled_boundary_invalidates(self):
        async def cancel(): raise asyncio.CancelledError()
        with self.assertRaises(Divergence):
            async with AsyncGhoststar(self.path, "record") as b:
                with self.assertRaises(asyncio.CancelledError):
                    await b.call("tool", {}, cancel)
        with self.assertRaises(Divergence):
            Ghoststar(self.path, "replay")

    async def test_concurrent_calls_invalidated(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def slow():
            entered.set()
            await release.wait()
            return 1
        with self.assertRaises(Divergence):
            async with AsyncGhoststar(self.path, "record") as b:
                task = asyncio.create_task(b.call("one", {}, slow))
                await entered.wait()
                try:
                    with self.assertRaises(RuntimeError):
                        await b.call("two", {}, slow)
                finally:
                    release.set()
                    with self.assertRaises(RuntimeError):
                        await task
        with self.assertRaises(Divergence):
            Ghoststar(self.path, "replay")

    async def test_policy(self):
        async def forbidden(): self.fail("Denied callback executed")
        with self.assertRaises(PolicyViolation):
            async with AsyncGhoststar(self.path, "record", policy=lambda n, a: False) as b:
                await b.call("tool", {}, forbidden)

    async def test_missing_boundary(self):
        await self.record()
        with self.assertRaises(Divergence):
            async with AsyncGhoststar(self.path, "replay"): pass

    async def test_exit_with_inflight(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def slow():
            entered.set()
            await release.wait()
            return 1
        b = AsyncGhoststar(self.path, "record")
        with self.assertRaises(RuntimeError):
            async with b:
                task = asyncio.create_task(b.call("tool", {}, slow))
                await entered.wait()
        release.set()
        with self.assertRaises(RuntimeError):
            await task
        self.assertTrue(b.file.closed)
        with self.assertRaises(Divergence): Ghoststar(self.path, "replay")
