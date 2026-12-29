"""Two organizations and the M0 principals, as real rows, for the authorization matrices.

The characterization matrices in `docs/plans/authz/m0/matrices/` pin what the code
does today for a principal, a resource and an action. A principal here is built
the way production builds it, never as a hand-built bag assembled to look right:

- a signed-in person's context comes from the request dependencies themselves,
  `get_active_organization` and then `get_auth_context`, over their real rows;
- an API key is issued through `ApiKeyService.create` with the console's own
  presets and presented to the HTTP app, which authenticates it;
- a principal whose gate lives in `app/api/deps.py` (a non-member, a deactivated
  account, an app admin who is no member, a key) is reached through `World.call`,
  the real app over HTTP, with a real access token.

`outcome` maps whatever an entry point did to the matrix's `expected` vocabulary,
so every area's test file asserts the same words its YAML uses. Each area adds the
resources it needs through the small builders below; principals are shared.
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from unittest.mock import MagicMock, patch

import httpx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api import deps
from app.core.audit import current_impersonator, set_impersonator
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AppException,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.permissions import OrgRoleName, Perm
from app.core.security import create_access_token, verify_token
from app.db.models.agent import Agent, AgentKind, AgentStatus, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus, RunSurface, ToolApproval
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation import Conversation
from app.db.models.credential import ModelProfile
from app.db.models.group import Group, GroupMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.main import app
from app.repositories import conversation_repo, organization_assistant_repo, resource_grant_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.user import UserUpdate
from app.services import web_chat_continuation
from app.services.agent_runner import AgentRunnerService
from app.services.api_key import ApiKeyService
from app.services.approvals import ApprovalService
from app.services.authz.types import Principal
from app.services.impersonation import ImpersonationService
from app.services.member import MemberService
from app.services.session import SessionService
from app.services.user import UserService
from app.worker.jobs import CONTINUE_WEB_CHAT
from tests.integration._keys import provider_key

Outcome = Literal[
    "allowed",
    "authorization_error",
    "not_found",
    "principal_revoked",
    "tool_error",
    "filtered_out",
    "invalid_input",
    "conflict",
]


class _FilteredOut:
    """A listing answered and left the row out."""


FILTERED_OUT = _FilteredOut()
"""Return this from a listing action when the target row is not in the answer."""


def _names(refusal: str, refused_by: str | None) -> bool:
    return refused_by is not None and refused_by in refusal


def _refusal_text(exc: AppException) -> str:
    return f"{exc.message} {exc.details}"


async def outcome(
    call: Callable[[], Awaitable[object]], *, refused_by: str | None = None
) -> Outcome:
    """What `call` did, in the matrices' words.

    Authorization answers are translated as they are. A validation refusal
    (`invalid_input`) or a conflict (`conflict`) is translated only when the case
    names the rule it expects to hit through `refused_by`, and that text appears in
    the error's message or details (or, over HTTP, in the response body). The guard
    exists because either answer can come from an unrelated cause - a malformed
    fixture, a name already taken by the setup - and a case ending there did not
    reach the decision it claims to pin; without a match the error propagates or
    the assertion fails. `refused_by` is ignored when the call refused nothing or
    refused with an authorization error. Any other error propagates.
    """
    try:
        result = await call()
    except NotFoundError:
        return "not_found"
    except AuthorizationError:
        return "authorization_error"
    except AuthenticationError:
        return "principal_revoked"
    except BadRequestError as exc:
        if not _names(_refusal_text(exc), refused_by):
            raise
        return "invalid_input"
    except AlreadyExistsError as exc:
        if not _names(_refusal_text(exc), refused_by):
            raise
        return "conflict"
    if result is FILTERED_OUT:
        return "filtered_out"
    if isinstance(result, httpx.Response):
        return _from_status(result, refused_by)
    return "allowed"


async def refused_with(call: Callable[[], Awaitable[object]], text: str) -> Outcome:
    """`outcome` of `call`, where an authorization refusal must carry `text` in its message.

    A case that pins one rule must not pass because an earlier gate refused first;
    a refusal naming something else fails the assertion instead of being translated.
    """

    async def named() -> object:
        try:
            return await call()
        except AuthorizationError as refusal:
            assert text in refusal.message, f"refused for another reason: {refusal.message}"
            raise

    return await outcome(named)


async def listed(
    fetch: Callable[[], Awaitable[tuple[object, Iterable[uuid.UUID]]]],
    target: uuid.UUID,
    control: uuid.UUID | None = None,
) -> Outcome:
    """`outcome` of a listing: the answer when it holds `target`, else `filtered_out`.

    `fetch` returns the listing's answer and the ids in it. With a `control`, the
    ids must hold it too, so a listing that answered with nothing at all cannot pass
    as having filtered `target` out; without one the listing is trusted as it is.
    """

    async def listing() -> object:
        answer, ids = await fetch()
        found = set(ids)
        if control is not None:
            assert control in found, "the listing left out its control row"
        return answer if target in found else FILTERED_OUT

    return await outcome(listing)


# Read from the error envelope's code rather than the status alone: a 404 from a
# route that does not exist carries no envelope, and a 403 for a missing second
# factor (MFA_REQUIRED) or an access request is not the refusal a case pins.
_ANSWERS: dict[tuple[int, str], Outcome] = {
    (401, "AUTHENTICATION_ERROR"): "principal_revoked",
    (403, "AUTHORIZATION_ERROR"): "authorization_error",
    (404, "NOT_FOUND"): "not_found",
}

# Answers that are an outcome only when the case names the rule behind them; see `outcome`.
_GUARDED_ANSWERS: dict[tuple[int, str], Outcome] = {
    (400, "BAD_REQUEST"): "invalid_input",
    (409, "ALREADY_EXISTS"): "conflict",
}


def _from_status(response: httpx.Response, refused_by: str | None = None) -> Outcome:
    if response.is_success:
        return "allowed"
    try:
        code = response.json()["error"]["code"]
    except ValueError, KeyError, TypeError:
        code = None
    key = (response.status_code, code) if isinstance(code, str) else None
    answer = _ANSWERS.get(key) if key else None
    if (
        answer is None
        and key is not None
        and key in _GUARDED_ANSWERS
        and _names(response.text, refused_by)
    ):
        answer = _GUARDED_ANSWERS[key]
    if answer is None:
        raise AssertionError(
            f"{response.request.method} {response.request.url.path} answered "
            f"{response.status_code}, which is no authorization outcome: {response.text}"
        )
    return answer


@dataclass(frozen=True)
class _Seat:
    """Where a principal sits: their organization, their role, and their account flags."""

    org: Literal["A", "B"] | None
    role: OrgRoleName | None
    is_app_admin: bool = False
    is_active: bool = True


# P-APP-ADMIN-MEMBER is a Viewer: the role with the least, so whatever the app
# admin flag adds is visible against it.
SEATS: dict[str, _Seat] = {
    "P-OWNER": _Seat("A", OrgRoleName.OWNER),
    "P-ADMIN": _Seat("A", OrgRoleName.ADMIN),
    "P-BUILDER": _Seat("A", OrgRoleName.BUILDER),
    "P-OPERATOR": _Seat("A", OrgRoleName.OPERATOR),
    "P-MEMBER": _Seat("A", OrgRoleName.MEMBER),
    "P-VIEWER": _Seat("A", OrgRoleName.VIEWER),
    "P-NON-MEMBER": _Seat(None, None),
    "P-OTHER-ORG-OWNER": _Seat("B", OrgRoleName.OWNER),
    "P-APP-ADMIN-MEMBER": _Seat("A", OrgRoleName.VIEWER, is_app_admin=True),
    "P-APP-ADMIN-NON-MEMBER": _Seat(None, None, is_app_admin=True),
    "P-DEACTIVATED": _Seat("A", OrgRoleName.MEMBER, is_active=False),
}

# Keys P-MEMBER issues, by the console preset they are issued with.
KEYS: dict[str, Literal["full_access", "read_only"]] = {
    "P-KEY-FULL": "full_access",
    "P-KEY-READONLY": "read_only",
}
KEY_ISSUER = "P-MEMBER"


def _request() -> Request:
    return Request(
        {"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""}
    )


async def session_context(db: AsyncSession, user: User, organization: Organization) -> Principal:
    """`user`'s context in `organization`, from the dependencies every console route runs.

    `get_active_organization` with the `X-Organization-Id` the console sends, then
    `get_auth_context`. Raises what they raise, so a principal those refuse cannot
    be handed a context here either.
    """
    request = _request()
    active = await deps.get_active_organization(
        request, user, db, x_organization_id=organization.id
    )
    return await deps.get_auth_context(request, user, active, db)


@dataclass
class World:
    """Org A with one member per role, org B with its owner, and the principals around them."""

    db: AsyncSession
    org_a: Organization
    org_b: Organization
    users: dict[str, User]
    keys: dict[str, str] = field(default_factory=dict)
    model_profile_a: ModelProfile | None = None
    # Every principal a case acted as, through `ctx`, `call`, `present` or `as_user`; the
    # matrix check compares it with the case's principal. Owners of rows and
    # grantees are not actors and are not recorded.
    acted_as: set[str] = field(default_factory=set)

    def org(self, name: Literal["A", "B"]) -> Organization:
        return self.org_a if name == "A" else self.org_b

    def user(self, principal: str) -> User:
        return self.users[KEY_ISSUER if principal in KEYS else principal]

    def as_user(self, principal: str) -> User:
        """`principal`'s bare account, for an entry point that takes a user rather than a context."""
        self.acted_as.add(principal)
        return self.users[principal]

    async def ctx(self, principal: str) -> Principal:
        """The principal's session context in their own organization.

        Refused for a principal no session reaches a context as: one with no
        organization, or a deactivated account, which `get_current_user` turns
        away before `get_auth_context` runs. Reach those through `call`.
        """
        seat = SEATS[principal]
        if seat.org is None or not seat.is_active:
            raise ValueError(f"{principal} has no session context; reach it through call()")
        self.acted_as.add(principal)
        return await session_context(self.db, self.users[principal], self.org(seat.org))

    async def setup_ctx(self, principal: str) -> Principal:
        """`principal`'s session context for building a case's rows; not recorded in `acted_as`.

        A person added to `users` by a case (a mid-run principal) sits in org A.
        """
        seat = SEATS.get(principal)
        organization = self.org(seat.org) if seat and seat.org else self.org_a
        return await session_context(self.db, self.user(principal), organization)

    async def call(
        self,
        principal: str,
        method: str,
        path: str,
        *,
        json: object | None = None,
        org: Literal["A", "B"] | None = "A",
    ) -> httpx.Response:
        """One request through the real app, as `principal`.

        A person presents an access token for their account and names `org` in
        `X-Organization-Id`; a key presents itself and names nothing, since it acts
        in its own organization. `path` is below the API prefix.
        """
        self.acted_as.add(principal)
        headers: dict[str, str] = {}
        if principal in KEYS:
            headers["Authorization"] = f"Bearer {self.keys[principal]}"
        else:
            # Bound to a session row, as a real sign-in's token is (its `sid`).
            user_id = self.users[principal].id
            session = await SessionService(self.db).create_session(
                user_id=user_id, refresh_token=f"rt-{uuid.uuid4().hex}", signed_in=True
            )
            token = create_access_token(str(user_id), sid=str(session.id))
            headers["Authorization"] = f"Bearer {token}"
            if org is not None:
                headers["X-Organization-Id"] = str(self.org(org).id)
        return await self._request(method, path, headers, json)

    async def present(
        self,
        principal: str,
        token: str,
        method: str,
        path: str,
        *,
        json: object | None = None,
        org: Literal["A", "B"] | None = "A",
    ) -> httpx.Response:
        """One request through the real app with a credential the world does not hold.

        An internal key, an impersonation token or a key minted for one case;
        `principal` is who the case says presents it. It runs in a task of its own,
        so the impersonation and key context the auth dependency sets stays with
        that request instead of leaking into the test.
        """
        self.acted_as.add(principal)
        headers = {"Authorization": f"Bearer {token}"}
        if org is not None:
            headers["X-Organization-Id"] = str(self.org(org).id)
        return await asyncio.create_task(self._request(method, path, headers, json))

    async def _request(
        self, method: str, path: str, headers: dict[str, str], json: object | None
    ) -> httpx.Response:
        async with self._http() as http:
            return await http.request(
                method, f"{settings.API_V1_STR}{path}", headers=headers, json=json
            )

    async def impersonate(
        self, *, admin: str = "P-APP-ADMIN-NON-MEMBER", target: str = "P-MEMBER"
    ) -> str:
        """Open `admin`'s impersonation of `target`, as the admin console does; its access token.

        Starting is setup, acting under the token is the case, so no actor is recorded.
        """
        started = await ImpersonationService(self.db).start(
            admin=self.users[admin],
            target_id=self.users[target].id,
            ip_address=None,
            user_agent=None,
        )
        return started.access_token

    async def issue_key(self, issuer: str, scopes: list[Perm], *, name: str) -> str:
        """The raw key `issuer` creates for `scopes` through `ApiKeyService.create`.

        Setup, so no actor is recorded; present it with `present` or
        authenticate it with `authenticate_key`.
        """
        created = await ApiKeyService(self.db).create(
            await self.setup_ctx(issuer), ApiKeyCreate(name=name, scopes=scopes)
        )
        return created.key

    async def authenticate_key(self, raw: str, *, as_principal: str) -> Principal:
        """The context `raw` authenticates as; `as_principal` is recorded as the actor."""
        caller = await ApiKeyService(self.db).authenticate(raw)
        self.acted_as.add(as_principal)
        return caller.context

    async def key_context(self, principal: str) -> Principal:
        """The context a key the world holds (`KEYS`) authenticates as."""
        return await self.authenticate_key(self.keys[principal], as_principal=principal)

    async def impersonated_ctx(
        self, *, target: str = "P-MEMBER", principal: str = "P-IMPERSONATED"
    ) -> Principal:
        """`target`'s context from the request dependencies, with the impersonation bound.

        `get_current_user` calls `ImpersonationService.verify` on the token, which
        sets `current_impersonator()` for the rest of the task; the context itself
        then comes from `get_active_organization` and `get_auth_context` over the
        target's rows, as for any session. `principal` is recorded as the actor, and
        the case ends the impersonation with `set_impersonator(None)`.
        """
        token = await self.impersonate(target=target)
        payload = verify_token(token)
        assert payload is not None
        member = self.users[target]
        await ImpersonationService(self.db).verify(
            payload=payload, token=token, subject=str(member.id)
        )
        self.acted_as.add(principal)
        assert current_impersonator() is not None
        return await session_context(self.db, member, self.org_a)

    async def project(
        self, owner: str, visibility: Visibility = Visibility.PRIVATE, **fields: str
    ) -> Project:
        """A project `owner` owns in org A, written as a row; `fields` set further columns."""
        fields.setdefault("name", f"Project {uuid.uuid4().hex[:6]}")
        row = Project(
            id=uuid.uuid4(),
            organization_id=self.org_a.id,
            owner_user_id=self.user(owner).id,
            visibility=visibility.value,
            **fields,
        )
        self.db.add(row)
        await self.db.flush()
        return row

    async def run_key(
        self,
        principal: str = "P-MEMBER",
        *,
        agent_id: uuid.UUID | None = None,
        run_id: uuid.UUID | None = None,
        reporting_only: bool = False,
    ) -> str:
        """The credential a run of `principal`'s is lent for its platform tools (P-KEY-INTERNAL).

        Minted by `ApiKeyService.issue_for_run` over their session context, as the
        runner mints it. `run_id` defaults to a fresh one.
        """
        raw = await ApiKeyService(self.db).issue_for_run(
            await self.setup_ctx(principal),
            agent_id=agent_id,
            run_id=run_id or uuid.uuid4(),
            reporting_only=reporting_only,
        )
        assert raw is not None
        return raw

    async def set_role(self, principal: str, role: OrgRoleName) -> None:
        """P-OWNER changes `principal`'s role in org A through `MemberService.change_role`."""
        owner_ctx = await self.setup_ctx("P-OWNER")
        await MemberService(self.db).change_role(
            self.org_a.id, self.users[principal].id, role.value, owner_ctx
        )

    async def remove(self, principal: str) -> None:
        """P-OWNER removes `principal` from org A through `MemberService.remove`."""
        owner_ctx = await self.setup_ctx("P-OWNER")
        await MemberService(self.db).remove(self.org_a.id, self.users[principal].id, owner_ctx)

    async def deactivate(self, principal: str) -> None:
        """P-APP-ADMIN-MEMBER deactivates `principal`'s account through `UserService.admin_update`.

        The admin route's own call; the membership row stays.
        """
        await UserService(self.db).admin_update(
            self.users[principal].id,
            UserUpdate(is_active=False),
            acting_admin_id=self.users["P-APP-ADMIN-MEMBER"].id,
        )

    async def parked(
        self, person: str, kind: Literal["platform", "deployment", "ordinary"]
    ) -> ToolApproval:
        """A pending call on a web run `person` started in org A, as the runner parks it.

        Written by `ApprovalService.request` for a run in `awaiting_approval`.
        `platform` and `deployment` are platform calls that always ask, as the
        platform binding marks them; `ordinary` is a gated tool of no special kind.
        """
        agent = await self.agent(person, Visibility.PRIVATE)
        approval_id = uuid.uuid4()
        run = AgentRun(
            id=uuid.uuid4(),
            organization_id=self.org_a.id,
            agent_id=agent.id,
            agent_version_id=agent.current_version_id,
            user_id=self.users[person].id,
            status=RunStatus.AWAITING_APPROVAL.value,
            surface=RunSurface.WEB.value,
            started_at=datetime.now(UTC),
            paused_state={"tool_call_ids": {str(approval_id): f"call-{approval_id.hex[:8]}"}},
        )
        self.db.add(run)
        await self.db.flush()
        tool_id = {
            "platform": "agenticos_publish_agent",
            "deployment": "agenticos_change_deployment",
            "ordinary": "send_email",
        }[kind]
        tool_args = {"to": "customer@example.com"} if kind == "ordinary" else {"agent_id": "x"}
        return await ApprovalService(self.db).request(
            approval_id=approval_id,
            organization_id=self.org_a.id,
            run_id=run.id,
            agent_id=agent.id,
            tool_id=tool_id,
            tool_args=tool_args,
            always_asks=kind != "ordinary",
            platform_call=kind != "ordinary",
        )

    @asynccontextmanager
    async def _http(self) -> AsyncGenerator[AsyncClient]:
        async def session() -> AsyncIterator[AsyncSession]:
            yield self.db

        before = dict(app.dependency_overrides)
        app.dependency_overrides[deps.get_db_session] = session
        app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as http:
                yield http
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(before)

    async def agent(
        self,
        owner: str,
        visibility: Visibility,
        *,
        published: bool = True,
        kind: AgentKind = AgentKind.AGENT,
    ) -> Agent:
        """An agent `owner` owns in their organization, on org A's model when it is in A.

        Published means a version 1 frozen from the draft, as a publish leaves it.
        """
        seat = SEATS[owner]
        assert seat.org is not None
        organization = self.org(seat.org)
        name = f"Agent {uuid.uuid4().hex[:6]}"
        spec: dict[str, str] = {"name": name}
        if organization is self.org_a and self.model_profile_a is not None:
            spec["model_profile_id"] = str(self.model_profile_a.id)
        row = Agent(
            id=uuid.uuid4(),
            organization_id=organization.id,
            owner_user_id=self.users[owner].id,
            created_by_user_id=self.users[owner].id,
            visibility=visibility.value,
            kind=kind.value,
            slug=f"agent-{uuid.uuid4().hex[:8]}",
            name=name,
            draft_spec=spec,
            status=AgentStatus.DRAFT.value,
        )
        self.db.add(row)
        await self.db.flush()
        if published:
            version = AgentVersion(
                organization_id=organization.id, agent_id=row.id, version=1, spec=spec
            )
            self.db.add(version)
            await self.db.flush()
            row.current_version_id, row.status = version.id, AgentStatus.PUBLISHED.value
            await self.db.flush()
        return row

    async def grant(
        self, resource_type: str, resource_id: uuid.UUID, principal: str, level: GrantLevel
    ) -> None:
        """Share one row with one person in org A."""
        await resource_grant_repo.upsert(
            self.db,
            organization_id=self.org_a.id,
            subject_user_id=self.user(principal).id,
            resource_type=resource_type,
            resource_id=resource_id,
            level=level,
            created_by_user_id=self.users["P-OWNER"].id,
        )

    async def group_grant(
        self,
        resource_type: str,
        resource_id: uuid.UUID,
        members: Sequence[str],
        level: GrantLevel,
    ) -> Group:
        """Share one row with a new org A group holding `members`."""
        group = Group(organization_id=self.org_a.id, name=f"Dept {uuid.uuid4().hex[:6]}")
        self.db.add(group)
        await self.db.flush()
        for principal in members:
            self.db.add(GroupMember(group_id=group.id, user_id=self.user(principal).id))
        await self.db.flush()
        await resource_grant_repo.upsert_for_group(
            self.db,
            organization_id=self.org_a.id,
            subject_group_id=group.id,
            resource_type=resource_type,
            resource_id=resource_id,
            level=level,
            created_by_user_id=self.users["P-OWNER"].id,
        )
        return group

    async def make_assistant(self, agent: Agent) -> None:
        """Make `agent` its organization's assistant (the AI Architect)."""
        await organization_assistant_repo.create(
            self.db, organization_id=agent.organization_id, agent_id=agent.id, mark_path=None
        )


