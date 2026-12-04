import httpx
from agent.adapters.models.openai_client import OpenAIClient as CompatibleModel, parse_choice
from agent.domain import Problem, Context, UserMessage
from agent.app.ports import ModelSettings
from tests.support import AgentFixture


class Tests(AgentFixture):
    def test_model_failover_reuses_tools(self):
        requests = []

        def handle(req):
            import json
            requests.append(json.loads(req.content))
            if len(requests) <= 3:
                return httpx.Response(503)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "OK"}}]})

        with httpx.Client(transport=httpx.MockTransport(handle)) as http:
            adapter = CompatibleModel(http, "https://example.invalid/v1", "fake")
            ctx = Context("help", [UserMessage("hi")], "assistant", (self.tools.catalog["calculate"],))
            self.assertEqual(adapter.generate(ctx, ModelSettings("a", "b")).text, "OK")
        self.assertEqual([r["model"] for r in requests], ["a", "a", "a", "b"])
        self.assertEqual(requests[0]["tools"], requests[-1]["tools"])

    def test_invalid_review_never_approves(self):
        for text in ('{"allow":"false","reason":"no"}', 'yes'):
            with self.assertRaisesRegex(Problem, "invalid_model_output"):
                parse_choice({"finish_reason": "stop", "message": {"content": text}}, "decision")
