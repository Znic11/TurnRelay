from contextlib import contextmanager, nullcontext
import json
import logging
import re
import time

import httpx

from ...domain import AssistantMessage, Decision, Problem

log = logging.getLogger("turnrelay.model")
DECISION_SCHEMA = {"type": "object", "properties": {"allow": {"type": "boolean"}, "reason": {"type": "string"}},
                   "required": ["allow", "reason"], "additionalProperties": False}


def reply(text, calls, output, continuation=None):
    if not isinstance(text, str) or len(text) > 16000 or len(calls) > 6:
        raise ValueError("Invalid response size")
    if not calls and not text.strip():
        raise ValueError("Empty response")
    for call in calls:
        if (not re.fullmatch(r"[\w.-]{1,128}", call.id) or not re.fullmatch(r"[\w-]{1,64}", call.name)
                or not isinstance(call.arguments, dict) or len(json.dumps(call.arguments)) > 4096):
            raise ValueError("Invalid tool call")
    if output == "decision":
        obj = json.loads(text)
        if calls or type(obj["allow"]) is not bool or not isinstance(obj["reason"], str):
            raise ValueError("Invalid decision")
        return Decision(obj["allow"], obj["reason"][:500])
    return AssistantMessage(text, tuple(calls), continuation or {})


class HttpModelClient:
    def __init__(self, http, url, api_key, telemetry=None, attempts=3):
        self.http = http
        self.base = url.rstrip("/")
        self.api_key = api_key
        self.telemetry = telemetry
        self.attempts = attempts

    @contextmanager
    def exchange(self, endpoint, headers, payload, context):
        response = self.http.post(endpoint, headers=headers, json=payload)
        yield response, response.json

    def generate(self, context, settings):
        models = list(dict.fromkeys([settings.model, *(m.strip() for m in settings.fallback.split(",") if m.strip())]))
        for index, model in enumerate(models):
            if index:
                log.warning("fallback model=%s role=%s", model, context.output)
                if self.telemetry:
                    self.telemetry.failovers.inc()
            endpoint, headers, payload = self.request(context, settings, model)
            for attempt in range(self.attempts):
                wait = 0.5 * 2**attempt
                observer = self.telemetry.attempt(model, context.output) if self.telemetry else nullcontext({})
                with observer as stats:
                    try:
                        with self.exchange(endpoint, headers, payload, context) as (response, decode):
                            stats["status"] = response.status_code
                            if response.is_success:
                                try:
                                    data = decode()
                                    stats["usage"] = data.get("usage") or data.get("usageMetadata")
                                    return self.parse(data, context.output)
                                except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError):
                                    raise Problem("invalid_model_output") from None
                            if response.status_code == 404 and index+1 < len(models):
                                break
                            if response.status_code not in (408, 429, 500, 502, 503, 504, 529):
                                raise Problem("provider_rejected")
                            delay = response.headers.get("Retry-After", "")
                            if delay.isdecimal():
                                wait = max(wait, min(20, int(delay)))
                    except httpx.TransportError:
                        stats["status"] = "transport"
                log.warning("model_retry model=%s role=%s attempt=%s status=%s", model, context.output, attempt+1, stats["status"])
                if attempt+1 < self.attempts:
                    time.sleep(wait)
        raise Problem("provider_unavailable")


def append_parts(messages, role, field, parts):
    if messages and messages[-1]["role"] == role:
        messages[-1][field].extend(parts)
    else:
        messages.append({"role": role, field: parts})
