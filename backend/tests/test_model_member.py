"""Whom a run's model requests are signed for: its person, its agent's owner, or nobody."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx2
import pytest
from pydantic_ai import Agent

from app.agents.member_assertion import MEMBER_ASSERTION_HEADER, AssertedMember
from app.agents.model_resolver import build_model
from app.core import audit
from app.core.config import settings
from app.services import model_member
from app.services.model_member import RunModelMember
from tests.test_member_assertion import MODEL, _credential, _signer, _verified
from tests.test_member_assertion import gateway as gateway
from tests.test_member_assertion import received as received

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ISSUER = "https://id.example.com"


def _user(user_id: UUID, **overrides: Any) -> SimpleNamespace:
    return SimpleNamespace(
        **{
            "id": user_id,
            "is_active": True,
            "email": "ada@example.com",
            "email_verified_at": datetime(2026, 1, 1, tzinfo=UTC),
            "oauth_provider": "oidc",
            "oauth_id": f"{ISSUER}#oidc-sub-1",
            **overrides,
        }
    )


class _Directory:
    """The rows `RunModelMember` reads, and how many connections it opened to read them."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.users: dict[UUID, SimpleNamespace] = {}
        self.members: set[UUID] = set()
        self.owner: UUID | None = None
        self.agent_exists = True
        self.connections = 0

        @asynccontextmanager
        async def session():
            self.connections += 1
            yield object()

        async def get_member(_db, *, organization_id: UUID, user_id: UUID) -> object | None:
            return object() if user_id in self.members else None

        async def get_user(_db, user_id: UUID) -> SimpleNamespace | None:
            return self.users.get(user_id)

        async def get_agent(_db, _agent_id: UUID, *, organization_id: UUID) -> object | None:
            return SimpleNamespace(owner_user_id=self.owner) if self.agent_exists else None

        monkeypatch.setattr(model_member, "get_independent_db_context", session)
        monkeypatch.setattr(model_member.member_repo, "get", get_member)
        monkeypatch.setattr(model_member.user_repo, "get_by_id", get_user)
        monkeypatch.setattr(model_member.agent_repo, "get", get_agent)
        monkeypatch.setattr(settings, "OIDC_ISSUER", ISSUER)

    def add(self, **overrides: Any) -> UUID:
        user_id = uuid4()
        self.users[user_id] = _user(user_id, **overrides)
        self.members.add(user_id)
        return user_id


@pytest.fixture
def directory(monkeypatch: pytest.MonkeyPatch) -> _Directory:
    return _Directory(monkeypatch)


def _run(person: UUID | None, **overrides: Any) -> RunModelMember:
    return RunModelMember(
        **{
            "organization_id": uuid4(),
            "run_id": uuid4(),
            "agent_id": uuid4(),
            "person_id": person,
            **overrides,
        }
    )


@pytest.mark.parametrize("when_no_member", ["omit", "agent_owner"])
async def test_a_run_for_a_person_asserts_that_person_whatever_the_profile_says_for_nobody(
    directory: _Directory, when_no_member
) -> None:
    person = directory.add()
    directory.owner = directory.add(email="owner@example.com")
    run = _run(person)

    assert await run.member(when_no_member) == AssertedMember(
        user_id=person,
        organization_id=run.organization_id,
        run_id=run.run_id,
        email="ada@example.com",
        oidc_issuer=ISSUER,
        oidc_subject="oidc-sub-1",
    )


async def test_the_member_is_read_once_per_run(directory: _Directory) -> None:
    run = _run(directory.add())
    first = await run.member("omit")
    assert await run.member("omit") == first
    assert directory.connections == 1


async def test_an_unverified_address_and_another_sign_in_are_not_asserted(
    directory: _Directory,
) -> None:
    person = directory.add(email_verified_at=None, oauth_provider=None, oauth_id=None)
    member = await _run(person).member("omit")
    assert member is not None
    assert (member.email, member.oidc_subject) == (None, None)


@pytest.mark.parametrize(
    ("provider", "oauth_id"),
    [
        ("google", "1234567890"),
        ("google", f"{ISSUER}#oidc-sub-1"),
        ("oidc", "https://id.other.example#oidc-sub-1"),
        ("oidc", f"{ISSUER}/#oidc-sub-1"),
        ("oidc", "oidc-sub-1"),
    ],
)
async def test_only_an_identity_of_the_configured_issuer_has_an_oidc_subject(
    directory: _Directory, provider: str, oauth_id: str
) -> None:
    member = await _run(directory.add(oauth_provider=provider, oauth_id=oauth_id)).member("omit")
    assert member is not None
    assert (member.oidc_issuer, member.oidc_subject) == (None, None)


async def test_an_issuer_configured_with_a_trailing_slash_is_named_without_it(
    directory: _Directory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "OIDC_ISSUER", f"{ISSUER}/")
    member = await _run(directory.add()).member("omit")
    assert member is not None
    assert (member.oidc_issuer, member.oidc_subject) == (ISSUER, "oidc-sub-1")


