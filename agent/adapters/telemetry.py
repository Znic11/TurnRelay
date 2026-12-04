"""Per-process metrics and optional OTLP generation traces. No prompt or secret logging."""
from base64 import b64encode
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import time

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from opentelemetry.trace import get_current_span
from ..app.events import trace_id

session_id = ContextVar("turnrelay.session", default="")
request_id = ContextVar("turnrelay.request", default="")


class JsonLog(logging.Formatter):
    def format(self, record):
        return json.dumps({"time": self.formatTime(record), "level": record.levelname, "logger": record.name,
                           "event": record.getMessage(), "session_id": session_id.get(),
                           "request_id": request_id.get()}, ensure_ascii=False)


class Telemetry:
    def __init__(self, url="", public="", secret="", processor=None):
        self.registry = CollectorRegistry()
        self.requests = Histogram("turnrelay_http_seconds", "HTTP request duration", ("route","method","status"), registry=self.registry)
        self.models = Histogram("turnrelay_model_seconds", "Model attempt duration", ("model","role","status"), registry=self.registry)
        self.tokens = Counter("turnrelay_model_tokens", "Reported model tokens", ("model","direction"), registry=self.registry)
        self.failovers = Counter("turnrelay_model_failovers", "Switches to a fallback model", registry=self.registry)
        self.provider = TracerProvider(resource=Resource.create({"service.name":"turnrelay"}))
        if url:
            auth = b64encode(f"{public}:{secret}".encode()).decode()
            exporter = OTLPSpanExporter(endpoint=url.rstrip("/")+"/api/public/otel/v1/traces",
                                        headers={"Authorization":"Basic "+auth}, timeout=5)
            processor = BatchSpanProcessor(exporter)
        if processor:
            self.provider.add_span_processor(processor)
        self.tracer = self.provider.get_tracer("turnrelay")

    @contextmanager
    def attempt(self, model, role):
        with self.tracer.start_as_current_span("model."+role, attributes={
            "langfuse.observation.type":"generation", "langfuse.observation.model.name":model,
            "gen_ai.request.model":model,"session.id":session_id.get(),"turnrelay.request_id":request_id.get()
        }, record_exception=False, set_status_on_exception=False) as span:
            start = time.monotonic()
            stats = {"status":"transport"}
            try:
                yield stats
            finally:
                self.models.labels(model,role,str(stats["status"])).observe(time.monotonic()-start)
                usage = stats.get("usage") or {}
                details = {}
                for label, aliases in (("input",("input_tokens","prompt_tokens","promptTokenCount")),
                                       ("output",("output_tokens","completion_tokens","candidatesTokenCount"))):
                    count = next((usage[k] for k in aliases if type(usage.get(k)) is int),None)
                    if count is not None and count >= 0:
                        self.tokens.labels(model,label).inc(count)
                        details[label] = count
                        span.set_attribute("gen_ai.usage."+label+"_tokens",count)
                if details:
                    span.set_attribute("langfuse.observation.usage_details",json.dumps(details))
                span.set_attribute("turnrelay.status", str(stats["status"]))

    def render(self):
        return generate_latest(self.registry)

    def close(self):
        self.provider.shutdown()


class RequestTelemetry:
    def __init__(self, app, telemetry):
        self.app, self.telemetry = app, telemetry

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope,receive,send)
        if scope["path"] in ("/metrics","/health/live","/health/ready"):
            return await self.app(scope,receive,send)
        status = 500
        start = time.monotonic()
        async def capture(event):
            nonlocal status
            if event["type"] == "http.response.start":
                status = event["status"]
            await send(event)
        with self.telemetry.tracer.start_as_current_span("http.request", record_exception=False, set_status_on_exception=False) as span:
            try:
                await self.app(scope,receive,capture)
            finally:
                route = getattr(scope.get("route"),"path","unmatched")
                span.update_name(scope["method"]+" "+route)
                span.set_attribute("http.response.status_code", status)
                self.telemetry.requests.labels(route,scope["method"],str(status)).observe(time.monotonic()-start)


@contextmanager
def turn_context(sid, key):
    session = session_id.set(sid)
    request = request_id.set(key)
    span = get_current_span()
    span.set_attribute("langfuse.session.id",sid)
    span.set_attribute("turnrelay.request_id",key)
    ident = span.get_span_context()
    current = trace_id.set(format(ident.trace_id,"032x") if ident.is_valid else None)
    try:
        yield
    finally:
        request_id.reset(request)
        session_id.reset(session)
        trace_id.reset(current)
