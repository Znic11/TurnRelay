from dataclasses import asdict, dataclass

from ..domain import Assistant, AssistantMessage, Decision, Problem, Session, ToolCallReviewer, ToolResult, decode
from .ports import ModelClient, ModelSettings, SessionStore, Toolbox
from .history import RollingHistory
from .events import emit, trace_id


@dataclass
class AgentService:
    store: SessionStore
    client: ModelClient
    tools: Toolbox
    assistant_settings: ModelSettings
    reviewer_settings: ModelSettings
    max_iterations: int = 6
    assistant: Assistant = Assistant()
    reviewer: ToolCallReviewer = ToolCallReviewer()
    history: RollingHistory | None = None

    def chat(self, owner, sid, key, text, names):
        names = sorted(set(names))
        with self.store.lock(owner, sid):
            if set(names) - self.tools.catalog.keys():
                # A deployment may remove a tool while an existing turn is paused.
                try:
                    original = self.store.run(sid, key)
                except Problem as exc:
                    if exc.code != "not_found":
                        raise
                    raise Problem("unknown_feature") from None
                if names != original["names"]:
                    raise Problem("unknown_feature")
            run = self.store.begin(sid, key, text, names)
            if run["status"] == "running":
                self._drive(owner, sid, key, names)
            return self.store.summary(sid, key)

    def decide(self, owner, sid, key, call_id, allow):
        with self.store.lock(owner, sid):
            run = self.store.run(sid, key)
            steps = self.store.steps(sid, key)
            prior = [d for k, d in steps if k == "human" and d["call_id"] == call_id]
            if prior:
                if prior[-1]["allow"] != allow:
                    raise Problem("conflict")
            elif run["status"] == "waiting" and steps[-1] == ("approval", {"call_id": call_id}):
                self.store.record(sid, key, "human", {"call_id": call_id, "allow": allow})
            else:
                raise Problem("conflict")
            if self.store.run(sid, key)["status"] == "running":
                self._drive(owner, sid, key, run["names"])
            return self.store.summary(sid, key)

    def cancel(self, owner, sid, key):
        with self.store.lock(owner, sid):
            run = self.store.run(sid, key)
            if run["status"] in ("waiting", "running"):
                self.store.record(sid, key, "cancelled", {}, "cancelled")
            return self.store.summary(sid, key)

    def _drive(self, owner, sid, key, names):
        history = (self.history.prepare(self.store, owner, sid, key) if self.history
                   else self.store.past(sid, key))
        definitions = [self.tools.catalog[n] for n in names if n in self.tools.catalog]
        while True:
            steps = self.store.steps(sid, key)
            messages = [decode(k, d) for k, d in steps if k in ("user", "assistant", "tool")]
            session = Session(sid, history, messages)
            replies = [m for m in messages if isinstance(m, AssistantMessage)]
            results = {m.call_id for m in messages if isinstance(m, ToolResult)}
            pending = [c for c in replies[-1].calls if c.id not in results] if replies else []
            if pending:
                if not self._resolve(owner, key, session, pending[0], names, steps):
                    return
                continue
            if len(replies) >= self.max_iterations:
                self.store.record(sid, key, "limit", {}, "limit")
                return
            reply = self.client.generate(self.assistant.context(session, definitions), self.assistant_settings)
            if not isinstance(reply, AssistantMessage):
                raise Problem("invalid_model_output")
            ids = [c.id for c in reply.calls]
            if len(ids) != len(set(ids)) or results.intersection(ids):
                raise Problem("invalid_model_output")
            data = asdict(reply)
            if not ids and trace_id.get():
                data["trace_id"] = trace_id.get()
            self.store.record(sid, key, "assistant", data, "running" if ids else "done")
            if not ids:
                return

    def _resolve(self, owner, key, session, call, names, steps):
        sid = session.id
        audit = {kind: data for kind, data in steps if data.get("call_id") == call.id}
        tool = self.tools.catalog.get(call.name)
        if "review" not in audit:
            if call.name not in names or not self.tools.validate(call):
                decision = Decision(False, "Tool unavailable or arguments invalid")
            else:
                decision = self.client.generate(self.reviewer.context(session, call, tool), self.reviewer_settings)
                if not isinstance(decision, Decision):
                    raise Problem("invalid_model_output")
            audit["review"] = {"call_id": call.id, **asdict(decision)}
            self.store.record(sid, key, "review", audit["review"])
        emit("review", audit["review"])
        if not audit["review"]["allow"]:
            result = "Denied: " + audit["review"]["reason"]
        elif tool is None or call.name not in names or not self.tools.validate(call):
            result = "Denied: tool unavailable or arguments no longer valid."
        elif tool.approval and "human" not in audit:
            self.store.record(sid, key, "approval", {"call_id": call.id}, "waiting")
            return False
        elif tool.approval and not audit["human"]["allow"]:
            result = "Denied by user."
        else:
            result = self.tools.execute(owner, call, (sid, key, call.id))
        self.store.record(sid, key, "tool", asdict(ToolResult(call.id, result)))
        return True
