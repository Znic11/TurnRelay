from typing import Generic, TypeVar
import re

from pydantic import BaseModel, ConfigDict, ValidationError

from ...domain import Tool


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Args = TypeVar("Args", bound=Arguments)
Operation = tuple[str, str, str]


class ToolHandler(Generic[Args]):
    name: str
    description: str
    arguments: type[Args]
    approval: bool = False

    def run(self, owner: str, args: Args, operation: Operation) -> str:
        raise NotImplementedError


class ToolRegistry:
    def __init__(self, *handlers):
        self.handlers = {}
        self.catalog = {}
        for handler in handlers:
            name = handler.name
            if name in self.handlers or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
                raise ValueError(f"Invalid or duplicate tool name: {name}")
            self.handlers[name] = handler
            self.catalog[name] = Tool(name, handler.description, handler.arguments.model_json_schema(), handler.approval)

    def validate(self, call):
        handler = self.handlers.get(call.name)
        if handler is None:
            return False
        try:
            handler.arguments.model_validate(call.arguments)
        except ValidationError:
            return False
        return True

    def execute(self, owner, call, operation):
        handler = self.handlers[call.name]
        args = handler.arguments.model_validate(call.arguments)
        return handler.run(owner, args, operation)
