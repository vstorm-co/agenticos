"""The artifacts characterization matrix, `docs/plans/authz/m0/matrices/artifacts.yaml`, against real rows.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the page rows a
case needs on top of the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML. A case pinned
`suspicious` asserts today's behaviour as well.

A page here is the row a publish leaves (`Artifact` and its `ArtifactVersion`s),
written directly: nothing in these cases reads the page's bytes, so no storage is
touched and no model or network is reached. A page that reads data is a page with
a pending version bound to a workflow's log, the one binding that needs no table:
version 1 reads nothing and is served to everybody, version 2 waits for its
owner's consent. "Which version does the caller see" is then the number the page
or its listing reports. A case that asks whether the latest, unconsented version
is served answers `allowed` when it is and `filtered_out` when the caller is
served the last consented one instead.

P-KEY-OPERATOR-NARROW is a key P-OPERATOR issues with only `tables:view` and
`artifacts:view`: it reads every table but views no workflow (F-239).
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from app.core.permissions import Perm
from app.db.models.artifact import Artifact, ArtifactMediaType, ArtifactVersion, ConsentState
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.db.models.workflow import Workflow, WorkflowStatus
from app.repositories import artifact_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.artifact import (
    ArtifactAutoConsentUpdate,
    ArtifactConsentCreate,
    ArtifactOwnerUpdate,
    WorkflowLogBinding,
)
from app.services import artifact as artifact_service
from app.services.access import ARTIFACT
from app.services.api_key import ApiKeyService
from app.services.artifact import ArtifactService
from app.services.artifact_consent import AUTO_CONSENT_WORDING
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

PRIVATE, TEAM, ORG = Visibility.PRIVATE, Visibility.TEAM, Visibility.ORG
FINGERPRINT = "f" * 64
LATEST = 2
"""The number of the version waiting for its owner's consent on a page `_data_page` builds."""

MATRIX = authz_matrix.load("artifacts")
SETUPS, case = authz_matrix.registry()


async def _page(
    w: World,
    owner: str | User | None,
    visibility: Visibility,
    *,
    archived: bool = False,
    agent_id: uuid.UUID | None = None,
    auto_consent: bool = False,
) -> Artifact:
    """A page `owner` owns in org A (nobody when `None`), with one version that reads no data."""
    user = owner if isinstance(owner, User) or owner is None else w.user(owner)
    row = Artifact(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=user.id if user is not None else None,
        visibility=visibility.value,
        agent_id=agent_id,
        name=f"page-{uuid.uuid4().hex[:8]}",
        title="Report",
        archived_at=datetime.now(UTC) if archived else None,
        auto_consent=auto_consent,
    )
    w.db.add(row)
    await w.db.flush()
    await _version(w, row, 1)
    return row


async def _version(
    w: World,
    page: Artifact,
    number: int,
    *,
    state: ConsentState = ConsentState.NOT_NEEDED,
    bindings: list[dict[str, object]] | None = None,
) -> ArtifactVersion:
    version = ArtifactVersion(
        id=uuid.uuid4(),
        artifact_id=page.id,
        number=number,
        media_type=ArtifactMediaType.HTML.value,
        size_bytes=1,
        sha256=uuid.uuid4().hex * 2,
        storage_path=f"authz/{page.id}/{number}",
        bindings=bindings or [],
        consent_state=state.value,
        query_fingerprint=FINGERPRINT if bindings else None,
    )
    w.db.add(version)
    await w.db.flush()
    return version


async def _data_page(w: World, owner: str | User, visibility: Visibility = ORG) -> Artifact:
    """A page whose latest version (2) reads a workflow's log and waits for its owner's consent.

    Version 1 reads nothing, so it is what the page's audience is served. The workflow is
    organization-wide and P-OWNER's, so the page's owner may view it.
    """
    workflow = Workflow(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        owner_user_id=w.user("P-OWNER").id,
        created_by_user_id=w.user("P-OWNER").id,
        slug=f"wf-{uuid.uuid4().hex[:8]}",
        name="Nightly",
        status=WorkflowStatus.DRAFT.value,
        visibility=ORG.value,
    )
    w.db.add(workflow)
    await w.db.flush()
    page = await _page(w, owner, visibility)
    log = WorkflowLogBinding(name="runs", workflow_id=workflow.id, lines=10)
    await _version(
        w, page, LATEST, state=ConsentState.PENDING, bindings=[log.model_dump(mode="json")]
    )
    return page


async def _grant(w: World, page: Artifact, principal: str, level: GrantLevel) -> None:
    await w.grant(ARTIFACT.key, page.id, principal, level)


