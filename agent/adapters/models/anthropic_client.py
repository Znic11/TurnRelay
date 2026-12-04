from ...domain import AssistantMessage, ToolCall, ToolResult
from .base import DECISION_SCHEMA, HttpModelClient, append_parts, reply


class AnthropicClient(HttpModelClient):
    def request(self, ctx, settings, model):
        messages = []
        for msg in ctx.messages:
            if isinstance(msg, AssistantMessage):
                blocks = [{"type": "text", "text": msg.text}] if msg.text else []
                blocks.extend({"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in msg.calls)
                append_parts(messages, "assistant", "content", blocks)
            elif isinstance(msg, ToolResult):
                append_parts(messages, "user", "content", [{"type": "tool_result", "tool_use_id": msg.call_id,
                                                            "content": msg.text}])
            else:
                append_parts(messages, "user", "content", [{"type": "text", "text": msg.text}])
        body = {"model": model, "system": ctx.instruction, "messages": messages, "max_tokens": 1024}
        if ctx.tools:
            body["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in ctx.tools]
        if ctx.output == "decision" or ctx.json_schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": ctx.json_schema or DECISION_SCHEMA}}
        if settings.effort:
            body.setdefault("output_config", {})["effort"] = settings.effort
        return self.base + "/messages", {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, body

    def parse(self, body, output):
        if body["stop_reason"] not in ("end_turn", "tool_use", "stop_sequence"):
            raise ValueError("Incomplete response")
        blocks = body["content"]
        calls = [ToolCall(b["id"], b["name"], b["input"]) for b in blocks if b["type"] == "tool_use"]
        text = "".join(b["text"] for b in blocks if b["type"] == "text")
        return reply(text, calls, output)
