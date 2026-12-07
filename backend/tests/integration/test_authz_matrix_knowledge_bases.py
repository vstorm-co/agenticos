"""The knowledge bases characterization matrix, `docs/plans/authz/m0/matrices/knowledge_bases.yaml`.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module only builds the knowledge
base rows a case needs on top of the shared world and asks one public entry
point, and `authz_matrix.check` compares what happened with the YAML.
A case pinned `suspicious` asserts today's behaviour as well: the finding it
names is what is expected to change it, in a separate PR, together with the case.

No case reaches an embedding provider or ingests anything. A write is asked as
far as `KnowledgeBaseService.get_for_write`, which every route that renames,
deletes, uploads into or wires a source to a base resolves through, or
`CollectionAccessService.writable` for the `/rag` routes by name. The HTTP
writes are a rename (`PATCH /kb/{id}` with a name only), which embeds nothing,
or a `/rag` route the role gate refuses before its handler runs.
"""

import uuid
from collections.abc import Callable
from typing import Literal
from uuid import UUID

import pytest

from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.resource_grant import GrantLevel, Visibility
from app.schemas.knowledge_base import KnowledgeBaseCreate
from app.services.collection_access import CollectionAccessService
from app.services.knowledge_base import KnowledgeBaseService
from tests.integration import authz_matrix
from tests.integration.authz_world import FILTERED_OUT, SEATS, Outcome, World, outcome

pytestmark = [pytest.mark.anyio, pytest.mark.security]

COLLECTION = "collection"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG

MATRIX = authz_matrix.load("knowledge_bases")
SETUPS, case = authz_matrix.registry()


async def _base(
    w: World,
    scope: KBScope,
    *,
    owner: str | None = None,
    visibility: Visibility | None = None,
    org: Literal["A", "B"] | None = None,
) -> KnowledgeBase:
    """A knowledge base row as `KnowledgeBaseService.create` leaves one.

    The owner and organization follow `create`: a personal or org base belongs to
    its creator in the organization they created it in (the owner's own unless
    `org` names another), an app base to nobody and no organization. Visibility
    is an org base's alone.
    """
    organization_id = None
    if scope is not KBScope.APP:
        assert owner is not None
        seat_org = org or SEATS[owner].org
        assert seat_org is not None
        organization_id = w.org(seat_org).id
    row = KnowledgeBase(
        id=uuid.uuid4(),
        name=f"Docs {uuid.uuid4().hex[:6]}",
        scope=scope.value,
        collection_name=f"kb_{uuid.uuid4().hex[:12]}",
        embedding_model="text-embedding-3-small",
        embedding_dim=1536,
        visibility=(visibility or PRIVATE).value if scope is KBScope.ORG else None,
        owner_user_id=w.users[owner].id if owner is not None else None,
        organization_id=organization_id,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _personal(w: World, owner: str, *, org: Literal["A", "B"] | None = None) -> KnowledgeBase:
    return await _base(w, KBScope.PERSONAL, owner=owner, org=org)


async def _org(w: World, owner: str, visibility: Visibility) -> KnowledgeBase:
    return await _base(w, KBScope.ORG, owner=owner, visibility=visibility)


async def _app(w: World) -> KnowledgeBase:
    return await _base(w, KBScope.APP)


async def _read(w: World, principal: str, kb_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: KnowledgeBaseService(w.db).get(kb_id, ctx=ctx))


async def _write(w: World, principal: str, kb_id: UUID) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: KnowledgeBaseService(w.db).get_for_write(kb_id, ctx=ctx))


async def _write_by_name(w: World, principal: str, name: str) -> Outcome:
    ctx = await w.ctx(principal)
    return await outcome(lambda: CollectionAccessService(w.db).writable(ctx, name))


async def _listed(w: World, principal: str, kb_id: UUID) -> Outcome:
    """Whether the listing shows `kb_id`, against a control it must show.

    The control is a personal base of `principal`'s own, so a listing that
    answered with nothing at all cannot pass as having filtered the row out.
    """
    control = await _personal(w, principal)
    ctx = await w.ctx(principal)

    async def listing() -> object:
        items = await KnowledgeBaseService(w.db).list_accessible(ctx)
        listed = {item.id for item in items}
        assert control.id in listed, "the listing left out its control row"
        return items if kb_id in listed else FILTERED_OUT

    return await outcome(listing)


async def _rename(w: World, principal: str, kb_id: UUID) -> Outcome:
    return await outcome(
        lambda: w.call(principal, "PATCH", f"/kb/{kb_id}", json={"name": "Renamed"})
    )


