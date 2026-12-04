import unittest

from agent.domain import Assistant, AssistantMessage, Context, Session, Tool, ToolCall, ToolCallReviewer, UserMessage


class RoleTests(unittest.TestCase):
    def test_role_contexts_and_private_provider_metadata(self):
        call = ToolCall("call", "echo", {})
        tool = Tool("echo", "echo", {"type": "object"})
        session = Session("s", [UserMessage("hello")], [AssistantMessage("", (call,), {"opaque": "provider-only"})])
        assistant = Assistant().context(session, [tool])
        review = ToolCallReviewer().context(session, call, tool)
        self.assertEqual(assistant.tools, (tool,))
        self.assertEqual(review.output, "decision")
        self.assertEqual(review.tools, ())
        self.assertNotIn("provider-only", review.messages[0].text)