@pytest.mark.parametrize("change", ["not a member", "deactivated", "deleted"])
async def test_nobody_is_asserted_who_is_no_longer_an_active_member(
    directory: _Directory, change: str
) -> None:
    person = directory.add()
    if change == "not a member":
        directory.members.discard(person)
    elif change == "deactivated":
        directory.users[person].is_active = False
    else:
        del directory.users[person]
    directory.owner = directory.add()

    assert await _run(person).member("agent_owner") is None


async def test_a_run_for_nobody_asserts_nobody_unless_the_profile_names_the_owner(
    directory: _Directory,
) -> None:
    owner = directory.add(email="owner@example.com")
    directory.owner = owner
    run = _run(None)

    assert await run.member("omit") is None
    assert directory.connections == 0
    member = await run.member("agent_owner")
    assert member is not None
    assert (member.user_id, member.email) == (owner, "owner@example.com")


@pytest.mark.parametrize("missing", ["owner", "agent"])
async def test_an_agent_with_no_owner_asserts_nobody(directory: _Directory, missing: str) -> None:
    directory.owner = None
    directory.agent_exists = missing != "agent"
    assert await _run(None).member("agent_owner") is None


async def test_an_impersonated_run_asserts_nobody_not_even_the_owner(
    directory: _Directory,
) -> None:
    """The person did not ask, and neither did the owner: the administrator did."""
    directory.owner = directory.add()
    person = directory.add()

    assert await _run(person, impersonated=True).member("omit") is None
    assert await _run(None, impersonated=True).member("agent_owner") is None
    assert directory.connections == 0


async def test_a_request_made_while_impersonating_asserts_nobody(directory: _Directory) -> None:
    run = _run(directory.add())
    audit.set_impersonator(uuid4())
    try:
        assert await run.member("omit") is None
    finally:
        audit.set_impersonator(None)
    assert await run.member("omit") is not None


async def test_the_repr_carries_no_member(directory: _Directory) -> None:
    run = _run(directory.add())
    await run.member("omit")
    assert "ada@example.com" not in repr(run)


async def test_a_lookup_that_fails_fails_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never sent unsigned in silence: the error reaches the run."""

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr(model_member, "get_independent_db_context", session)
    monkeypatch.setattr(
        model_member.member_repo, "get", AsyncMock(side_effect=RuntimeError("database gone"))
    )
    with pytest.raises(RuntimeError, match="database gone"):
        await _run(uuid4()).member("omit")


def test_a_delegate_is_built_for_the_runs_own_member() -> None:
    """One member for the whole tree: a delegate's gateway hears the caller's person."""
    from app.agents.spec import AgentSpec
    from app.db.models.agent_run import AgentRun
    from app.services import agent_runner as runners
    from tests.test_agent_runner import _ctx, _resolved_model

    ctx = _ctx()
    member = _run(ctx.user_id, organization_id=ctx.organization_id)
    delegation = MagicMock(spec=runners._Delegation)
    delegation.ctx = ctx
    delegation.run = AgentRun(
        id=member.run_id,
        agent_id=uuid4(),
        organization_id=ctx.organization_id,
        status="running",
        surface="web",
    )
    delegation.render_variables = MagicMock(side_effect=lambda spec: spec)
    delegation.computer_resources = {}
    delegation.request_computer_access = None
    delegation.routine_check = None
    delegation.routine_action_check = None
    delegation.isolation = None
    delegation.answering_call = None
    delegation.recorders = []
    delegation.user_id = str(ctx.user_id)
    delegation.user_name = None
    delegation.runs_as_agent = False
    delegation.budget = MagicMock()
    delegation.approvals = MagicMock()
    delegation.stash = MagicMock()
    delegation.model_member = member
    with patch.object(runners, "build_agent") as build:
        runners._delegate_builder(
            delegation,
            spec=AgentSpec(name="Researcher"),
            model=_resolved_model(),
            agent_id=uuid4(),
            resources={},
            secrets={},
            extra_toolsets=[],
        )()

    assert build.call_args.kwargs["model_member"] is member


@pytest.mark.parametrize(
    ("provider", "oauth_id", "asserted"),
    [
        ("oidc", f"{ISSUER}#oidc-sub-1", True),
        ("google", "1234567890", False),
        ("google", f"{ISSUER}#oidc-sub-1", False),
        ("oidc", "https://id.other.example#oidc-sub-1", False),
    ],
)
async def test_a_gateway_that_knows_people_by_their_oidc_subject_hears_only_its_issuers(
    directory: _Directory,
    gateway,
    received: list[httpx2.Request],
    provider: str,
    oauth_id: str,
    asserted: bool,
) -> None:
    run = _run(directory.add(oauth_provider=provider, oauth_id=oauth_id))
    client, transport = gateway(False)
    with transport:
        model = build_model(_credential(_signer(subject="oidc_subject")), MODEL, member=run)
    async with client:
        await Agent(model).run("hello")

    [request] = received
    if not asserted:
        assert MEMBER_ASSERTION_HEADER not in request.headers
        return
    claims = _verified(request.headers[MEMBER_ASSERTION_HEADER])
    assert (claims["sub"], claims["idp"]) == ("oidc-sub-1", ISSUER)
