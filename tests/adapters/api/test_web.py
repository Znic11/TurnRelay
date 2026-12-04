from fastapi.testclient import TestClient
from agent.adapters.api.web import web
from agent.domain import AssistantMessage
from tests.support import AgentFixture, SAVE, YES, DONE


class Tests(AgentFixture):
    def test_api_auth_approval_and_paging(self):
        with TestClient(web(self.app, {"a": "A", "b": "B"}, self.store.admit)) as c:
            auth = {"Authorization": "Bearer A"}
            self.assertEqual(c.post("/sessions").status_code, 401)
            self.assertEqual(c.post("/sessions", headers=auth).status_code, 201)
            self.assertEqual(c.get("/sessions", headers={"Authorization": "Bearer B"}).json(), [])
            base = "/sessions/" + self.sid
            self.script.answers.extend([AssistantMessage("", (SAVE,)), YES])
            body = {"request_id": "one", "text": "remember tea", "tools": ["remember"]}
            self.assertEqual(c.post(base+"/messages", json=body, headers=auth).json()["status"], "waiting")
            path = base+"/runs/one/decision"
            approval = {"allow": False, "call_id": SAVE.id}
            self.assertEqual(c.post(path, json=approval, headers={"Authorization": "Bearer B"}).status_code, 404)
            self.script.answers.append(DONE)
            self.assertEqual(c.post(path, headers=auth, json=approval).json()["status"], "done")
            events = c.get(base+"/events", headers=auth).json()
            self.assertEqual(c.get(base+"/events", headers=auth, params={"after": events[-2]["seq"]}).json(), events[-1:])
