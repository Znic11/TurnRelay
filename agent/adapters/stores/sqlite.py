from contextlib import closing, contextmanager
import fcntl
from pathlib import Path
import sqlite3

from ...domain import Problem
from .relational import RelationalStore, SCHEMA


class SqliteStore(RelationalStore):
    def __init__(self, directory):
        root = Path(directory)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / "agent.sqlite3"
        self.locks = root / "locks"
        self.locks.mkdir(mode=0o700, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    @contextmanager
    def lock(self, owner, sid):
        with self.connection() as db:
            self.access(db, owner, sid)
        # The kernel releases this lock on worker exit, including abnormal termination.
        with (self.locks / sid).open("a") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Problem("busy") from None
            yield

    def find_notes(self, owner, query):
        with self.connection() as db:
            rows = db.execute("SELECT text FROM notes WHERE owner=? AND instr(lower(text),lower(?))>0 ORDER BY rowid DESC LIMIT 5", (owner, query))
            return [r[0] for r in rows]