async def _get(w: World, principal: str, kb_id: UUID) -> Outcome:
    return await outcome(lambda: w.call(principal, "GET", f"/kb/{kb_id}"))


@case("M-KB-001")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-002")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-003")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _read(w, "P-OWNER", kb.id)


@case("M-KB-004")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _write(w, "P-OWNER", kb.id)


@case("M-KB-005")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _listed(w, "P-OWNER", kb.id)


@case("M-KB-006")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _write(w, "P-APP-ADMIN-MEMBER", kb.id)


@case("M-KB-007")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-OWNER")
    await w.grant(COLLECTION, kb.id, "P-MEMBER", GrantLevel.EDIT)
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-008")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _get(w, "P-KEY-READONLY", kb.id)


@case("M-KB-009")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _rename(w, "P-KEY-READONLY", kb.id)


@case("M-KB-010")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER")
    return await _rename(w, "P-KEY-FULL", kb.id)


@case("M-KB-011")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER", org="B")
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-012")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-MEMBER", org="B")
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-013")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-014")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _read(w, "P-MEMBER", kb.id)


@case("M-KB-015")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _listed(w, "P-MEMBER", kb.id)


@case("M-KB-016")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-017")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-MEMBER", PRIVATE)
    return await _write(w, "P-MEMBER", kb.id)


@case("M-KB-018")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _write(w, "P-BUILDER", kb.id)


@case("M-KB-019")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _write(w, "P-BUILDER", kb.id)


@case("M-KB-020")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _write(w, "P-OPERATOR", kb.id)


@case("M-KB-021")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-MEMBER", PRIVATE)
    return await _write(w, "P-ADMIN", kb.id)


@case("M-KB-022")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.READ)
    return await _listed(w, "P-VIEWER", kb.id)


@case("M-KB-023")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.READ)
    return await _write(w, "P-VIEWER", kb.id)


@case("M-KB-024")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.EDIT)
    return await _write(w, "P-VIEWER", kb.id)


@case("M-KB-025")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.group_grant(COLLECTION, kb.id, ["P-VIEWER"], GrantLevel.EDIT)
    return await _write(w, "P-VIEWER", kb.id)


@case("M-KB-026")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.EDIT)
    return await _write_by_name(w, "P-VIEWER", kb.collection_name)


@case("M-KB-027")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-VIEWER", GrantLevel.EDIT)
    path = f"/rag/collections/{kb.collection_name}/documents/{uuid.uuid4()}"
    return await outcome(lambda: w.call("P-VIEWER", "DELETE", path))


@case("M-KB-028")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    return await _write(w, "P-APP-ADMIN-MEMBER", kb.id)


@case("M-KB-029")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-MEMBER", PRIVATE)
    return await _rename(w, "P-KEY-READONLY", kb.id)


@case("M-KB-030")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", PRIVATE)
    await w.grant(COLLECTION, kb.id, "P-KEY-READONLY", GrantLevel.EDIT)
    return await _rename(w, "P-KEY-READONLY", kb.id)


@case("M-KB-031")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _read(w, "P-OTHER-ORG-OWNER", kb.id)


@case("M-KB-032")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _get(w, "P-OTHER-ORG-OWNER", kb.id)


@case("M-KB-033")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _get(w, "P-NON-MEMBER", kb.id)


@case("M-KB-034")
async def _(w: World) -> Outcome:
    kb = await _org(w, "P-OWNER", ORG)
    return await _get(w, "P-APP-ADMIN-NON-MEMBER", kb.id)


@case("M-KB-035")
async def _(w: World) -> Outcome:
    kb = await _personal(w, "P-DEACTIVATED")
    return await _get(w, "P-DEACTIVATED", kb.id)


@case("M-KB-036")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _read(w, "P-OTHER-ORG-OWNER", kb.id)


@case("M-KB-037")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _write(w, "P-OWNER", kb.id)


@case("M-KB-038")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _write_by_name(w, "P-OWNER", kb.collection_name)


@case("M-KB-039")
async def _(w: World) -> Outcome:
    kb = await _app(w)
    return await _write(w, "P-APP-ADMIN-MEMBER", kb.id)


@case("M-KB-040")
async def _(w: World) -> Outcome:
    ctx = await w.ctx("P-OWNER")
    data = KnowledgeBaseCreate(name="Deployment handbook", scope="app")
    return await outcome(lambda: KnowledgeBaseService(w.db).create(data, ctx=ctx))


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_knowledge_bases_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in knowledge_bases.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
