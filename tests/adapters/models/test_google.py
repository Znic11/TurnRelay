from dataclasses import asdict
import json
import unittest
import httpx

from agent.adapters.models.google_client import GoogleClient
from agent.app.ports import ModelSettings
from agent.domain import Context, Decision, Tool, ToolResult, UserMessage, decode


class GoogleTests(unittest.TestCase):
    def test_signature_and_parallel_responses_survive_checkpoint(self):
        reqs = []
        parts = [{"text": "lookup"}, {"thoughtSignature": "opaque",
                 "functionCall": {"id": "p1", "name": "echo", "args": {"x": 1}}},
                 {"functionCall": {"name": "echo", "args": {"x": 2}}}]

        def respond(req):
            self.assertEqual(req.headers["x-goog-api-key"], "secret")
            self.assertEqual(req.url.path, "/v1beta/models/test:generateContent")
            reqs.append(json.loads(req.content))
            output = parts if len(reqs) == 1 else [{"text": '{"allow":false,"reason":"no"}'}]
            return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": output}}]})

        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            adapter = GoogleClient(http, "https://example.invalid/v1beta", "secret")
            user = UserMessage("hello")
            ctx = Context("help", [user], "assistant", (Tool("echo", "test", {"type": "object"}),))
            reply = decode("assistant", json.loads(json.dumps(asdict(adapter.generate(ctx, ModelSettings("test"))))))
            answers = [ToolResult(c.id, "ok") for c in reply.calls]
            self.assertEqual(adapter.generate(Context("review", [user, reply, *answers], "decision"),
                             ModelSettings("test")), Decision(False, "no"))
        self.assertIn("parametersJsonSchema", reqs[0]["tools"][0]["functionDeclarations"][0])
        self.assertEqual(reqs[1]["contents"][1]["parts"], parts)
        results = reqs[1]["contents"][2]["parts"]
        self.assertEqual(results[0]["functionResponse"]["id"], "p1")
        self.assertNotIn("id", results[1]["functionResponse"])
