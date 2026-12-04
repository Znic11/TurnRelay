class SummaryCheckpoints:
    def __init__(self, db, backend):
        self.db = db
        self.backend = backend
        with db.connection() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS summaries(
                backend TEXT, owner TEXT, sid TEXT, cursor INTEGER NOT NULL, content TEXT NOT NULL,
                PRIMARY KEY(backend,owner,sid))""")

    def load(self, owner, sid):
        with self.db.connection() as conn:
            row = conn.execute("SELECT cursor,content FROM summaries WHERE backend=? AND owner=? AND sid=?",
                               (self.backend, owner, sid)).fetchone()
            return tuple(row) if row else (0, "")

    def save(self, owner, sid, cursor, text):
        with self.db.connection() as conn:
            conn.execute("""INSERT INTO summaries VALUES (?,?,?,?,?)
                ON CONFLICT(backend,owner,sid) DO UPDATE SET cursor=excluded.cursor,content=excluded.content
                WHERE excluded.cursor>summaries.cursor""",(self.backend, owner, sid, cursor, text))
