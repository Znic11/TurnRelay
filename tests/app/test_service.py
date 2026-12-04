from dataclasses import asdict
from unittest.mock import patch
from agent.domain import AssistantMessage, Decision, Problem, ToolCall, ToolResult
from agent.adapters.stores.sqlite import SqliteStore
from tests.support import AgentFixture, CALC, SAVE, DONE, YES


class Tests(AgentFixture):
    def test_review_then_tool_then_reply_replay_and_history(self):
        done = self.chat(AssistantMessage("", (CALC,)), YES, DONE)
        self.assertEqual(self.chat(), done)
        self.assertEqual([m.model for c, m in self.script.calls], ["main", "review", "main"])
        self.assertEqual(self.script.calls[-1][0].messages[-1], ToolResult("c1", "42"))
        self.chat(DONE, key="two")
        self.assertEqual(len(self.script.calls[-1][0].messages), 5)
        with self.assertRaisesRegex(Problem, "conflict"):
            self.chat(text="changed")

    def test_approval_restart_multi_tool_and_owner_isolation(self):
        wait = self.chat(AssistantMessage("", (CALC, SAVE)), YES, YES, names=["remember", "calculate"])
        self.assertEqual(wait["approval"], asdict(SAVE))
        self.app.store = SqliteStore(self.root)
        with self.assertRaisesRegex(Problem, "not_found"):
            self.app.decide("b", self.sid, "one", "s1", True)
        with self.assertRaisesRegex(Problem, "busy"):
            self.chat(key="two")
        with self.assertRaisesRegex(Problem, "conflict"):
            self.app.decide("a", self.sid, "one", "unrelated", True)
        self.script.answers.append(DONE)
        done = self.app.decide("a", self.sid, "one", "s1", True)
        self.assertEqual(done, self.app.decide("a", self.sid, "one", "s1", True))
        with self.assertRaisesRegex(Problem, "conflict"):
            self.app.decide("a", self.sid, "one", "s1", False)
        query = ToolCall("q", "recall", {"query": "tea"})
        self.assertEqual(self.tools.execute("a", query, ()), "green tea")
        self.assertEqual(self.tools.execute("b", query, ()), "No matching notes.")

    def test_human_reject_and_model_reject(self):
        self.chat(AssistantMessage("", (SAVE,)), YES, names=["remember"])
        self.script.answers.append(DONE)
        self.app.decide("a", self.sid, "one", "s1", False)
        self.assertEqual(self.script.calls[-1][0].messages[-1].text, "Denied by user.")
        self.chat(AssistantMessage("", (CALC,)), Decision(False, "irrelevant"), DONE, key="two")
        self.assertEqual(self.script.calls[-1][0].messages[-1].text, "Denied: irrelevant")

    def test_disabled_and_invalid_calls_are_rejected_before_execution(self):
        bad = ToolCall("bad", "calculate", {"a": "1", "b": 2, "operation": "add"})
        self.chat(AssistantMessage("", (SAVE, bad)), DONE)
        self.assertEqual(len(self.script.calls), 2)
        self.assertTrue(all(r.text.startswith("Denied") for r in self.script.calls[-1][0].messages[-2:]))

    def test_crash_after_side_effect_before_checkpoint(self):
        self.chat(AssistantMessage("", (SAVE,)), YES, names=["remember"])
        record = self.store.record

        def crash(sid, key, kind, data, status="running"):
            if kind == "tool":
                raise RuntimeError("power loss")
            record(sid, key, kind, data, status)

        with patch.object(self.store, "record", side_effect=crash), self.assertRaises(RuntimeError):
            self.app.decide("a", self.sid, "one", "s1", True)
        self.assertEqual(self.chat(DONE, names=["remember"])["status"], "done")
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notes").fetchone()[0], 1)

    def test_cancel_and_retry_provider(self):
        with self.assertRaisesRegex(Problem, "provider_unavailable"):
            self.chat(Problem("provider_unavailable"))
        self.assertEqual(self.chat(DONE)["status"], "done")
        with self.assertRaises(Problem):
            self.chat(Problem("provider_unavailable"), key="two")
        self.assertEqual(self.app.cancel("a", self.sid, "two")["status"], "cancelled")
        self.chat(DONE, key="three")
        self.assertEqual(len(self.script.calls[-1][0].messages), 3)

    def test_iteration_and_lock(self):
        self.app.max_iterations = 1
        self.assertEqual(self.chat(AssistantMessage("", (CALC,)), YES)["status"], "limit")
        with self.store.lock("a", self.sid), self.assertRaisesRegex(Problem, "busy"):
            self.chat(key="two")
