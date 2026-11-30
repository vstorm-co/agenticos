"""Compatibility imports for the shared native desktop application menu."""

from pydantic_ai_backends.desktop.apps import (
    App,
    AppError,
    find,
    installed,
    launch,
    main,
)

__all__ = ["App", "AppError", "find", "installed", "launch", "main"]