async def _person(db: AsyncSession, seat: _Seat) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=seat.is_active,
        is_app_admin=seat.is_app_admin,
    )
    db.add(user)
    await db.flush()
    return user


async def _organization(db: AsyncSession, creator: User, name: str) -> Organization:
    organization = Organization(
        id=uuid.uuid4(),
        name=name,
        slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}",
        created_by_user_id=creator.id,
    )
    db.add(organization)
    await db.flush()
    return organization


async def build_world(db: AsyncSession) -> World:
    """Create both organizations, every principal in `SEATS` and `KEYS`, and org A's model."""
    users = {principal: await _person(db, seat) for principal, seat in SEATS.items()}
    org_a = await _organization(db, users["P-OWNER"], "Acme")
    org_b = await _organization(db, users["P-OTHER-ORG-OWNER"], "Globex")
    for principal, seat in SEATS.items():
        if seat.org is not None and seat.role is not None:
            db.add(
                OrganizationMember(
                    organization_id=(org_a if seat.org == "A" else org_b).id,
                    user_id=users[principal].id,
                    role=seat.role.value,
                )
            )
    await db.flush()
    world = World(db=db, org_a=org_a, org_b=org_b, users=users)

    secret_id = await provider_key(db, org_a.id)
    profile = ModelProfile(
        organization_id=org_a.id,
        label="GPT",
        provider="openai",
        model="gpt-4o",
        secret_id=secret_id,
    )
    db.add(profile)
    await db.flush()
    world.model_profile_a = profile

    issuer = await world.ctx(KEY_ISSUER)
    keys = ApiKeyService(db)
    presets = {preset.id: preset.scopes for preset in keys.scope_catalog(issuer).presets}
    for principal, preset in KEYS.items():
        created = await keys.create(issuer, ApiKeyCreate(name=principal, scopes=presets[preset]))
        world.keys[principal] = created.key
    world.acted_as.clear()
    return world


