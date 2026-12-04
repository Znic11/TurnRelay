from typing import Annotated
from pydantic import StringConstraints
from .registry import Arguments, ToolHandler


class RecallArgs(Arguments):
    query: Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"\S")]


class RecallTool(ToolHandler[RecallArgs]):
    name = "recall"
    description = "Find up to five of this user's notes containing the requested text."
    arguments = RecallArgs

    def __init__(self, store):
        self.store = store

    def run(self, owner, args, operation):
        return "\n".join(self.store.find_notes(owner, args.query)) or "No matching notes."
