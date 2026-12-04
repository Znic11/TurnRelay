import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from agent.main import create_app


class WiringTests(unittest.TestCase):
    def test_all_provider_and_store_selections_boot(self):
        for store in ("sqlite", "jsonl"):
            for provider, key in (("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY"), ("google", "GEMINI_API_KEY")):
                with self.subTest(store=store, provider=provider), tempfile.TemporaryDirectory() as root:
                    token = "T" * 32
                    env = {"TURNRELAY_ACCESS_TOKENS": '{"owner":"' + token + '"}', "TURNRELAY_DATA_DIR": root, "DEFAULT_LLM_MODEL": "offline",
                           "TURNRELAY_MODEL_PROVIDER": provider, key: "fake", "OPENAI_BASE_URL": "http://localhost/v1",
                           "TURNRELAY_BASH_ROOT": root, "TURNRELAY_SESSION_STORE": store}
                    with patch.dict(os.environ, env, clear=True), TestClient(create_app()) as client:
                        client.headers["Authorization"] = "Bearer " + token
                        sid = client.post("/sessions").json()["session_id"]
                        self.assertIn(sid, client.get("/sessions").json())
                        self.assertEqual({t["name"] for t in client.get("/tools").json()},
                                         {"calculate", "remember", "recall", "bash"})
                        self.assertEqual((Path(root) / "sessions-jsonl" / (sid + ".jsonl")).exists(), store == "jsonl")