async def approvals_only_key(w: World) -> Principal:
    """The context of a key P-ADMIN issues for `approvals:decide` and `agents:view`.

    It decides and views the agent but views no run, so only the `runs:view` scope
    hides a claim from it. Recorded as P-KEY-NARROW.
    """
    raw = await w.issue_key(
        "P-ADMIN", [Perm.APPROVALS_DECIDE, Perm.AGENTS_VIEW], name="P-KEY-NARROW"
    )
    return await w.authenticate_key(raw, as_principal="P-KEY-NARROW")


async def private_chat(w: World, owner: str, *, run: AgentRun | None = None) -> Conversation:
    """A private chat of `owner`'s, holding one question and its answer, tied to `run`."""
    conversation = await conversation_repo.create_conversation(
        w.db, organization_id=w.org_a.id, user_id=w.users[owner].id, title="Quarterly numbers"
    )
    for role, content in (("user", "What did we spend in Q3?"), ("assistant", "Forty thousand.")):
        await conversation_repo.create_message(
            w.db,
            conversation_id=conversation.id,
            role=role,
            content=content,
            run_id=None if run is None else run.id,
            agent_id=None if run is None or role == "user" else run.agent_id,
        )
    return conversation


async def web_chat_parked(
    w: World, person: str, kind: Literal["platform", "ordinary"]
) -> ToolApproval:
    """A pending call on `person`'s web run, which now belongs to a conversation."""
    parked = await w.parked(person, kind)
    run = await w.db.get(AgentRun, parked.run_id)
    assert run is not None
    run.conversation_id = (await private_chat(w, person, run=run)).id
    await w.db.flush()
    return parked