async def _midrun(w: World, principal: str) -> User:
    """The person behind P-REMOVED-MIDRUN: a fresh active member of org A."""
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password="x",
        is_active=True,
    )
    w.db.add(user)
    await w.db.flush()
    w.db.add(OrganizationMember(organization_id=w.org_a.id, user_id=user.id, role="member"))
    await w.db.flush()
    w.users[principal] = user
    return user


async def _narrow_key(w: World) -> str:
    """P-KEY-OPERATOR-NARROW: P-OPERATOR's key holding `tables:view` and `artifacts:view` only."""
    created = await ApiKeyService(w.db).create(
        await w.setup_ctx("P-OPERATOR"),
        ApiKeyCreate(name="narrow", scopes=[Perm.TABLES_VIEW, Perm.ARTIFACTS_VIEW]),
    )
    return created.key


async def _listed(
    w: World,
    principal: str,
    target: Artifact,
    *,
    control: Artifact | None = None,
    archived: bool = False,
) -> Outcome:
    """Whether `principal`'s page listing holds `target`; `control` must be in it either way."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        listed = await ArtifactService(w.db).list_readable(
            ctx, include_archived=archived, limit=100
        )
        ids = {item.id for item in listed.items}
        if control is not None:
            assert control.id in ids, "the control page is not listed: the listing proves nothing"
        return listed if target.id in ids else FILTERED_OUT

    return await outcome(listing)


def _listed_in(response: httpx.Response, target: Artifact, control: Artifact) -> object:
    if not response.is_success:
        return response
    ids = {item["id"] for item in response.json()["items"]}
    assert str(control.id) in ids, "the control page is not listed: the listing proves nothing"
    return response if str(target.id) in ids else FILTERED_OUT


# listing: R-054


@case("M-ART-001")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-OWNER", PRIVATE)
    control = await _page(w, "P-OWNER", ORG)
    return await _listed(w, "P-MEMBER", hidden, control=control)


@case("M-ART-002")
async def _(w: World) -> Outcome:
    return await _listed(w, "P-MEMBER", await _page(w, "P-MEMBER", PRIVATE))


@case("M-ART-003")
async def _(w: World) -> Outcome:
    return await _listed(w, "P-MEMBER", await _page(w, "P-OWNER", ORG))


@case("M-ART-004")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-OWNER", PRIVATE)
    await _grant(w, page, "P-MEMBER", GrantLevel.READ)
    return await _listed(w, "P-MEMBER", page)


@case("M-ART-005")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-OWNER", TEAM)
    control = await _page(w, "P-OWNER", ORG)
    return await _listed(w, "P-MEMBER", hidden, control=control)


@case("M-ART-006")
async def _(w: World) -> Outcome:
    return await _listed(w, "P-OPERATOR", await _page(w, "P-OWNER", PRIVATE))


@case("M-ART-007")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-OWNER", PRIVATE)
    control = await _page(w, "P-OWNER", ORG)
    return await _listed(w, "P-VIEWER", hidden, control=control)


@case("M-ART-008")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-OWNER", PRIVATE)
    control = await _page(w, "P-OWNER", ORG)

    async def listing() -> object:
        response = await w.call("P-KEY-FULL", "GET", "/artifacts?limit=100", org=None)
        return _listed_in(response, hidden, control)

    return await outcome(listing)


# archived listing: R-057


@case("M-ART-009")
async def _(w: World) -> Outcome:
    return await _listed(
        w, "P-MEMBER", await _page(w, "P-MEMBER", PRIVATE, archived=True), archived=True
    )


@case("M-ART-010")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-OWNER", ORG, archived=True)
    control = await _page(w, "P-MEMBER", PRIVATE, archived=True)
    return await _listed(w, "P-MEMBER", hidden, control=control, archived=True)


@case("M-ART-011")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-OWNER", ORG, archived=True)
    await _grant(w, page, "P-MEMBER", GrantLevel.EDIT)
    return await _listed(w, "P-MEMBER", page, archived=True)


@case("M-ART-012")
async def _(w: World) -> Outcome:
    return await _listed(
        w, "P-BUILDER", await _page(w, "P-MEMBER", ORG, archived=True), archived=True
    )


@case("M-ART-013")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-MEMBER", PRIVATE, archived=True)
    control = await _page(w, "P-MEMBER", PRIVATE)
    return await _listed(w, "P-BUILDER", hidden, control=control, archived=True)


@case("M-ART-014")
async def _(w: World) -> Outcome:
    return await _listed(
        w, "P-ADMIN", await _page(w, "P-MEMBER", PRIVATE, archived=True), archived=True
    )


@case("M-ART-015")
async def _(w: World) -> Outcome:
    hidden = await _page(w, "P-MEMBER", ORG, archived=True)
    control = await _page(w, "P-MEMBER", ORG)
    return await _listed(w, "P-OPERATOR", hidden, control=control, archived=True)


# changing the owner: R-225


async def _hand_over(w: World, principal: str, page: Artifact, to: str = "P-BUILDER") -> Outcome:
    ctx = await w.ctx(principal)
    data = ArtifactOwnerUpdate(user_id=w.user(to).id)
    return await outcome(lambda: ArtifactService(w.db).change_owner(ctx, page.id, data))


@case("M-ART-016")
async def _(w: World) -> Outcome:
    return await _hand_over(w, "P-MEMBER", await _page(w, "P-MEMBER", PRIVATE))


@case("M-ART-017")
async def _(w: World) -> Outcome:
    return await _hand_over(w, "P-ADMIN", await _page(w, "P-MEMBER", PRIVATE))


@case("M-ART-018")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", ORG)
    await _grant(w, page, "P-BUILDER", GrantLevel.EDIT)
    return await _hand_over(w, "P-BUILDER", page, to="P-OPERATOR")


@case("M-ART-019")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-OWNER", ORG)
    await _grant(w, page, "P-MEMBER", GrantLevel.EDIT)
    return await _hand_over(w, "P-MEMBER", page)


@case("M-ART-020")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", PRIVATE)
    body = {"user_id": str(w.user("P-BUILDER").id)}
    return await outcome(
        lambda: w.call("P-KEY-FULL", "PUT", f"/artifacts/{page.id}/owner", json=body, org=None)
    )


@case("M-ART-021")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", PRIVATE)
    token = await w.impersonate()
    body = {"user_id": str(w.user("P-BUILDER").id)}
    return await outcome(
        lambda: w.present("P-IMPERSONATED", token, "PUT", f"/artifacts/{page.id}/owner", json=body)
    )


@case("M-ART-022")
async def _(w: World) -> Outcome:
    return await _hand_over(w, "P-ADMIN", await _page(w, None, ORG))


# confirming a version's data: R-226


async def _confirm(w: World, principal: str, page: Artifact) -> Outcome:
    ctx = await w.ctx(principal)
    version = await artifact_repo.get_version_by_number(w.db, page.id, LATEST)
    assert version is not None
    data = ArtifactConsentCreate(fingerprint=FINGERPRINT)
    return await outcome(lambda: ArtifactService(w.db).confirm_data(ctx, page.id, version.id, data))


async def _confirm_over_http(
    w: World, principal: str, page: Artifact, *, token: str | None = None
) -> Outcome:
    version = await artifact_repo.get_version_by_number(w.db, page.id, LATEST)
    assert version is not None
    path = f"/artifacts/{page.id}/versions/{version.id}/consent"
    body = {"fingerprint": FINGERPRINT}
    if token is not None:
        return await outcome(lambda: w.present(principal, token, "POST", path, json=body))
    return await outcome(lambda: w.call(principal, "POST", path, json=body, org=None))


@case("M-ART-023")
async def _(w: World) -> Outcome:
    return await _confirm(w, "P-MEMBER", await _data_page(w, "P-MEMBER"))


@case("M-ART-024")
async def _(w: World) -> Outcome:
    return await _confirm(w, "P-ADMIN", await _data_page(w, "P-MEMBER"))


@case("M-ART-025")
async def _(w: World) -> Outcome:
    page = await _data_page(w, "P-MEMBER")
    await _grant(w, page, "P-BUILDER", GrantLevel.EDIT)
    return await _confirm(w, "P-BUILDER", page)


@case("M-ART-026")
async def _(w: World) -> Outcome:
    return await _confirm_over_http(w, "P-KEY-FULL", await _data_page(w, "P-MEMBER"))


@case("M-ART-027")
async def _(w: World) -> Outcome:
    page = await _data_page(w, "P-MEMBER")
    return await _confirm_over_http(w, "P-IMPERSONATED", page, token=await w.impersonate())


# auto-consent: R-228


async def _auto_consent(w: World, principal: str, page: Artifact, *, enabled: bool) -> Outcome:
    ctx = await w.ctx(principal)
    data = ArtifactAutoConsentUpdate(
        enabled=enabled, confirmed=AUTO_CONSENT_WORDING if enabled else None
    )
    return await outcome(lambda: ArtifactService(w.db).set_auto_consent(ctx, page.id, data))


@case("M-ART-028")
async def _(w: World) -> Outcome:
    return await _auto_consent(w, "P-MEMBER", await _page(w, "P-MEMBER", ORG), enabled=True)


@case("M-ART-029")
async def _(w: World) -> Outcome:
    return await _auto_consent(w, "P-ADMIN", await _page(w, "P-MEMBER", ORG), enabled=True)


@case("M-ART-030")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", ORG, auto_consent=True)
    return await _auto_consent(w, "P-ADMIN", page, enabled=False)


@case("M-ART-031")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", ORG, auto_consent=True)
    await _grant(w, page, "P-BUILDER", GrantLevel.EDIT)
    return await _auto_consent(w, "P-BUILDER", page, enabled=False)


@case("M-ART-032")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", ORG)
    body = {"enabled": True, "confirmed": AUTO_CONSENT_WORDING}
    return await outcome(
        lambda: w.call(
            "P-KEY-FULL", "PATCH", f"/artifacts/{page.id}/auto-consent", json=body, org=None
        )
    )


@case("M-ART-033")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", ORG)
    token = await w.impersonate()
    body = {"enabled": True, "confirmed": AUTO_CONSENT_WORDING}
    return await outcome(
        lambda: w.present(
            "P-IMPERSONATED", token, "PATCH", f"/artifacts/{page.id}/auto-consent", json=body
        )
    )


@case("M-ART-034")
async def _(w: World) -> Outcome:
    page = await _page(w, "P-MEMBER", ORG, auto_consent=True)
    body = {"enabled": False}
    return await outcome(
        lambda: w.call(
            "P-KEY-FULL", "PATCH", f"/artifacts/{page.id}/auto-consent", json=body, org=None
        )
    )


# the version served: R-227, F-239


def _served(number: int) -> object:
    """`FILTERED_OUT` for the last consented version (1), which is all a withheld latest leaves."""
    assert number == 1, f"version {number} is neither the latest nor the consented one"
    return FILTERED_OUT


def _latest_in_detail(response: httpx.Response) -> object:
    if not response.is_success:
        return response
    number = response.json()["current_version"]["number"]
    return response if number == LATEST else _served(number)


def _latest_in_listing(response: httpx.Response, page: Artifact) -> object:
    if not response.is_success:
        return response
    for item in response.json()["items"]:
        if item["id"] == str(page.id):
            number = item["current_version"]["number"]
            return response if number == LATEST else _served(number)
    raise AssertionError("the page is not listed: the listing says nothing of its version")


async def _served_to_owner(w: World, owner: str, page: Artifact) -> None:
    """The control of a withheld latest version: the page's owner is served it."""
    detail = await ArtifactService(w.db).read(await w.setup_ctx(owner), page.id)
    assert detail.current_version is not None
    assert detail.current_version.number == LATEST, "the owner is not served the latest version"


