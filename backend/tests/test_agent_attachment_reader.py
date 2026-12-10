"""An agent's own attachment reader is refused at publish, never at upload (#3986)."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.spec import AttachmentReaderSpec
from app.core.exceptions import BadRequestError
from app.services.agent_registry import AgentRegistryService
from tests.test_agent_registry import _ctx, _db, _spec

pytestmark = pytest.mark.anyio

OVER = "app.services.agent_registry"
_PARSER = f"{OVER}.IngestionConfigService.document_parser_service"


async def _problems(reader: AttachmentReaderSpec, parser: AsyncMock) -> list[str]:
    with (
        patch(f"{OVER}.credential_repo.get_profile", new=AsyncMock(return_value=MagicMock())),
        patch(f"{OVER}.credential_repo.get_profiles_by_ids", new=AsyncMock(return_value={})),
        patch(_PARSER, new=parser),
    ):
        try:
            await AgentRegistryService(_db()).validate_spec(
                _ctx(), _spec(attachment_reader=reader, model_profile_id=uuid.uuid4())
            )
        except BadRequestError as refused:
            assert refused.details is not None
            return list(refused.details["problems"])
    return []


async def test_a_usable_connection_publishes() -> None:
    connection = uuid.uuid4()
    parser = AsyncMock()

    problems = await _problems(
        AttachmentReaderSpec(kind="connection", connection_id=connection), parser
    )

    assert problems == []
    assert parser.await_args.args[1] == connection
    assert parser.await_args.kwargs == {"name_field": False}


async def test_a_connection_the_organization_cannot_use_is_refused_on_the_field() -> None:
    refused = AsyncMock(side_effect=BadRequestError(message="'Vision' is turned off."))

    problems = await _problems(
        AttachmentReaderSpec(kind="connection", connection_id=uuid.uuid4()), refused
    )

    assert any("'Vision' is turned off." in problem for problem in problems)


async def test_a_reader_without_a_connection_asks_for_none() -> None:
    parser = AsyncMock()

    assert await _problems(AttachmentReaderSpec(kind="none"), parser) == []
    parser.assert_not_awaited()