async def also_parked(
    w: World, first: ToolApproval, kind: Literal["platform", "ordinary"]
) -> ToolApproval:
    """A second pending call on the run `first` parked, so the run waits on both."""
    run = await w.db.get(AgentRun, first.run_id)
    assert run is not None and run.paused_state is not None
    approval_id = uuid.uuid4()
    run.paused_state = {
        **run.paused_state,
        "tool_call_ids": {
            **run.paused_state["tool_call_ids"],
            str(approval_id): f"call-{approval_id.hex[:8]}",
        },
    }
    await w.db.flush()
    platform = kind == "platform"
    return await ApprovalService(w.db).request(
        approval_id=approval_id,
        organization_id=w.org_a.id,
        run_id=run.id,
        agent_id=first.agent_id,
        tool_id="agenticos_publish_agent" if platform else "send_email",
        tool_args={"agent_id": "x"} if platform else {"to": "customer@example.com"},
        always_asks=platform,
        platform_call=platform,
    )


async def settled_by(w: World, decider: str, *approvals: ToolApproval) -> None:
    """`decider` approves each call in the console, as a setup step."""
    ctx = await w.setup_ctx(decider)
    for approval in approvals:
        await ApprovalService(w.db).decide(ctx, approval.id, approved=True)


class Continued:
    """What the server's continuation did with the run: who it resumed it as, and under whom."""

    def __init__(self) -> None:
        self.contexts: list[Principal] = []
        self.impersonators: list[uuid.UUID | None] = []


