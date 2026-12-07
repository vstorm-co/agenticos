"""Two organizations and the M0 principals, as real rows, for the authorization matrices.

The characterization matrices in `docs/plans/authz/m0/matrices/` pin what the code
does today for a principal, a resource and an action. A principal here is built
the way production builds it, never as an `AuthContext` assembled to look right:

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

import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Literal
from unittest.mock import MagicMock

import httpx
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthenticationError, AuthorizationError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName
from app.core.security import create_access_token
from app.db.models.agent import Agent, AgentKind, AgentStatus, AgentVersion
from app.db.models.credential import ModelProfile
from app.db.models.group import Group, GroupMember
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.main import app
from app.repositories import organization_assistant_repo, resource_grant_repo
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService
from app.services.session import SessionService
from tests.integration._keys import provider_key

Outcome = Literal[
    "allowed",
    "authorization_error",
    "not_found",
    "principal_revoked",
    "tool_error",
    "filtered_out",
]


class _FilteredOut:
    """A listing answered and left the row out."""


FILTERED_OUT = _FilteredOut()
"""Return this from a listing action when the target row is not in the answer."""


async def outcome(call: Callable[[], Awaitable[object]]) -> Outcome:
    """What `call` did, in the matrices' words.

    Only authorization answers are translated. Anything else - a validation
    refusal, a conflict, an unexpected status - propagates or fails, because a
    case that ends there did not reach the decision it claims to pin.
    """
    try:
        result = await call()
    except NotFoundError:
        return "not_found"
    except AuthorizationError:
        return "authorization_error"
    except AuthenticationError:
        return "principal_revoked"
    if result is FILTERED_OUT:
        return "filtered_out"
    if isinstance(result, httpx.Response):
        return _from_status(result)
    return "allowed"


# Read from the error envelope's code rather than the status alone: a 404 from a
# route that does not exist carries no envelope, and a 403 for a missing second
# factor (MFA_REQUIRED) or an access request is not the refusal a case pins.
_ANSWERS: dict[tuple[int, str], Outcome] = {
    (401, "AUTHENTICATION_ERROR"): "principal_revoked",
    (403, "AUTHORIZATION_ERROR"): "authorization_error",
    (404, "NOT_FOUND"): "not_found",
}


def _from_status(response: httpx.Response) -> Outcome:
    if response.is_success:
        return "allowed"
    try:
        code = response.json()["error"]["code"]
    except ValueError, KeyError, TypeError:
        code = None
    answer = _ANSWERS.get((response.status_code, code)) if isinstance(code, str) else None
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


async def session_context(db: AsyncSession, user: User, organization: Organization) -> AuthContext:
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
    # Every principal a case acted as, through `ctx`, `call` or `as_user`; the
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

    async def ctx(self, principal: str) -> AuthContext:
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
        async with self._http() as http:
            return await http.request(
                method, f"{settings.API_V1_STR}{path}", headers=headers, json=json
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
