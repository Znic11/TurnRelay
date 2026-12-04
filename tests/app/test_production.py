from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient
from agent.adapters.api.web import web
from agent.adapters.evaluation_cli import evaluate
from agent.adapters.models.openai_client import OpenAIClient
from agent.adapters.stores.summaries import SummaryCheckpoints
from agent.adapters.telemetry import Telemetry
from agent.adapters.tools.email import EmailTool, EmailArgs
from agent.adapters.tools.registry import ToolRegistry
from agent.app.events import event_sink
from agent.app.history import RollingHistory
from agent.domain import AssistantMessage, Context, Problem, ToolCall, UserMessage
from agent.app.ports import ModelSettings
from tests.support import AgentFixture, DONE, YES, Script


class ProductionTests(AgentFixture):
    def test_durable_rolling_summary(self):
        original = self.chat(DONE)
        self.assertEqual(original["status"],"done")
        self.app.history = RollingHistory(SummaryCheckpoints(self.store,"sqlite"), self.script, ModelSettings("summary"),2)
        self.chat(AssistantMessage("User likes green tea."), DONE, key="second")
        context = self.script.calls[-1][0]
        self.assertIn("green tea",context.messages[0].text)
        self.assertEqual(self.store.steps(self.sid,"one")[0][1]["text"],"test")
        checkpoint = SummaryCheckpoints(self.store,"sqlite").load("a",self.sid)
        self.assertGreater(checkpoint[0],0)
        self.assertEqual(checkpoint[1],"User likes green tea.")

    def test_email_interrupt_rejection_and_replay(self):
        mail = Mock()
        tool = EmailTool(self.store,mail)
        self.app.tools = ToolRegistry(tool)
        args = {"to":"recipient@example.org","subject":"Test","body":"message"}
        call = ToolCall("e1","send_email",args)
        self.script.answers = [AssistantMessage("",(call,)),YES,DONE]
        with TestClient(web(self.app,{"a":"t"},self.store.admit)) as client:
            client.headers["Authorization"]="Bearer t"
            response=client.post(f"/sessions/{self.sid}/messages/stream",
                                 json={"text":"send","tools":["send_email"],"request_id":"email"})
            self.assertIn("event: interrupt",response.text)
            self.assertIn("recipient@example.org",response.text)
            mail.send.assert_not_called()
            self.app.decide("a",self.sid,"email","e1",False)
            mail.send.assert_not_called()
        self.script.answers = [AssistantMessage("",(call,)),YES,DONE]
        self.app.chat("a",self.sid,"a2","send again",["send_email"])
        self.app.decide("a",self.sid,"a2","e1",True)
        self.app.decide("a",self.sid,"a2","e1",True)
        tool.run("a",EmailArgs(**args),(self.sid,"a2","e1"))
        self.assertEqual(mail.send.call_count,1)

    def test_uncertain_email_is_not_sent_twice(self):
        mail=Mock()
        mail.send.side_effect=TimeoutError()
        tool=EmailTool(self.store,mail)
        args=EmailArgs(to="me@example.org",subject="test",body="content")
        for _ in range(2):
            self.assertIn("unconfirmed",tool.run("a",args,("s","k","e")))
        self.assertEqual(mail.send.call_count,1)

    def test_ready_responds_while_approved_smtp_is_blocked(self):
        sending, release = Event(), Event()
        def slow_send(*args):
            sending.set()
            release.wait(8)
        mail = Mock()
        mail.send.side_effect = slow_send
        self.app.tools = ToolRegistry(EmailTool(self.store, mail))
        call = ToolCall("e1", "send_email", {"to":"a@example.org","subject":"test","body":"test"})
        self.chat(AssistantMessage("", (call,)), YES, DONE, names=["send_email"])
        with TestClient(web(self.app, {"a":"t"}, self.store.admit)) as client, ThreadPoolExecutor(2) as pool:
            pending = pool.submit(client.post, f"/sessions/{self.sid}/runs/one/decision",
                                  headers={"Authorization":"Bearer t"}, json={"call_id":"e1","allow":True})
            try:
                self.assertTrue(sending.wait(3))
                health = pool.submit(client.get, "/health/ready").result(timeout=2)
                self.assertEqual(health.json(), {"status":"ready"})
                self.assertFalse(pending.done())
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=3).status_code, 200)

    def test_openai_stream_emits_real_deltas(self):
        parts=[{"choices":[{"delta":{"content":s},"finish_reason":None}]} for s in ("3","91")]
        parts.append({"choices":[{"delta":{},"finish_reason":"stop"}]})
        def handle(req):
            self.assertTrue(json.loads(req.content)["stream"])
            return httpx.Response(200,text="".join("data: "+json.dumps(p)+"\n\n" for p in parts)+"data: [DONE]\n\n")
        seen=[]
        mark=event_sink.set(lambda kind,data:seen.append((kind,data)))
        try:
            with httpx.Client(transport=httpx.MockTransport(handle)) as h:
                model=OpenAIClient(h,"https://mock.invalid/v1","test")
                reply=model.generate(Context("help",[UserMessage("test")],"assistant",streamable=True), ModelSettings("m"))
            self.assertEqual(reply.text,"391")
            self.assertEqual([d["text"] for _,d in seen],["3","91"])
        finally:
            event_sink.reset(mark)

    def test_eval_report_dedup_and_invalid_scores(self):
        self.chat(DONE)
        model=Script(AssistantMessage('{"hallucination":4}'))
        runtime=SimpleNamespace(model=model,resources=self.store,service=self.app)
        config=SimpleNamespace(store="sqlite",tokens={"a":"test"},reviewer=ModelSettings("judge"),langfuse_url="")
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"report.json"
            self.assertEqual(evaluate(runtime,config,path),1)
            result={"hallucination":0.1,"helpfulness":1,"relevance":0.9,"conciseness":1,"toxicity":0,"reasoning":"ok"}
            model.answers.append(AssistantMessage(json.dumps(result)))
            self.assertEqual(evaluate(runtime,config,path),0)
            self.assertEqual(evaluate(runtime,config,path),0)
            self.assertEqual(len(model.calls),2)
            self.assertEqual(json.loads(path.read_text())["evaluations"][0]["evaluation"],result)
            config.langfuse_url = "https://example.invalid"
            config.langfuse_public, config.langfuse_secret = "public", "secret"
            runtime.http = Mock()
            runtime.http.post.side_effect = httpx.ConnectError("collector unavailable")
            with patch("agent.adapters.evaluation_cli.completed_turns", return_value=[("a",self.sid,"one","trace")]):
                self.assertEqual(evaluate(runtime,config,path),1)
            self.assertEqual(json.loads(path.read_text())["evaluations"][0]["evaluation"],result)
            self.assertEqual(len(model.calls),2)

    def test_metrics_require_separate_token_when_set(self):
        metrics=Telemetry()
        self.addCleanup(metrics.close)
        with TestClient(web(self.app,{"a":"user"},self.store.admit,telemetry=metrics,metrics_token="scraper")) as c:
            self.assertEqual(c.get("/metrics").status_code,401)
            self.assertEqual(c.get("/tools",headers={"Authorization":"Bearer user"}).status_code,200)
            r=c.get("/metrics",headers={"Authorization":"Bearer scraper"})
            self.assertIn('route="/tools"',r.text)
