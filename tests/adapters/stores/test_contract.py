import tempfile
import unittest

from agent.adapters.stores.jsonl import JsonlSessionStore
from agent.adapters.stores.sqlite import SqliteStore
from agent.domain import Problem, UserMessage, AssistantMessage


class Contract:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.store = self.adapter(self.root)
        self.sid = self.store.create("owner")

    def test_reopen_history_ownership_and_pagination(self):
        s, sid = self.store, self.sid
        with s.lock("owner", sid):
            s.begin(sid, "1", "hello", [])
            # Payload recorded by the previous release.
            s.record(sid, "1", "assistant", {"text": "hi", "calls": []}, "done")
        other = self.adapter(self.root)
        self.assertEqual(other.sessions("owner", ""), [sid])
        self.assertEqual(other.sessions("other", ""), [])
        with self.assertRaisesRegex(Problem, "not_found"):
            other.events("other", sid)
        rows = s.events("owner", sid)
        self.assertEqual(other.events("owner", sid, rows[0]["seq"]), rows[1:])
        self.assertEqual(other.past(sid, "2"), [UserMessage("hello"), AssistantMessage("hi")])
        self.assertEqual(other.summary(sid, "1")["text"], "hi")

    def test_idempotency_busy_conflict_and_lock(self):
        with self.store.lock("owner", self.sid):
            self.store.begin(self.sid, "key", "text", ["calculate"])
            self.store.begin(self.sid, "key", "text", ["calculate"])
            with self.assertRaisesRegex(Problem, "conflict"):
                self.store.begin(self.sid, "key", "other", [])
            with self.assertRaisesRegex(Problem, "busy"):
                self.store.begin(self.sid, "new", "other", [])
            with self.assertRaisesRegex(Problem, "busy"):
                with self.adapter(self.root).lock("owner", self.sid):
                    self.fail("concurrent writer acquired the same session")
        self.assertEqual(len(self.store.steps(self.sid, "key")), 1)


class SQLiteContract(Contract, unittest.TestCase):
    adapter = SqliteStore


class JsonlContract(Contract, unittest.TestCase):
    adapter = JsonlSessionStore

    def test_uncommitted_tail_recovery(self):
        path = self.store.path(self.sid)
        with self.store.lock("owner", self.sid):
            self.store.begin(self.sid, "key", "hello", [])
            with path.open("ab") as f:
                f.write(b'{"incomplete":')
            self.assertEqual(len(self.store.events("owner", self.sid)), 1)
            self.store.record(self.sid, "key", "assistant", {"text": "hi", "calls": []}, "done")
        self.assertEqual(self.adapter(self.root).summary(self.sid, "key")["text"], "hi")
        self.assertNotIn("incomplete", path.read_text())

    def test_invalid_session_id(self):
        with self.assertRaisesRegex(Problem, "not_found"):
            self.store.events("owner", "../private")
