from dataclasses import dataclass, field


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    text: str
    calls: tuple[ToolCall, ...] = ()
    continuation: dict = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    text: str


Message = UserMessage | AssistantMessage | ToolResult


@dataclass
class Session:
    id: str
    history: list[Message]
    turn: list[Message]


def decode(kind, body):
    if kind == "user":
        return UserMessage(body["text"])
    if kind == "assistant":
        return AssistantMessage(body["text"], tuple(ToolCall(**c) for c in body["calls"]), body.get("continuation", {}))
    if kind == "tool":
        return ToolResult(**body)
    raise ValueError(kind)
