import json
from uuid import uuid4

from ...domain import Problem
from .view import RunSummary, recent_messages


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, owner TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS by_owner ON sessions(owner,id);
CREATE TABLE IF NOT EXISTS runs(sid TEXT NOT NULL REFERENCES sessions(id), key TEXT NOT NULL,
  text TEXT NOT NULL, names TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY(sid,key));
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON runs(sid) WHERE status IN ('running','waiting');
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, sid TEXT NOT NULL, key TEXT NOT NULL,
  kind TEXT NOT NULL, data TEXT NOT NULL, FOREIGN KEY(sid,key) REFERENCES runs(sid,key));
CREATE INDEX IF NOT EXISTS per_run ON events(sid,key,seq);
CREATE INDEX IF NOT EXISTS per_session ON events(sid,seq);
CREATE TABLE IF NOT EXISTS notes(owner TEXT NOT NULL, sid TEXT NOT NULL, key TEXT NOT NULL,
  call_id TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY(sid,key,call_id));
CREATE INDEX IF NOT EXISTS owner_notes ON notes(owner);
CREATE TABLE IF NOT EXISTS quota(owner TEXT PRIMARY KEY, minute INTEGER NOT NULL, count INTEGER NOT NULL);
"""


class RelationalStore(RunSummary):
    @staticmethod
    def access(db, owner, sid):
        if not db.execute("SELECT 1 FROM sessions WHERE id=? AND owner=?", (sid, owner)).fetchone():
            raise Problem("not_found")

    def create(self, owner):
        sid = uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO sessions VALUES (?,?)", (sid, owner))
        return sid

    def sessions(self, owner, after=""):
        with self.connection() as db:
            return [r[0] for r in db.execute(
                "SELECT id FROM sessions WHERE owner=? AND id>? ORDER BY id LIMIT 100", (owner, after))]

    def events(self, owner, sid, after=0):
        with self.connection() as db:
            self.access(db, owner, sid)
            return [dict(seq=r[0], request_id=r[1], kind=r[2], data=json.loads(r[3])) for r in db.execute(
                "SELECT seq,key,kind,data FROM events WHERE sid=? AND seq>? ORDER BY seq LIMIT 100", (sid, after))]

    def begin(self, sid, key, text, names):
        packed = json.dumps(names)
        with self.connection() as db:
            r = db.execute("SELECT text,names FROM runs WHERE sid=? AND key=?", (sid, key)).fetchone()
            if r:
                if (r[0], r[1]) != (text, packed):
                    raise Problem("conflict")
            else:
                if db.execute("SELECT 1 FROM runs WHERE sid=? AND status IN ('running','waiting')", (sid,)).fetchone():
                    raise Problem("busy")
                db.execute("INSERT INTO runs VALUES (?,?,?,?,'running')", (sid, key, text, packed))
                self._append(db, sid, key, "user", {"text": text})
        return self.run(sid, key)

    def run(self, sid, key):
        with self.connection() as db:
            row = db.execute("SELECT status,names FROM runs WHERE sid=? AND key=?", (sid, key)).fetchone()
            if not row:
                raise Problem("not_found")
            return {"status": row[0], "names": json.loads(row[1])}

    @staticmethod
    def _append(db, sid, key, kind, data):
        db.execute("INSERT INTO events(sid,key,kind,data) VALUES (?,?,?,?)",
                   (sid, key, kind, json.dumps(data, ensure_ascii=False)))

    def record(self, sid, key, kind, data, status="running"):
        with self.connection() as db:
            self._append(db, sid, key, kind, data)
            db.execute("UPDATE runs SET status=? WHERE sid=? AND key=?", (status, sid, key))

    def steps(self, sid, key):
        with self.connection() as db:
            return [(r[0], json.loads(r[1])) for r in db.execute(
                "SELECT kind,data FROM events WHERE sid=? AND key=? ORDER BY seq", (sid, key))]

    def past(self, sid, key):
        # Keep complete turns only: cutting between an assistant and a tool breaks model APIs.
        with self.connection() as db:
            rows = db.execute("""SELECT e.key,e.kind,e.data FROM events e JOIN runs r USING(sid,key)
                WHERE e.sid=? AND e.key<>? AND r.status='done' AND e.kind IN ('user','assistant','tool')
                ORDER BY e.seq DESC LIMIT 161""", (sid, key))
            return recent_messages((r[1], r[2]) for r in rows)

    def admit(self, owner, minute, limit):
        with self.connection() as db:
            cur = db.execute("""INSERT INTO quota VALUES (?,?,1) ON CONFLICT(owner) DO UPDATE SET
              count=CASE WHEN quota.minute=excluded.minute THEN quota.count+1 ELSE 1 END,
              minute=excluded.minute WHERE quota.minute<>excluded.minute OR quota.count<?""", (owner, minute, limit))
            if not cur.rowcount:
                raise Problem("rate_limit")

    def ready(self):
        with self.connection() as db:
            db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone()
