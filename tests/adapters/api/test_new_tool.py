from fastapi.testclient import TestClient

from agent.adapters.api.web import web
from agent.adapters.tools.registry import Arguments, ToolHandler, ToolRegistry
from agent.domain import AssistantMessage, ToolCall, ToolResult
from tests.support import AgentFixture, YES, DONE


class EchoArgs(Arguments):
    text: str


class Echo(ToolHandler[EchoArgs]):
    name = "echo"
    description = "Return the supplied text."
    arguments = EchoArgs

    def run(self, owner, args, operation):
        return args.text


class ExtensionTest(AgentFixture):
    def test_registration_is_the_only_integration_step(self):
        self.app.tools = ToolRegistry(Echo())
        self.script.answers = [AssistantMessage("", (ToolCall("id", "echo", {"text": "hello"}),)), YES, DONE]
        with TestClient(web(self.app, {"a": "token"}, self.store.admit)) as client:
            client.headers["Authorization"] = "Bearer token"
            self.assertEqual(client.get("/tools").json()[0]["name"], "echo")
            body = {"request_id": "one", "text": "Echo hello", "tools": ["echo"]}
            self.assertEqual(client.post(f"/sessions/{self.sid}/messages", json=body).json()["text"], DONE.text)
            self.assertEqual(self.script.calls[-1][0].messages[-1], ToolResult("id", "hello"))
            self.assertEqual(client.post(f"/sessions/{self.sid}/messages",
                             json={**body, "tools": ["missing"]}).status_code, 422)

    def test_duplicate_registration(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            ToolRegistry(Echo(), Echo())
