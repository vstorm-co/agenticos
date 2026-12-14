"""Switching on an Architect that cannot be installed says so instead of a missing row."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import ConflictError
from app.core.permissions import AuthContext
from app.schemas.assistant import AssistantUpdate
from app.services import assistant
from app.services.assistant import AssistantService

pytestmark = pytest.mark.anyio


async def test_switching_on_an_architect_that_cannot_install_is_a_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(assistant.organization_assistant_repo, "get", AsyncMock(return_value=None))
    service = AssistantService(MagicMock())
    monkeypatch.setattr(
        service, "install", AsyncMock(return_value=SimpleNamespace(status="unavailable"))
    )
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="owner")

    with pytest.raises(ConflictError, match="could not be installed"):
        await service.update(ctx, AssistantUpdate(enabled=True))
