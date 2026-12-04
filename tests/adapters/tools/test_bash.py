from pathlib import Path
import tempfile
import unittest

from agent.adapters.tools.bash import BashTool
from agent.adapters.tools.registry import ToolRegistry
from agent.domain import ToolCall


class BashTests(unittest.TestCase):
    def test_scoped_list_and_strict_schema(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "README.md").touch()
            Path(root, ".env").touch()
            tools = ToolRegistry(BashTool(root))
            call = ToolCall("c", "bash", {"command": "ls"})
            self.assertTrue(tools.catalog["bash"].approval)
            self.assertTrue(tools.validate(call))
            self.assertEqual(tools.execute("me", call, ()).strip(), "README.md")
            self.assertFalse(tools.validate(ToolCall("c", "bash", {"command": "ls; pwd"})))
            self.assertFalse(tools.validate(ToolCall("c", "bash", {"command": "ls", "cwd": "/"})))