async def _opens_latest(
    w: World, principal: str, page: Artifact, *, owner: str | None = None
) -> Outcome:
    """Whether `principal` opening the page is served its latest, unconsented version.

    `owner` is the page's owner, when it is not `principal`: it must be served the latest
    version, so a withheld one is withheld from `principal` and not missing.
    """
    ctx = await w.ctx(principal)

    async def read() -> object:
        detail = await ArtifactService(w.db).read(ctx, page.id)
        assert detail.current_version is not None
        if detail.current_version.number == LATEST:
            return detail
        if owner is not None:
            await _served_to_owner(w, owner, page)
        return _served(detail.current_version.number)

    return await outcome(read)


async def _lists_latest(
    w: World, principal: str, page: Artifact, *, owner: str | None = None
) -> Outcome:
    """Whether `principal`'s page listing reports the page at its latest, unconsented version.

    `owner` as in :func:`_opens_latest`.
    """
    ctx = await w.ctx(principal)

    async def listing() -> object:
        listed = await ArtifactService(w.db).list_readable(ctx, limit=100)
        [item] = [item for item in listed.items if item.id == page.id]
        assert item.current_version is not None
        if item.current_version.number == LATEST:
            return listed
        if owner is not None:
            await _served_to_owner(w, owner, page)
        return _served(item.current_version.number)

    return await outcome(listing)


