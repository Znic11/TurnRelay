
import tempfile
import unittest


from agent.adapters.stores.sqlite import SqliteStore
from agent.adapters.tools import LocalTools
from agent.app.service import AgentService
from agent.app.ports import ModelSettings
from agent.domain import AssistantMessage, Decision, ToolCall


SAVE = ToolCall("s1", "remember", {"text": "green tea"})
CALC = ToolCall("c1", "calculate", {"operation": "multiply", "a": 7, "b": 6})
YES = Decision(True, "requested")
DONE = AssistantMessage("done")


class Script:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def generate(self, context, settings):
        self.calls.append((context, settings))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class AgentFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = directory.name
        self.store = SqliteStore(self.root)
        self.tools = LocalTools(self.store)
        self.sid = self.store.create("a")
        self.script = Script()
        self.app = AgentService(self.store, self.script, self.tools, ModelSettings("main"), ModelSettings("review"))

    def chat(self, *answers, text="test", names=("calculate",), key="one"):
        self.script.answers.extend(answers)
        return self.app.chat("a", self.sid, key, text, names)

