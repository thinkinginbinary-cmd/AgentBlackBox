import asyncio
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from agentblackbox import BlackBox, Divergence, RecordedFailure
from agentblackbox.asyncio import AsyncBlackBox


class AsyncRecordingIOTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "trace"

    async def test_header_success_failure_and_footer_sync_off_loop(self):
        owner = threading.get_ident()
        threads = []
        real_sync = os.fsync

        def durable(fd):
            threads.append(threading.get_ident())
            real_sync(fd)

        async def ok():
            self.assertEqual(threading.get_ident(), owner)
            return True

        async def fail():
            raise ValueError("secret")

        with patch("agentblackbox.os.fsync", durable):
            box = AsyncBlackBox(self.path, "record")
            self.assertFalse(self.path.exists())
            async with box:
                self.assertTrue(await box.call("tool", {}, ok))
                with self.assertRaises(RecordedFailure):
                    await box.call("error", {}, fail)
        self.assertEqual(len(threads), 4)
        self.assertNotIn(owner, threads)
        with BlackBox(self.path, "replay") as replay:
            self.assertTrue(replay.call("tool", {}))
            with self.assertRaises(RecordedFailure):
                replay.call("error", {})

    async def blocked_write(self, step, exercise):
        loop = asyncio.get_running_loop()
        entered, release = asyncio.Event(), threading.Event()
        count = 0
        real_sync = os.fsync

        def durable(fd):
            nonlocal count
            count += 1
            if count == step:
                loop.call_soon_threadsafe(entered.set)
                if not release.wait(5):
                    raise TimeoutError("Event loop failed to release writer")
            real_sync(fd)

        with patch("agentblackbox.os.fsync", durable):
            try:
                await exercise(entered, release)
            finally:
                release.set()

    async def test_cancel_during_header_releases_file(self):
        async def exercise(entered, release):
            box = AsyncBlackBox(self.path, "record")
            task = asyncio.create_task(box.__aenter__())
            await asyncio.wait_for(entered.wait(), 3)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(box.file.closed)
        await self.blocked_write(1, exercise)
        with self.assertRaises(Divergence):
            BlackBox(self.path, "replay")

    async def test_double_cancellation_drains_write(self):
        async def exercise(entered, release):
            with self.assertRaises(Divergence):
                async with AsyncBlackBox(self.path, "record") as box:
                    task = asyncio.create_task(box.call("tool", {}, lambda: asyncio.sleep(0, result=1)))
                    await asyncio.wait_for(entered.wait(), 3)
                    for _ in range(2):
                        task.cancel()
                        await asyncio.sleep(0)
                    self.assertFalse(task.done())
                    self.assertEqual(box.cursor, 0)
                    release.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
            self.assertTrue(box.file.closed)
        await self.blocked_write(2, exercise)
        with self.assertRaises(Divergence):
            BlackBox(self.path, "replay")

    async def test_racing_exit_drains_writer_without_footer(self):
        async def exercise(entered, release):
            box = AsyncBlackBox(self.path, "record")
            await box.__aenter__()
            call = asyncio.create_task(box.call("tool", {}, lambda: asyncio.sleep(0, result=1)))
            await asyncio.wait_for(entered.wait(), 3)
            close = asyncio.create_task(box.__aexit__(None, None, None))
            await asyncio.sleep(0)
            self.assertFalse(close.done())
            release.set()
            for task in (call, close):
                with self.assertRaises(RuntimeError):
                    await task
            self.assertTrue(box.file.closed)
        await self.blocked_write(2, exercise)
        with self.assertRaises(Divergence):
            BlackBox(self.path, "replay")

    async def test_footer_is_commit_point_even_if_exit_cancelled(self):
        async def exercise(entered, release):
            box = AsyncBlackBox(self.path, "record")
            await box.__aenter__()
            close = asyncio.create_task(box.__aexit__(None, None, None))
            await asyncio.wait_for(entered.wait(), 3)
            close.cancel()
            await asyncio.sleep(0)
            self.assertFalse(close.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await close
            self.assertTrue(box.file.closed)
        await self.blocked_write(2, exercise)
        with BlackBox(self.path, "replay"):
            pass

    async def test_disk_error_invalidates_recording(self):
        with self.assertRaises(OSError):
            async with AsyncBlackBox(self.path, "record") as box:
                with patch("agentblackbox.os.fsync", side_effect=OSError("disk full")):
                    await box.call("tool", {}, lambda: asyncio.sleep(0, result=1))
        self.assertTrue(box.file.closed)
        with self.assertRaises(Divergence):
            BlackBox(self.path, "replay")

    async def test_footer_sync_error_rejects_apparently_complete_trace(self):
        box = AsyncBlackBox(self.path, "record")
        await box.__aenter__()
        with patch("agentblackbox.os.fsync", side_effect=[OSError("footer sync failed"), None]):
            with self.assertRaisesRegex(OSError, "footer sync failed"):
                await box.__aexit__(None, None, None)
        self.assertTrue(box.file.closed)
        with self.assertRaises(Divergence):
            BlackBox(self.path, "replay")
