from typing import Annotated
from pydantic import StringConstraints
from .registry import Arguments, ToolHandler


class RememberArgs(Arguments):
    text: Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=r"\S")]


class RememberTool(ToolHandler[RememberArgs]):
    name = "remember"
    description = "Save a short note for this user after explicit human approval."
    arguments = RememberArgs
    approval = True

    def __init__(self, store):
        self.store = store

    def run(self, owner, args, operation):
        with self.store.connection() as db:
            db.execute("INSERT INTO notes(owner,sid,key,call_id,text) VALUES (?,?,?,?,?) ON CONFLICT(sid,key,call_id) DO NOTHING",
                       (owner, *operation, args.text))
        return "Note saved."
