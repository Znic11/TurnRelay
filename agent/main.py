"""Composition root: register concrete tools, select the store and model, wire the web entry."""
from contextlib import ExitStack, asynccontextmanager
from dataclasses import dataclass
import argparse
from pathlib import Path
import sys
import logging

import httpx

from .adapters.api.server import serve, prepare_environment
from .adapters.api.web import web
from .adapters.config import Settings
from .adapters.models.anthropic_client import AnthropicClient
from .adapters.models.google_client import GoogleClient
from .adapters.models.openai_client import OpenAIClient
from .adapters.stores.jsonl import JsonlSessionStore
from .adapters.stores.sqlite import SqliteStore
from .adapters.tools.bash import BashTool
from .adapters.tools.calculate import CalculateTool
from .adapters.tools.recall import RecallTool
from .adapters.tools.registry import ToolRegistry
from .adapters.tools.remember import RememberTool
from .app.service import AgentService
from .app.history import RollingHistory
from .app.knowledge import KnowledgeBase
from .adapters.stores.postgres import PostgresStore
from .adapters.stores.summaries import SummaryCheckpoints
from .adapters.stores.knowledge import PgKnowledge
from .adapters.models.retrieval import RetrievalModels
from .adapters.tools.knowledge import KnowledgeSearch
from .adapters.tools.email import EmailTool, SmtpDelivery
from .adapters.telemetry import JsonLog, Telemetry
from .adapters.evaluation_cli import run as run_evaluations


@dataclass
class Runtime:
    service: AgentService
    resources: object
    model: object
    http: httpx.Client
    telemetry: Telemetry
    knowledge: KnowledgeBase | None


def build(config, stack):
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLog())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    telemetry = Telemetry(config.langfuse_url, config.langfuse_public, config.langfuse_secret)
    stack.callback(telemetry.close)
    pg = None
    if config.store == "postgres" or config.rag_url:
        pg = PostgresStore(config.database_url)
        stack.callback(pg.close)
    if config.store not in ("sqlite", "jsonl", "postgres"):
        raise ValueError("Unknown session store")
    resources = pg if config.store == "postgres" else SqliteStore(config.data)
    store = JsonlSessionStore(config.data) if config.store == "jsonl" else resources
    http = stack.enter_context(httpx.Client(timeout=httpx.Timeout(45.0, connect=5),follow_redirects=False))
    clients = {"openai": OpenAIClient, "anthropic": AnthropicClient, "google": GoogleClient}
    model = clients[config.provider](http, config.url, config.key, telemetry=telemetry)
    handlers = [CalculateTool(), RememberTool(resources), RecallTool(resources)]
    if config.bash_root:
        handlers.append(BashTool(config.bash_root))
    if config.smtp_host:
        delivery = SmtpDelivery(config.smtp_host,config.smtp_port,config.smtp_sender,config.smtp_user,config.smtp_password)
        handlers.append(EmailTool(resources,delivery))
    knowledge = None
    if config.rag_url:
        retrieval = RetrievalModels(http,config.rag_url,config.rag_key,config.embedding,config.reranker)
        knowledge = KnowledgeBase(PgKnowledge(pg),retrieval)
        handlers.append(KnowledgeSearch(knowledge))
    history = RollingHistory(SummaryCheckpoints(resources,config.store),model,config.reviewer,config.summary_threshold)
    service = AgentService(store,model,ToolRegistry(*handlers),config.assistant,config.reviewer,history=history)
    return Runtime(service,resources,model,http,telemetry,knowledge)


def create_app():
    config = Settings.load()
    with ExitStack() as setup:
        runtime = build(config,setup)
        @asynccontextmanager
        async def lifespan(app):
            try:
                yield
            finally:
                cleanup.close()
        app = web(runtime.service,config.tokens,runtime.resources.admit,lifespan,
                  knowledge=runtime.knowledge,telemetry=runtime.telemetry,metrics_token=config.metrics_token)
        cleanup = setup.pop_all()
        return app


if __name__ == "__main__":
    if sys.argv[1:2] == ["evaluate"]:
        source = argparse.ArgumentParser(add_help=False)
        source.add_argument("--model-env", type=Path)
        options, remaining = source.parse_known_args(sys.argv[2:])
        prepare_environment(options.model_env)
        config = Settings.load()
        with ExitStack() as stack:
            raise SystemExit(run_evaluations(build(config,stack),config,remaining))
    serve(create_app)
