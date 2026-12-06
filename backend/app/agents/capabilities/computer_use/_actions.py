"""Desktop action contracts shared with sandboxd and external clients."""

from pydantic_ai_backends.desktop import (
    Action,
    Click,
    Drag,
    Key,
    Launch,
    Move,
    Screen,
    Scroll,
    TypeText,
    Wait,
    describe,
    points_of,
    to_native,
)
from pydantic_ai_backends.desktop import (
    NativeAction as AnyAction,
)

__all__ = [
    "Action",
    "AnyAction",
    "Click",
    "Drag",
    "Key",
    "Launch",
    "Move",
    "Screen",
    "Scroll",
    "TypeText",
    "Wait",
    "describe",
    "points_of",
    "to_native",
]
