import json
import unittest
import httpx

from agent.adapters.models.anthropic_client import AnthropicClient
from agent.app.ports import ModelSettings
from agent.domain import Context, Decision, Tool, ToolResult, UserMessage


class AnthropicTests(unittest.TestCase):
    def test_parallel_tools_and_review(self):
        requests = []
        first = {"stop_reason": "tool_use", "content": [
            {"type": "tool_use", "id": "a", "name": "echo", "input": {}},
            {"type": "tool_use", "id": "b", "name": "echo", "input": {}}]}
        review = {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"allow":true,"reason":"ok"}'}]}

        def respond(req):
            self.assertEqual(req.headers["x-api-key"], "secret")
            self.assertEqual(req.url.path, "/v1/messages")
            requests.append(json.loads(req.content))
            return httpx.Response(200, json=first if len(requests) == 1 else review)

        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            adapter = AnthropicClient(http, "https://example.invalid/v1", "secret")
            user = UserMessage("echo")
            settings = ModelSettings("model")
            ctx = Context("help", [user], "assistant", (Tool("echo", "test", {"type": "object"}),))
            reply = adapter.generate(ctx, settings)
            self.assertEqual([c.id for c in reply.calls], ["a", "b"])
            history = [user, reply, ToolResult("a", "A"), ToolResult("b", "B")]
            self.assertEqual(adapter.generate(Context("review", history, "decision"), settings), Decision(True, "ok"))
        self.assertIn("input_schema", requests[0]["tools"][0])
        self.assertEqual([b["tool_use_id"] for b in requests[1]["messages"][-1]["content"]], ["a", "b"])
        self.assertIn("format", requests[1]["output_config"])
