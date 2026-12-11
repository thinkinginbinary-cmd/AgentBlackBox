import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from agentblackbox import BlackBox, Divergence, RecordedFailure
from agentblackbox.asyncio import AsyncBlackBox
from agentblackbox import providers


class ProviderTests(unittest.TestCase):
    def test_sync_and_async_endpoints(self):
        request = {"model": "example", "tools": [{"name": "lookup"}]}
        responses = [
            ("openai_responses", {"output": [{"type": "function_call", "arguments": '{"id":1}'}]}),
            ("openai_chat", {"choices": [{"message": {"tool_calls": [{"id": "tool_1"}]}}]}),
            ("anthropic_messages", {"content": [{"type": "tool_use", "input": {"id": 1}}]}),
        ]
        for name, payload in responses:
            with self.subTest(name=name), TemporaryDirectory() as folder:
                path = Path(folder)
                result = Mock()
                result.model_dump.return_value = payload
                sync_endpoint = SimpleNamespace(create=Mock(return_value=result))
                async_endpoint = SimpleNamespace(create=AsyncMock(return_value=result))
                def client(endpoint):
                    return SimpleNamespace(responses=endpoint, messages=endpoint,
                                           chat=SimpleNamespace(completions=endpoint))
                adapter = getattr(providers, name)
                with BlackBox(path / "sync", "record") as box:
                    self.assertEqual(adapter(box, client=client(sync_endpoint), **request), payload)
                with BlackBox(path / "sync", "replay") as box:
                    self.assertEqual(adapter(box, client=object(), **request), payload)
                sync_endpoint.create.assert_called_once_with(**request)
                result.model_dump.assert_called_once_with(mode="json", by_alias=True)

                async def run():
                    adapter = getattr(providers, "async_" + name)
                    async with AsyncBlackBox(path / "async", "record") as box:
                        self.assertEqual(await adapter(box, client=client(async_endpoint), **request), payload)
                    async with AsyncBlackBox(path / "async", "replay") as box:
                        self.assertEqual(await adapter(box, **request), payload)
                asyncio.run(run())
                async_endpoint.create.assert_awaited_once_with(**request)

    def test_failure_and_request_matching(self):
        client = SimpleNamespace(messages=SimpleNamespace(create=Mock(side_effect=TimeoutError("private"))))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "provider"
            with self.assertRaisesRegex(RecordedFailure, "^TimeoutError$"), BlackBox(path, "record") as box:
                providers.anthropic_messages(box, client=client, model="test")
            with self.assertRaisesRegex(RecordedFailure, "^TimeoutError$"), BlackBox(path, "replay") as box:
                providers.anthropic_messages(box, model="test")
            with self.assertRaises(Divergence), BlackBox(path, "replay") as box:
                providers.anthropic_messages(box, model="other")
            client.messages.create.assert_called_once()
            self.assertNotIn("private", path.read_text())

    def test_transport_overrides_and_streaming_rejected(self):
        for request in ({"stream": True}, {"extra_headers": {"Authorization": "secret"}}):
            with self.assertRaises(ValueError):
                providers.openai_responses(None, **request)
