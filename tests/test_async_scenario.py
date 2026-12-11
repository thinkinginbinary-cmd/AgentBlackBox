import asyncio
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from agentblackbox import RecordedFailure
from agentblackbox.scenario import main, run_suite_async


def cases(*scenarios):
    return {"schema": 1, "scenarios": [
        {"name": name, "calls": calls, "expect": {"output": expected}}
        for name, calls, expected in scenarios
    ]}


async def recover(box):
    try:
        return await box.call("tool", {})
    except RecordedFailure:
        return "manual_review"


class AsyncScenarioTests(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_and_report_parity(self):
        suite = cases(("recover", [{"name": "tool", "input": {}, "error": "Timeout"}], "manual_review"),
                      ("missing", [], None),
                      ("wrong output", [{"name": "tool", "input": {}, "output": True}], 1))
        report = await run_suite_async(suite, recover)
        self.assertFalse(report["passed"])
        self.assertEqual([r["reason"] for r in report["results"]], ["pass", "divergence", "output_mismatch"])
        self.assertEqual([r["consumed"] for r in report["results"]], [1, 0, 1])

    async def test_cancellation_propagates_and_closes_session(self):
        sessions = []
        started = asyncio.Event()

        async def pending(box):
            sessions.append(box)
            started.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(run_suite_async(cases(("one", [], None), ("two", [], None)), pending))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(len(sessions), 1)
        self.assertTrue(sessions[0].closed)

    async def test_bounded_workers_and_ordered_results(self):
        suite = cases(*[(str(i), [{"name": "id", "input": {}, "output": i}], i) for i in range(4)])
        release = [asyncio.Event() for _ in range(4)]
        started = asyncio.Queue()

        async def agent(box):
            i = await box.call("id", {})
            started.put_nowait(i)
            await release[i].wait()
            return i

        task = asyncio.create_task(run_suite_async(suite, agent, max_concurrency=2))
        try:
            self.assertEqual(await asyncio.wait_for(started.get(), 2), 0)
            self.assertEqual(await asyncio.wait_for(started.get(), 2), 1)
            self.assertTrue(started.empty())
            release[1].set()
            self.assertEqual(await asyncio.wait_for(started.get(), 2), 2)
        finally:
            for gate in release:
                gate.set()
            report = await task
        self.assertTrue(report["passed"])
        self.assertEqual([r["name"] for r in report["results"]], ["0", "1", "2", "3"])

    async def test_workers_are_drained_on_cancellation(self):
        active = []
        both_started = asyncio.Event()
        async def agent(box):
            active.append(box)
            if len(active) == 2:
                both_started.set()
            await asyncio.Event().wait()

        suite = cases(("one", [], None), ("two", [], None), ("three", [], None))
        task = asyncio.create_task(run_suite_async(suite, agent, max_concurrency=2))
        await asyncio.wait_for(both_started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(len(active), 2)
        self.assertTrue(all(box.closed for box in active))

    async def test_preflight_before_any_agent_execution(self):
        suite = cases(("one", [], None), ("two", [], None))
        del suite["scenarios"][1]["expect"]
        hits = []
        async def agent(box):
            hits.append(box)
        with self.assertRaises(ValueError):
            await run_suite_async(suite, agent)
        self.assertEqual(hits, [])


class AsyncScenarioCLITests(unittest.TestCase):
    def test_async_entry_point(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "suite.json"
            path.write_text(json.dumps(cases(("recover", [{"name": "tool", "input": {}, "error": "Timeout"}],
                                              "manual_review"))))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = main([str(path), "--agent", f"{__name__}:recover", "--async-agent"])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(output.getvalue())["passed"])
