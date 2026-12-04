from hmac import compare_digest
import time
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ...domain import Problem
from ..telemetry import RequestTelemetry, turn_context
from .stream import turn_stream


RequestID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,96}$")]


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: RequestID
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
    tools: list[Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]] = Field(default_factory=list, max_length=64)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    call_id: str = Field(min_length=1, max_length=128)
    allow: bool


class Document(BaseModel):
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64000)]


def web(service, tokens, admit, lifespan=None, *, knowledge=None, telemetry=None, metrics_token=""):
    app = FastAPI(title="TurnRelay", version="1.0", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)
    if telemetry:
        app.add_middleware(RequestTelemetry, telemetry=telemetry)

        @app.get("/metrics", include_in_schema=False)
        def metrics(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
            if metrics_token and (not auth or not compare_digest(auth.credentials.encode(), metrics_token.encode())):
                raise HTTPException(401, "invalid_scrape_token")
            return Response(telemetry.render(), media_type="text/plain; version=0.0.4")

    def identity(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if auth:
            supplied = auth.credentials.encode()
            for owner, secret in tokens.items():
                if compare_digest(supplied, secret.encode()):
                    admit(owner, int(time.time() // 60), 120)
                    return owner
        raise HTTPException(401, "invalid_token", headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(Problem)
    async def failure(request, exc):
        codes = {"not_found": 404, "conflict": 409, "busy": 409, "unknown_feature": 422,
                 "provider_rejected": 502, "invalid_model_output": 502, "provider_unavailable": 503,
                 "rate_limit": 429, "retrieval_unavailable": 503, "invalid_retrieval_output": 502,
                 "incomplete_stream": 502}
        return JSONResponse({"detail": exc.code}, status_code=codes.get(exc.code, 500))

    @app.get("/health/live")
    def live():
        return {"status": "up"}

    @app.get("/health/ready")
    def ready():
        service.store.ready()
        return {"status": "ready"}

    if knowledge:
        @app.put("/knowledge/documents")
        def ingest(body: Document, owner: str = Depends(identity)):
            return {"source": body.source, "chunks": knowledge.ingest(owner,body.source,body.text)}

    @app.get("/tools")
    def catalog(owner: str = Depends(identity)):
        return list(service.tools.catalog.values())

    @app.post("/sessions", status_code=201)
    def create(owner: str = Depends(identity)):
        return {"session_id": service.store.create(owner)}

    @app.get("/sessions")
    def sessions(after: str = "", owner: str = Depends(identity)):
        return service.store.sessions(owner, after)

    @app.get("/sessions/{sid}/events")
    def events(sid: str, after: int = Query(0, ge=0), owner: str = Depends(identity)):
        rows = service.store.events(owner, sid, after)
        for row in rows:
            if row["kind"] == "assistant":
                row["data"].pop("continuation", None)
        return rows

    @app.post("/sessions/{sid}/messages")
    def chat(sid: str, body: Chat, owner: str = Depends(identity)):
        with turn_context(sid,body.request_id):
            return service.chat(owner, sid, body.request_id, body.text, body.tools)

    @app.post("/sessions/{sid}/messages/stream")
    def stream(sid: str, body: Chat, owner: str = Depends(identity)):
        service.store.events(owner,sid,0)
        return turn_stream(service.chat,sid,body.request_id,owner,sid,body.request_id,body.text,body.tools)

    @app.post("/sessions/{sid}/runs/{key}/decision")
    def decide(sid: str, key: RequestID, body: Approval, owner: str = Depends(identity)):
        with turn_context(sid,key):
            return service.decide(owner, sid, key, body.call_id, body.allow)

    @app.post("/sessions/{sid}/runs/{key}/cancel")
    def cancel(sid: str, key: RequestID, owner: str = Depends(identity)):
        return service.cancel(owner, sid, key)

    return app
