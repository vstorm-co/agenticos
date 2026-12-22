"""An agent's own attachment reader is refused at publish, never at upload (#3986)."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.spec import AttachmentReaderSpec
from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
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


def _keyed(secret: bool = True) -> MagicMock:
    return MagicMock(id=uuid.uuid4(), secret_id=uuid.uuid4() if secret else None)


async def _refusal(
    role: str, connection: MagicMock, *, published: uuid.UUID | None = None
) -> str | None:
    service = AgentRegistryService(_db())
    with patch.object(service, "_published_reader", new=AsyncMock(return_value=published)):
        return await service.keyed_reader_refusal(_ctx(role), uuid.uuid4(), connection)


async def test_a_keyed_connection_is_named_only_with_connections_view() -> None:
    """As a collection names one: the reads use its key (Codex on #3991)."""
    keyed = _keyed()

    assert "connections:view" in (await _refusal(OrgRoleName.MEMBER, keyed) or "")
    assert await _refusal(OrgRoleName.OWNER, keyed) is None
    assert await _refusal(OrgRoleName.MEMBER, _keyed(secret=False)) is None


async def test_the_reader_the_published_version_has_stays_usable() -> None:
    keyed = _keyed()

    assert await _refusal(OrgRoleName.MEMBER, keyed, published=keyed.id) is None


async def test_a_refused_naming_is_a_problem_on_the_field() -> None:
    parser = AsyncMock(return_value=_keyed())
    with patch.object(AgentRegistryService, "_published_reader", new=AsyncMock(return_value=None)):
        problems = await _members_problems(
            AttachmentReaderSpec(kind="connection", connection_id=uuid.uuid4()), parser
        )

    assert any("connections:view" in problem for problem in problems)


async def _members_problems(reader: AttachmentReaderSpec, parser: AsyncMock) -> list[str]:
    with (
        patch(f"{OVER}.credential_repo.get_profile", new=AsyncMock(return_value=MagicMock())),
        patch(f"{OVER}.credential_repo.get_profiles_by_ids", new=AsyncMock(return_value={})),
        patch(_PARSER, new=parser),
    ):
        try:
            await AgentRegistryService(_db()).validate_spec(
                _ctx(OrgRoleName.MEMBER),
                _spec(attachment_reader=reader, model_profile_id=uuid.uuid4()),
            )
        except BadRequestError as refused:
            assert refused.details is not None
            return list(refused.details["problems"])
    return []


async def test_the_published_reader_is_read_from_the_current_version() -> None:
    connection = uuid.uuid4()
    version = SimpleNamespace(
        spec=_spec(
            attachment_reader=AttachmentReaderSpec(kind="connection", connection_id=connection)
        ).model_dump(mode="json")
    )
    plain = SimpleNamespace(spec=_spec().model_dump(mode="json"))
    published = MagicMock(current_version_id=uuid.uuid4())
    service, ctx = AgentRegistryService(_db()), _ctx()

    async def read(agent: object, found: object) -> uuid.UUID | None:
        with (
            patch(f"{OVER}.agent_repo.get", new=AsyncMock(return_value=agent)),
            patch(f"{OVER}.agent_repo.get_version", new=AsyncMock(return_value=found)),
        ):
            return await service._published_reader(ctx, uuid.uuid4())

    assert await service._published_reader(ctx, None) is None
    assert await read(None, version) is None
    assert await read(MagicMock(current_version_id=None), version) is None
    assert await read(published, None) is None
    assert await read(published, plain) is None
    assert await read(published, version) == connection
