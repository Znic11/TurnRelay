"""Deployment configuration. Process environment always wins over dotenv defaults."""
from dataclasses import dataclass
import json
import os
from urllib.parse import urlsplit

from ..app.ports import ModelSettings


@dataclass(frozen=True)
class Settings:
    tokens: dict
    data: str
    store: str
    provider: str
    url: str
    key: str
    assistant: ModelSettings
    reviewer: ModelSettings
    bash_root: str

    database_url: str
    summary_threshold: int
    smtp_host: str
    smtp_port: int
    smtp_sender: str
    smtp_user: str
    smtp_password: str
    rag_url: str
    rag_key: str
    embedding: str
    reranker: str
    langfuse_url: str
    langfuse_public: str
    langfuse_secret: str
    metrics_token: str

    @classmethod
    def load(cls):
        tokens = json.loads(os.environ["TURNRELAY_ACCESS_TOKENS"])
        if (not isinstance(tokens, dict) or not tokens or
                any(not owner or not isinstance(secret, str) or len(secret) < 32 for owner, secret in tokens.items()) or
                len(set(tokens.values())) != len(tokens)):
            raise ValueError("TURNRELAY_ACCESS_TOKENS requires distinct bearer tokens of at least 32 characters")
        provider = os.getenv("TURNRELAY_MODEL_PROVIDER", "openai").lower()
        providers = {
            "openai": ("OPENAI_BASE_URL", "OPENAI_API_KEY", ""),
            "anthropic": ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "https://api.anthropic.com/v1"),
            "google": ("GOOGLE_BASE_URL", "GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta"),
        }
        if provider not in providers:
            raise ValueError("Unknown TURNRELAY_MODEL_PROVIDER")
        url_var, key_var, default = providers[provider]
        url = os.getenv(url_var) or default
        target = urlsplit(url)
        if not target.hostname or (target.scheme != "https" and not
                (target.scheme == "http" and target.hostname in ("localhost", "127.0.0.1", "::1"))):
            raise ValueError("Model endpoint requires HTTPS or loopback HTTP")
        model = os.environ["DEFAULT_LLM_MODEL"].strip()
        key = os.environ[key_var].strip()
        if not model or not key:
            raise ValueError("Model name and provider key are required")
        smtp_host, sender = os.getenv("SMTP_HOST",""), os.getenv("SMTP_FROM","")
        if bool(smtp_host) != bool(sender) or bool(os.getenv("SMTP_USER")) != bool(os.getenv("SMTP_PASSWORD")):
            raise ValueError("Configure SMTP_HOST and SMTP_FROM together; login needs both user and password")
        dsn = os.getenv("TURNRELAY_DATABASE_URL","")
        rag = [os.getenv(k,"") for k in ("RAG_BASE_URL","RAG_API_KEY","RAG_EMBEDDING_MODEL","RAG_RERANK_MODEL")]
        traces = [os.getenv(k,"") for k in ("LANGFUSE_BASE_URL","LANGFUSE_PUBLIC_KEY","LANGFUSE_SECRET_KEY")]
        for group in (rag,traces):
            if any(group) and not all(group):
                raise ValueError("Incomplete retrieval or tracing configuration")
            if group[0]:
                dest = urlsplit(group[0])
                if not dest.hostname or not (dest.scheme == "https" or
                        dest.scheme == "http" and dest.hostname in ("localhost","127.0.0.1","::1")):
                    raise ValueError("Retrieval and tracing endpoints require HTTPS or loopback HTTP")
        if (any(rag) or os.getenv("TURNRELAY_SESSION_STORE") == "postgres") and not dsn:
            raise ValueError("PostgreSQL DSN is required for postgres sessions or knowledge retrieval")
        return cls(tokens, os.getenv("TURNRELAY_DATA_DIR", "./data"), os.getenv("TURNRELAY_SESSION_STORE", "sqlite"), provider, url, key,
                   ModelSettings(model, os.getenv("TURNRELAY_ASSISTANT_FALLBACK_MODEL", ""), os.getenv("TURNRELAY_ASSISTANT_EFFORT", "")),
                   ModelSettings(os.getenv("TURNRELAY_REVIEW_MODEL") or model, os.getenv("TURNRELAY_REVIEW_FALLBACK_MODEL", ""),
                                 os.getenv("TURNRELAY_REVIEW_EFFORT", "")), os.getenv("TURNRELAY_BASH_ROOT", ""),
                   dsn,int(os.getenv("TURNRELAY_SUMMARY_MESSAGES","10")),smtp_host,
                   int(os.getenv("SMTP_PORT","465")),sender,os.getenv("SMTP_USER",""),os.getenv("SMTP_PASSWORD",""),
                   *rag,*traces,os.getenv("TURNRELAY_METRICS_TOKEN",""))