@case("M-ART-035")
async def _(w: World) -> Outcome:
    return await _opens_latest(w, "P-MEMBER", await _data_page(w, "P-MEMBER"))


@case("M-ART-036")
async def _(w: World) -> Outcome:
    return await _opens_latest(w, "P-MEMBER", await _data_page(w, "P-OWNER"), owner="P-OWNER")


@case("M-ART-037")
async def _(w: World) -> Outcome:
    return await _opens_latest(w, "P-OPERATOR", await _data_page(w, "P-MEMBER"))


@case("M-ART-038")
async def _(w: World) -> Outcome:
    page = await _data_page(w, "P-OWNER")
    await _grant(w, page, "P-MEMBER", GrantLevel.EDIT)
    return await _opens_latest(w, "P-MEMBER", page)


@case("M-ART-039")
async def _(w: World) -> Outcome:
    return await _opens_latest(w, "P-VIEWER", await _data_page(w, "P-MEMBER"), owner="P-MEMBER")


@case("M-ART-040")
async def _(w: World) -> Outcome:
    return await _lists_latest(w, "P-OPERATOR", await _data_page(w, "P-MEMBER"))


@case("M-ART-041")
async def _(w: World) -> Outcome:
    return await _lists_latest(w, "P-MEMBER", await _data_page(w, "P-OWNER"), owner="P-OWNER")


