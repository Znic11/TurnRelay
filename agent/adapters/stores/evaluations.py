import json
import time
from uuid import uuid4


class EvaluationStore:
    def __init__(self, db):
        self.db = db
        with db.connection() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS evaluations(
              backend TEXT,owner TEXT,sid TEXT,request TEXT,judge TEXT,lease TEXT,expires BIGINT,
              report TEXT,exported INTEGER DEFAULT 0,PRIMARY KEY(backend,owner,sid,request,judge))""")

    def claim(self, key):
        lease, now = uuid4().hex, int(time.time())
        with self.db.connection() as conn:
            row = conn.execute("""INSERT INTO evaluations(backend,owner,sid,request,judge,lease,expires)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(backend,owner,sid,request,judge) DO UPDATE SET
                lease=excluded.lease,expires=excluded.expires WHERE evaluations.report IS NULL AND evaluations.expires<?""",
                (*key,lease,now+1800,now))
            return lease if row.rowcount else None

    def finish(self, key, lease, report):
        with self.db.connection() as conn:
            conn.execute("""UPDATE evaluations SET report=?,expires=0 WHERE
                 backend=? AND owner=? AND sid=? AND request=? AND judge=? AND lease=?""",
                 (report,*key,lease))

    def report(self, key):
        with self.db.connection() as conn:
            row = conn.execute("""SELECT report,exported FROM evaluations WHERE
                backend=? AND owner=? AND sid=? AND request=? AND judge=?""",key).fetchone()
            return (json.loads(row[0]),bool(row[1])) if row and row[0] else (None,False)

    def exported(self, key):
        with self.db.connection() as conn:
            conn.execute("""UPDATE evaluations SET exported=1 WHERE backend=? AND owner=? AND sid=? AND request=? AND judge=?""",key)
