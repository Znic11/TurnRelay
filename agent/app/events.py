from contextvars import ContextVar

# Per-execution observer. A CLI or background worker can run the same use case without one.
event_sink = ContextVar("turnrelay.event_sink", default=None)
trace_id = ContextVar("turnrelay.trace_id", default=None)


def emit(kind, data):
    sink = event_sink.get()
    if sink:
        sink(kind, data)
