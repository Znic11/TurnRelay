from dataclasses import dataclass
from typing import Literal

from .session import Message
from .tool import Tool


@dataclass(frozen=True)
class Context:
    instruction: str
    messages: list[Message]
    output: Literal["assistant", "decision"]
    tools: tuple[Tool, ...] = ()
    streamable: bool = False
    json_schema: dict | None = None
