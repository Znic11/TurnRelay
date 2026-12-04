"""One append-only journal per session. Callers hold lock() across a modifying use case."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from ...domain import Problem
from .view import RunSummary, recent_messages


class JsonlSessionStore(RunSummary):
    def __init__(self, directory):
        self.root = Path(directory) / "sessions-jsonl"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def path(self, sid):
        if not re.fullmatch("[0-9a-f]{32}", sid):
            raise Problem("not_found")
        return self.root / (sid + ".jsonl")

    def ready(self):
        if not self.root.is_dir():
            raise OSError("Journal directory unavailable")

    @staticmethod
    def line(row):
        return (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()

    def create(self, owner):
        sid = uuid4().hex
        final = self.path(sid)
        temp = final.with_suffix(".tmp")
        with temp.open("xb") as f:
            f.write(self.line({"version": 1, "owner": owner}))
            f.flush()
            os.fsync(f.fileno())
        os.link(temp, final)
        temp.unlink()
        directory = os.open(self.root, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return sid

    def owner(self, sid):
        try:
            with self.path(sid).open("rb") as f:
                return json.loads(f.readline())["owner"]
        except FileNotFoundError:
            raise Problem("not_found") from None

    def check(self, owner, sid):
        if self.owner(sid) != owner:
            raise Problem("not_found")

    @contextmanager
    def lock(self, owner, sid):
        self.check(owner, sid)
        with self.path(sid).open("rb") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Problem("busy") from None
            yield

    def sessions(self, owner, after=""):
        out = []
        for path in sorted(self.root.glob("*.jsonl")):
            if path.stem > after and self.owner(path.stem) == owner:
                out.append(path.stem)
                if len(out) == 100:
                    break
        return out

    def _rows(self, sid):
        with self.path(sid).open("rb") as f:
            next(f)
            for seq, line in enumerate(f, 1):
                if not line.endswith(b"\n"):
                    break
                yield {"seq": seq, **json.loads(line)}

    def _append(self, sid, row):
        with self.path(sid).open("r+b") as f:
            # Repair only an unterminated tail left by a crash, under the session writer lock.
            end = f.seek(0, os.SEEK_END)
            if not end:
                raise OSError("Missing journal header")
            pos = end
            while pos:
                start = max(0, pos - 8192)
                f.seek(start)
                block = f.read(pos - start)
                boundary = block.rfind(b"\n")
                if boundary >= 0:
                    f.seek(start + boundary + 1)
                    break
                pos = start
            else:
                raise OSError("Missing journal header")
            f.write(self.line(row))
            f.truncate()
            f.flush()
            os.fsync(f.fileno())

    def begin(self, sid, key, text, names):
        active = {}
        existing = None
        for row in self._rows(sid):
            active[row["key"]] = row["status"]
            if row["key"] == key and row["kind"] == "user":
                existing = row
        if existing:
            if existing["data"]["text"] != text or existing["names"] != names:
                raise Problem("conflict")
            return {"status": active[key], "names": names}
        if any(status in ("running", "waiting") for status in active.values()):
            raise Problem("busy")
        self._append(sid, {"key": key, "kind": "user", "data": {"text": text}, "status": "running", "names": names})
        return {"status": "running", "names": names}

    def run(self, sid, key):
        state = {}
        for row in self._rows(sid):
            if row["key"] == key:
                state["status"] = row["status"]
                if row["kind"] == "user":
                    state["names"] = row["names"]
        if not state:
            raise Problem("not_found")
        return state

    def record(self, sid, key, kind, data, status="running"):
        self._append(sid, {"key": key, "kind": kind, "data": data, "status": status})

    def steps(self, sid, key):
        return [(r["kind"], r["data"]) for r in self._rows(sid) if r["key"] == key]

    def past(self, sid, key):
        rows = list(self._rows(sid))
        done = {r["key"] for r in rows if r["status"] == "done" and r["key"] != key}
        return recent_messages((r["kind"], json.dumps(r["data"], ensure_ascii=False)) for r in reversed(rows)
                               if r["key"] in done and r["kind"] in ("user", "assistant", "tool"))

    def events(self, owner, sid, after=0):
        self.check(owner, sid)
        out = []
        for r in self._rows(sid):
            if r["seq"] > after:
                out.append({"seq": r["seq"], "request_id": r["key"], "kind": r["kind"], "data": r["data"]})
                if len(out) == 100:
                    break
        return out
