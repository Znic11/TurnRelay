import asyncio
from contextlib import suppress
import json
from fastapi.responses import StreamingResponse

from ...app.events import event_sink
from ...domain import Problem
from ..telemetry import turn_context


def turn_stream(action, sid, key, *args):
    async def events():
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()
        def push(kind, data):
            loop.call_soon_threadsafe(queue.put_nowait, (kind, data))
        def work():
            mark = event_sink.set(push)
            try:
                with turn_context(sid,key):
                    result = action(*args)
                push("interrupt" if result["status"] == "waiting" else "done", result)
            except Problem as exc:
                push("error", {"detail": exc.code})
            except Exception:
                push("error", {"detail":"internal_error"})
            finally:
                event_sink.reset(mark)
                push(None,None)

        task = asyncio.create_task(asyncio.to_thread(work))
        try:
            yield ": connected\n\n"
            while True:
                try:
                    kind, data = await asyncio.wait_for(queue.get(), timeout=10)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if kind is None:
                    break
                yield "event: " + kind + "\ndata: " + json.dumps(data,ensure_ascii=False) + "\n\n"
        finally:
            # A disconnected client can retrieve the durable outcome by replaying its request ID.
            with suppress(asyncio.CancelledError):
                await asyncio.shield(task)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control":"no-cache", "X-Accel-Buffering":"no"})
