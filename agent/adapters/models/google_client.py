from urllib.parse import quote
from uuid import uuid4

from ...domain import AssistantMessage, ToolCall, ToolResult
from .base import DECISION_SCHEMA, HttpModelClient, append_parts, reply


class GoogleClient(HttpModelClient):
    def request(self, ctx, settings, model):
        messages, by_id = [], {}
        for msg in ctx.messages:
            if isinstance(msg, AssistantMessage):
                parts = msg.continuation.get("gemini_parts")
                if parts is None:
                    parts = [{"text": msg.text}] if msg.text else []
                    parts.extend({"functionCall": {"name": c.name, "args": c.arguments}} for c in msg.calls)
                native = [p["functionCall"] for p in parts if "functionCall" in p]
                for call, part in zip(msg.calls, native, strict=True):
                    by_id[call.id] = part
                append_parts(messages, "model", "parts", parts.copy())
            elif isinstance(msg, ToolResult):
                call = by_id[msg.call_id]
                response = {"name": call["name"], "response": {"result": msg.text}}
                if call.get("id"):
                    response["id"] = call["id"]
                append_parts(messages, "user", "parts", [{"functionResponse": response}])
            else:
                append_parts(messages, "user", "parts", [{"text": msg.text}])
        config = {"maxOutputTokens": 2048}
        if ctx.output == "decision" or ctx.json_schema:
            config.update(responseMimeType="application/json", responseJsonSchema=ctx.json_schema or DECISION_SCHEMA)
        if settings.effort:
            config["thinkingConfig"] = {"thinkingLevel": settings.effort.upper()}
        body = {"systemInstruction": {"parts": [{"text": ctx.instruction}]}, "contents": messages,
                "generationConfig": config}
        if ctx.tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t.name, "description": t.description, "parametersJsonSchema": t.parameters} for t in ctx.tools]}]
        endpoint = self.base + "/models/" + quote(model.removeprefix("models/"), safe="") + ":generateContent"
        return endpoint, {"x-goog-api-key": self.api_key}, body

    def parse(self, body, output):
        candidate = body["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise ValueError("Incomplete response")
        parts = candidate["content"]["parts"]
        calls, visible, replay = [], [], []
        for part in parts:
            if part.get("thought"):
                # A signed reasoning part can be replayed using its opaque signature and empty text.
                if "thoughtSignature" in part:
                    replay.append({"thought": True, "text": "", "thoughtSignature": part["thoughtSignature"]})
                continue
            if "functionCall" in part:
                call = part["functionCall"]
                calls.append(ToolCall(call.get("id") or uuid4().hex, call["name"], call.get("args", {})))
            elif "text" in part:
                visible.append(part["text"])
            else:
                raise ValueError("Unsupported output part")
            replay.append(part)
        return reply("".join(visible), calls, output, {"gemini_parts": replay} if calls else None)
