"""Exercise a stopped worker followed by a fresh interpreter over the same JSONL journal."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agent.adapters.stores.jsonl import JsonlSessionStore
from agent.adapters.tools.bash import BashTool
from agent.adapters.tools.registry import ToolRegistry
from agent.app.ports import ModelSettings
from agent.app.service import AgentService
from agent.domain import AssistantMessage, ToolCall
from tests.support import DONE, YES, Script


def worker(root, sid=None):
    store = JsonlSessionStore(root)
    model = Script(DONE) if sid else Script(AssistantMessage("", (ToolCall("list", "bash", {"command": "ls"}),)), YES)
    tools = ToolRegistry(BashTool(Path(root, "shared")))
    service = AgentService(store, model, tools, ModelSettings("test"), ModelSettings("review"))
    if sid:
        assert service.decide("owner", sid, "one", "list", True)["status"] == "done"
    else:
        sid = store.create("owner")
        assert service.chat("owner", sid, "one", "list files", ["bash"])["status"] == "waiting"
        print(sid)


class ProcessRecovery(unittest.TestCase):
    def test_new_worker_resumes_and_executes_scoped_bash_once(self):
        with tempfile.TemporaryDirectory() as root:
            shared = Path(root, "shared")
            shared.mkdir()
            (shared / "file.txt").touch()
            cmd = [sys.executable, "-m", "tests.app.test_restart", root]
            sid = subprocess.check_output(cmd, text=True).strip()
            subprocess.run([*cmd, sid], check=True)
            steps = JsonlSessionStore(root).steps(sid, "one")
            self.assertEqual([k for k, _ in steps], ["user", "assistant", "review", "approval", "human", "tool", "assistant"])
            self.assertEqual(steps[-2][1]["text"].strip(), "file.txt")

    def test_removed_tool_during_pending_approval(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "shared").mkdir()
            store = JsonlSessionStore(root)
            sid = store.create("owner")
            call = ToolCall("list", "bash", {"command": "ls"})
            model = Script(AssistantMessage("", (call,)), YES, DONE)
            service = AgentService(store, model, ToolRegistry(BashTool(Path(root, "shared"))),
                                   ModelSettings("test"), ModelSettings("review"))
            service.chat("owner", sid, "one", "list files", ["bash"])
            service.tools = ToolRegistry()
            self.assertEqual(service.decide("owner", sid, "one", "list", True)["status"], "done")
            self.assertIn("Denied", store.steps(sid, "one")[-2][1]["text"])
            self.assertEqual(service.chat("owner", sid, "one", "list files", ["bash"])["status"], "done")


if __name__ == "__main__":
    worker(*sys.argv[1:])
