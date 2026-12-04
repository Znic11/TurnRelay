from itertools import islice
import json
from ...domain import decode


def recent_messages(newest_first):
    complete, turn, size = [], [], 0
    for kind, raw in islice(newest_first, 161):
        size += len(raw)
        if size > 24000:
            break
        turn.append(decode(kind, json.loads(raw)))
        if kind == "user":
            complete.extend(turn)
            turn = []
    return list(reversed(complete))


class RunSummary:
    def summary(self, sid, key):
        status = self.run(sid, key)["status"]
        steps = self.steps(sid, key)
        out = {"session_id": sid, "request_id": key, "status": status}
        if status == "done":
            out["text"] = steps[-1][1]["text"]
        if status == "waiting":
            call_id = steps[-1][1]["call_id"]
            calls = next(d["calls"] for k, d in reversed(steps) if k == "assistant")
            out["approval"] = next(c for c in calls if c["id"] == call_id)
        return out

