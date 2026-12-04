"""Explicitly invoked one-turn smoke test through the HTTP and production model adapters."""
import argparse
import json
import os
import secrets
import tempfile
from unittest.mock import patch

from dotenv import dotenv_values
from fastapi.testclient import TestClient

from agent.main import create_app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-env", required=True)
    args = parser.parse_args()
    config = dotenv_values(args.model_env, interpolate=False)
    allowed = ("TURNRELAY_MODEL_PROVIDER", "TURNRELAY_SESSION_STORE", "DEFAULT_LLM_MODEL", "TURNRELAY_REVIEW_MODEL",
               "OPENAI_BASE_URL", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY",
               "GOOGLE_BASE_URL", "GEMINI_API_KEY")
    env = {k: config[k] for k in allowed if config.get(k)}
    token = secrets.token_urlsafe(36)
    with tempfile.TemporaryDirectory() as data, patch.dict(os.environ, {
        **env, "TURNRELAY_DATA_DIR": data, "TURNRELAY_ACCESS_TOKENS": json.dumps({"smoke": token})
    }), TestClient(create_app()) as client:
        headers = {"Authorization": "Bearer " + token}
        sid = client.post("/sessions", headers=headers).json()["session_id"]
        base = "/sessions/" + sid
        response = client.post(base + "/messages", headers=headers, json={
            "request_id": "live-arithmetic", "tools": ["calculate"],
            "text": "Use the calculate tool exactly once to multiply 17 by 23. Then reply with the number."})
        events = client.get(base + "/events", headers=headers).json()
        kinds = [e["kind"] for e in events]
        print("HTTP", response.status_code, "events", kinds)
        if response.status_code != 200:
            raise SystemExit("Provider run failed: " + str(response.json().get("detail")))
        assert kinds == ["user", "assistant", "review", "tool", "assistant"], kinds
        assert events[2]["data"]["allow"] and float(events[3]["data"]["text"]) == 391
        assert response.json()["status"] == "done" and "391" in response.json()["text"]
        print("Real model, independent review, execution, final answer: 391")


if __name__ == "__main__":
    main()
