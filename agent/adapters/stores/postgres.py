"""PostgreSQL session and resource storage in the dedicated turnrelay schema."""
from contextlib import contextmanager
from hashlib import blake2b

from psycopg_pool import ConnectionPool
import psycopg

from ...domain import Problem
from .relational import RelationalStore, SCHEMA


class BoundConnection:
    """The shared relational queries use positional question-mark bind parameters."""
    def __init__(self, connection):
        self.raw = connection

    def execute(self, sql, params=()):
        return self.raw.execute(sql.replace("?", "%s"), params)


class PostgresStore(RelationalStore):
    def __init__(self, dsn):
        self.dsn = dsn
        options = {"options": "-csearch_path=turnrelay,public", "connect_timeout": 5}
        # Session-scoped locks use independent connections so lock holders cannot starve the query pool.
        self.pool = ConnectionPool(dsn, kwargs=options, min_size=1, max_size=12, timeout=8, open=False)
        self.pool.open(wait=True, timeout=12)
        try:
            with self.connection() as db:
                db.execute("SELECT pg_advisory_xact_lock(724901734)")
                db.execute("CREATE SCHEMA IF NOT EXISTS turnrelay")
                ddl = SCHEMA.replace("seq INTEGER PRIMARY KEY", "seq BIGSERIAL PRIMARY KEY")
                ddl = ddl.replace("CREATE TABLE IF NOT EXISTS notes(owner", "CREATE TABLE IF NOT EXISTS notes(note_seq BIGSERIAL, owner")
                for statement in ddl.split(";"):
                    if statement.strip():
                        db.execute(statement)
        except BaseException:
            self.pool.close()
            raise

    @contextmanager
    def connection(self):
        with self.pool.connection() as conn:
            yield BoundConnection(conn)

    @contextmanager
    def lock(self, owner, sid):
        with self.connection() as db:
            self.access(db, owner, sid)
        lock_id = int.from_bytes(blake2b(sid.encode(), digest_size=8, person=b"turnrelay").digest(), "big", signed=True)
        with psycopg.connect(self.dsn, autocommit=True, connect_timeout=5) as guard:
            if not guard.execute("SELECT pg_try_advisory_lock(%s)", (lock_id,)).fetchone()[0]:
                raise Problem("busy")
            yield

    def find_notes(self, owner, query):
        with self.connection() as db:
            rows = db.execute("SELECT text FROM notes WHERE owner=? AND strpos(lower(text),lower(?))>0 ORDER BY note_seq DESC LIMIT 5",
                              (owner, query))
            return [r[0] for r in rows]

    def close(self):
        self.pool.close()
