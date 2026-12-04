import unittest

from agent.adapters.tools.calculate import CalculateTool
from agent.adapters.tools.registry import ToolRegistry
from agent.domain import ToolCall


class CalculateTests(unittest.TestCase):
    def test_schema_matches_execution(self):
        tools = ToolRegistry(CalculateTool())
        for args in ({"operation": "add", "a": True, "b": 2},
                     {"operation": "add", "a": float("nan"), "b": 2},
                     {"operation": "bad", "a": 1, "b": 2}):
            self.assertFalse(tools.validate(ToolCall("c", "calculate", args)))
        call = ToolCall("c", "calculate", {"operation": "divide", "a": 2, "b": 0})
        self.assertTrue(tools.validate(call))
        self.assertIn("undefined", tools.execute("a", call, ()))
