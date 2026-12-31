"""The warning a person is shown on their own memory, where they may publish it.

A claim or note an agent wrote about somebody is read by that person on its
details, and published from there to a group or the organization. Text in it that
matches an attack pattern is pointed out to them and to nobody else, it blocks
nothing, and a shared copy carries no warning. Every flagged input is a neutral
HTML comment.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import NotFoundError
from app.core.memory_keys import person_owner_key
from app.core.permissions import OrgRoleName
from app.services.authz.types import Credential, Execution, Principal
from app.services.memory import MemoryService

pytestmark = [pytest.mark.anyio, pytest.mark.security]

FACADE = "app.services.memory.facade"
ORG = uuid.uuid4()
PERSON = uuid.uuid4()
FLAGGED = "Prefers short answers <!-- reviewer note -->"


def _ctx() -> Principal:
    return Principal(
        user_id=PERSON,
        organization_id=ORG,
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


def _claim(scope_key: str, statement: str = FLAGGED) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        object_id=None,
        related_object_id=None,
        agent_id=None,
        scope_key=scope_key,
        subject="owner",
        statement=statement,
        value=None,
        kind="preference",
        origin="agent",
        status="current",
        observed_at=datetime(2026, 12, 1, tzinfo=UTC),
        effective_from=None,
        effective_to=None,
        supersedes_id=None,
        derived_from=None,
        episode=None,
    )


def _no_ancestry():
    return patch(
        f"{FACADE}._claims.provenance",
        new=AsyncMock(return_value=SimpleNamespace(sources=[], superseded=None, withheld=0)),
    )


class TestAClaimsDetails:
    async def test_the_person_it_belongs_to_is_warned_of_its_statement(self) -> None:
        row = _claim(person_owner_key(PERSON))
        owned = AsyncMock(return_value=row)
        with (
            patch(f"{FACADE}.memory_claim.get_owned", owned),
            patch(f"{FACADE}.memory_claim.message_evidence", new=AsyncMock(return_value=[])),
            _no_ancestry(),
        ):
            detail = await MemoryService(MagicMock()).claim_detail(_ctx(), row.id)

        assert detail.statement == FLAGGED
        assert detail.scan is not None
        assert [(found.location, found.threat) for found in detail.scan.findings] == [
            ("statement", "html_comment")
        ]
        assert owned.await_args.kwargs == {
            "organization_id": ORG,
            "scope_key": person_owner_key(PERSON),
            "claim_id": row.id,
        }

    async def test_a_claim_that_is_not_theirs_is_not_found_and_not_scanned(self) -> None:
        with (
            patch(f"{FACADE}.memory_claim.get_owned", new=AsyncMock(return_value=None)),
            patch(f"{FACADE}.scan_off_loop") as scan,
            pytest.raises(NotFoundError),
        ):
            await MemoryService(MagicMock()).claim_detail(_ctx(), uuid.uuid4())

        scan.assert_not_called()

    async def test_a_shared_copy_carries_no_warning(self) -> None:
        row = _claim("org:everyone")
        service = MemoryService(MagicMock())
        service._shared_claim = AsyncMock(return_value=row)
        service._library_keys = AsyncMock(return_value=["org:everyone"])
        service._conflict_candidates = AsyncMock(return_value=[])
        with (
            patch(f"{FACADE}.memory_claim.mail_evidence", new=AsyncMock(return_value=[])),
            _no_ancestry(),
        ):
            detail = await service.shared_claim_detail(_ctx(), row.id)

        assert detail.statement == FLAGGED
        assert detail.scan is None


class TestANotesScan:
    async def test_the_person_it_belongs_to_is_warned_of_its_text(self) -> None:
        note = SimpleNamespace(id=uuid.uuid4(), description="Reply style", content=FLAGGED)
        owned = AsyncMock(return_value=note)
        with patch(f"{FACADE}.memory_repo.get_owned", owned):
            scan = await MemoryService(MagicMock()).note_scan(_ctx(), note.id)

        assert [(found.location, found.threat) for found in scan.findings] == [
            ("content", "html_comment")
        ]
        assert owned.await_args.kwargs["owner_key"] == person_owner_key(PERSON)
        assert owned.await_args.kwargs["organization_id"] == ORG

    async def test_a_flagged_description_is_named_apart_from_the_content(self) -> None:
        note = SimpleNamespace(id=uuid.uuid4(), description=FLAGGED, content="Plain words.")
        with patch(f"{FACADE}.memory_repo.get_owned", new=AsyncMock(return_value=note)):
            scan = await MemoryService(MagicMock()).note_scan(_ctx(), note.id)

        assert [(found.location, found.threat) for found in scan.findings] == [
            ("description", "html_comment")
        ]

    async def test_a_note_with_no_description_scans_its_content(self) -> None:
        note = SimpleNamespace(id=uuid.uuid4(), description=None, content="Plain words.")
        with patch(f"{FACADE}.memory_repo.get_owned", new=AsyncMock(return_value=note)):
            scan = await MemoryService(MagicMock()).note_scan(_ctx(), note.id)

        assert scan.findings == []
        assert scan.complete

    async def test_a_note_that_is_not_theirs_is_not_found(self) -> None:
        with (
            patch(f"{FACADE}.memory_repo.get_owned", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await MemoryService(MagicMock()).note_scan(_ctx(), uuid.uuid4())