async def continued_on_the_server(
    w: World,
    principal: str,
    parked: ToolApproval,
    *,
    decider: str,
    impersonator: str | None = None,
) -> tuple[Outcome, Continued]:
    """`decider` settled the run's last call elsewhere; the worker's job continues it.

    The job opens a session of its own, so it is handed the world's, and the run's
    resume is replaced by a recorder, so no model is reached. A refusal is silent
    (the run stays parked), so it is read from the resume that did not happen and
    reported as `filtered_out`.
    """
    w.acted_as.add(principal)
    seen = Continued()

    @asynccontextmanager
    async def world_session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    async def resume(
        _runner: AgentRunnerService, ctx: Principal, _run_id: uuid.UUID, **_: object
    ) -> None:
        seen.contexts.append(ctx)
        seen.impersonators.append(current_impersonator())

    try:
        with (
            patch.object(web_chat_continuation, "get_db_context", world_session),
            patch.object(AgentRunnerService, "resume", resume),
        ):
            await web_chat_continuation.continue_in_web_chat(
                organization_id=w.org_a.id,
                run_id=parked.run_id,
                decider_user_id=w.users[decider].id,
                impersonator_id=None if impersonator is None else w.users[impersonator].id,
                approval_id=parked.id,
            )
    finally:
        set_impersonator(None)
    return ("allowed" if seen.contexts else "filtered_out"), seen


async def continuation_jobs(w: World, parked: ToolApproval) -> list[BackgroundJob]:
    rows = (
        await w.db.execute(
            select(BackgroundJob).where(BackgroundJob.kind == CONTINUE_WEB_CHAT.kind)
        )
    ).scalars()
    return [job for job in rows if job.payload.get("approval_id") == str(parked.id)]