@case("M-ART-046")
async def _(w: World) -> Outcome:
    page = await _data_page(w, "P-OWNER")
    await _grant(w, page, "P-MEMBER", GrantLevel.EDIT)
    return await _lists_latest(w, "P-MEMBER", page)


@case("M-ART-047")
async def _(w: World) -> Outcome:
    return await _opens_latest(w, "P-VIEWER", await _data_page(w, "P-VIEWER"))


@case("M-ART-048")
async def _(w: World) -> Outcome:
    return await _lists_latest(w, "P-VIEWER", await _data_page(w, "P-VIEWER"))


@case("M-ART-042")
async def _(w: World) -> Outcome:
    page = await _data_page(w, "P-MEMBER")
    key = await _narrow_key(w)

    async def read() -> object:
        response = await w.present(
            "P-KEY-OPERATOR-NARROW", key, "GET", f"/artifacts/{page.id}", org=None
        )
        result = _latest_in_detail(response)
        if result is FILTERED_OUT:
            await _served_to_owner(w, "P-MEMBER", page)
        return result

    return await outcome(read)


@case("M-ART-043")
async def _(w: World) -> Outcome:
    page = await _data_page(w, "P-MEMBER")
    key = await _narrow_key(w)

    async def listing() -> object:
        response = await w.present(
            "P-KEY-OPERATOR-NARROW", key, "GET", "/artifacts?limit=100", org=None
        )
        result = _latest_in_listing(response, page)
        if result is FILTERED_OUT:
            await _served_to_owner(w, "P-MEMBER", page)
        return result

    return await outcome(listing)


# a run for a departed owner: F-240


async def _run_listing(
    w: World,
    principal: str,
    target: Artifact,
    agent_id: uuid.UUID,
    *,
    control: Artifact | None = None,
    editable: bool = True,
) -> Outcome:
    """Whether the agent's run for `principal` lists `target`, as a page it may edit by default.

    `control` must be listed either way. With `editable` false a listed page is enough, so
    the answer is the listing's own and not `may_edit`'s.
    """
    person = w.as_user(principal)

    async def listing() -> object:
        listed = await artifact_service.list_for_run_with(
            w.db,
            organization_id=w.org_a.id,
            agent_id=agent_id,
            reader_user_id=person.id,
            editor_user_id=person.id,
            run_id=None,
            room=False,
        )
        by_name = {item.name: item for item in listed.items}
        if control is not None:
            assert control.name in by_name, "the control page is not listed: nothing is proved"
        found = by_name.get(target.name)
        listed_to_them = found is not None and (found.may_edit or not editable)
        return listed if listed_to_them else FILTERED_OUT

    return await outcome(listing)


@case("M-ART-044")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    departed = await _midrun(w, "P-REMOVED-MIDRUN")
    page = await _page(w, departed, PRIVATE, agent_id=agent.id)
    await w.remove("P-REMOVED-MIDRUN")
    return await _run_listing(w, "P-REMOVED-MIDRUN", page, agent.id)


@case("M-ART-045")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    departed = await _midrun(w, "P-REMOVED-MIDRUN")
    control = await _page(w, departed, PRIVATE, agent_id=agent.id)
    other = await _page(w, "P-OWNER", ORG, agent_id=agent.id)
    await w.remove("P-REMOVED-MIDRUN")
    return await _run_listing(
        w, "P-REMOVED-MIDRUN", other, agent.id, control=control, editable=False
    )


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_artifacts_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in artifacts.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
