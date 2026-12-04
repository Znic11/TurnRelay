from contextlib import contextmanager
import httpx
import json
import re

from .base import HttpModelClient
from .openai_stream import read_completion
from ...app.events import event_sink

from ...domain import AssistantMessage, Decision, Problem, ToolCall, ToolResult, UserMessage





def wire(message):
    if isinstance(message, UserMessage):
        return {"role": "user", "content": message.text}
    if isinstance(message, ToolResult):
        return {"role": "tool", "tool_call_id": message.call_id, "content": message.text}
    result = {"role": "assistant", "content": message.text or None}
    if message.calls:
        result["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
            for c in message.calls]
    return result


def parse_choice(choice, output):
    try:
        msg = choice["message"]
        if choice["finish_reason"] not in ("stop", "tool_calls"):
            raise ValueError
        text = msg.get("content") or ""
        if not isinstance(text, str) or len(text) > 16000:
            raise ValueError
        raw = msg.get("tool_calls") or []
        if not isinstance(raw, list) or len(raw) > 6:
            raise ValueError
        if output == "decision":
            obj = json.loads(text)
            if raw or type(obj["allow"]) is not bool or not isinstance(obj["reason"], str):
                raise ValueError
            return Decision(obj["allow"], obj["reason"][:500])
        calls = []
        for item in raw:
            func = item["function"]
            if (item["type"] != "function" or not re.fullmatch(r"[\w.-]{1,128}", item["id"])
                    or not re.fullmatch(r"[\w-]{1,64}", func["name"]) or len(func["arguments"]) > 4096):
                raise ValueError
            args = json.loads(func["arguments"])
            if not isinstance(args, dict):
                raise ValueError
            calls.append(ToolCall(item["id"], func["name"], args))
        if not calls and not text.strip():
            raise ValueError
        return AssistantMessage(text, tuple(calls))
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        raise Problem("invalid_model_output") from None


class OpenAIClient(HttpModelClient):
    @contextmanager
    def exchange(self, endpoint, headers, payload, context):
        if context.streamable and event_sink.get():
            with self.http.stream("POST", endpoint, headers=headers, json={**payload, "stream":True}) as response:
                def decode():
                    try:
                        return read_completion(response)
                    except httpx.TransportError:
                        raise Problem("incomplete_stream") from None
                yield response, decode
        else:
            with super().exchange(endpoint, headers, payload, context) as result:
                yield result

    def request(self, context, settings, model):
        payload = {"messages": [{"role": "system", "content": context.instruction}] + [wire(m) for m in context.messages],
                   "max_tokens": 1024 if context.output == "assistant" else 256}
        if context.tools:
            payload["tools"] = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.parameters}} for t in context.tools]
        if context.output == "decision" or context.json_schema:
            payload["response_format"] = {"type": "json_object"}
        if settings.effort:
            payload["reasoning_effort"] = settings.effort
        payload["model"] = model
        return self.base + "/chat/completions", {"Authorization": "Bearer " + self.api_key}, payload

    def parse(self, body, output):
        return parse_choice(body["choices"][0], output)
