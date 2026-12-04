"""Single-host launcher with optional reuse of an existing compatible model configuration."""
import argparse
import json
import os
from pathlib import Path
import secrets

from dotenv import dotenv_values, load_dotenv
import uvicorn


def serve(app_factory):
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-env", type=Path, help="Read only the three provider settings from this dotenv file")
    parser.add_argument("--port", default=8110, type=int)
    args = parser.parse_args()
    prepare_environment(args.model_env)
    uvicorn.run(app_factory, factory=True, host=os.getenv("TURNRELAY_BIND_HOST","127.0.0.1"), port=args.port, limit_concurrency=48)


def prepare_environment(model_env=None):
    os.umask(0o077)
    load_dotenv(".env", override=False)
    load_dotenv(".env.langfuse", override=False)
    if model_env:
        values = dotenv_values(model_env, interpolate=False)
        keys = ("OPENAI_BASE_URL", "OPENAI_API_KEY", "DEFAULT_LLM_MODEL")
        if not all(values.get(k) for k in keys):
            raise ValueError("Explicit model file must provide a complete endpoint, key and model")
        if os.getenv("TURNRELAY_MODEL_PROVIDER","openai") != "openai":
            raise ValueError("--model-env selects an OpenAI-compatible configuration")
        os.environ.update({k: values[k] for k in keys})
    if not os.environ.get("TURNRELAY_ACCESS_TOKENS"):
        root = Path(os.getenv("TURNRELAY_DATA_DIR", "data"))
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        token = root / "local.token"
        # Publish a complete secret atomically even if two startup commands overlap.
        tmp = root / (".token-" + secrets.token_hex(12))
        try:
            tmp.write_text(secrets.token_urlsafe(36), encoding="ascii")
            try:
                os.link(tmp, token)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
        os.environ["TURNRELAY_ACCESS_TOKENS"] = json.dumps({"local": token.read_text(encoding="ascii").strip()})
