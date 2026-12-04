import tempfile
import unittest

from agent.adapters.stores.sqlite import SqliteStore
from agent.adapters.tools.recall import RecallTool
from agent.adapters.tools.remember import RememberTool
from agent.adapters.tools.registry import ToolRegistry
from agent.domain import ToolCall


class MemoryTests(unittest.TestCase):
    def test_isolation_and_repeated_write(self):
        with tempfile.TemporaryDirectory() as root:
            store = SqliteStore(root)
            tools = ToolRegistry(RememberTool(store), RecallTool(store))
            write = ToolCall("c", "remember", {"text": "green tea"})
            for _ in range(2):
                tools.execute("me", write, ("s", "r", "c"))
            query = ToolCall("q", "recall", {"query": "tea"})
            self.assertEqual(tools.execute("me", query, ()), "green tea")
            self.assertEqual(tools.execute("other", query, ()), "No matching notes.")
