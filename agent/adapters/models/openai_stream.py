import json
from ...app.events import emit
from ...domain import Problem


def read_completion(response):
    fragments, calls = [], {}
    finish, usage = None, {}
    for line in response.iter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        event = json.loads(data)
        if "error" in event:
            raise Problem("provider_unavailable")
        usage = event.get("usage") or usage
        for choice in event.get("choices", []):
            delta = choice.get("delta", {})
            if piece := delta.get("content"):
                fragments.append(piece)
                emit("delta", {"text":piece})
            for piece in delta.get("tool_calls") or []:
                index = piece["index"]
                if type(index) is not int or not 0 <= index < 6:
                    raise ValueError("Invalid tool index")
                call = calls.setdefault(index, {"id":"","type":"function","function":{"name":"","arguments":""}})
                call["id"] += piece.get("id") or ""
                for field in ("name","arguments"):
                    call["function"][field] += (piece.get("function") or {}).get(field) or ""
            finish = choice.get("finish_reason") or finish
    if not finish:
        raise Problem("incomplete_stream")
    return {"choices":[{"finish_reason":finish,"message":{"content":"".join(fragments),
                        "tool_calls":[calls[i] for i in sorted(calls)]}}], "usage":usage}
