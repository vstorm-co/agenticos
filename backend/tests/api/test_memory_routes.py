"""The self-service memory surface, wired (#1594).

What the service decides is in `tests/test_memory_self_service.py`. What is here
is the wiring: which path, which caller the service is handed, and that a refusal
reaches the browser as a refusal.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.memory import (
    MemoryClaimDetail,
    MemoryClaimList,
    MemoryClaimRead,
    MemoryErasureResult,
    MemoryInboxRuleRead,
    MemoryNoteList,
    MemoryNoteRead,
    MemoryObjectBackfillRead,
    MemoryObjectMergePage,
    MemoryObjectMergeRead,
    MemoryObjectRead,
    SharedMemoryNoteRead,
)
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = [pytest.mark.anyio, pytest.mark.security]

ROOT = f"{settings.API_V1_STR}/memory"
PERSON = uuid4()
ORG = uuid4()
NOTE = uuid4()

_NOTE = MemoryNoteRead(
    id=NOTE,
    agent_id=uuid4(),
    agent_name="Support",
    name="prefs",
    content="Prefers short answers",
    format="md",
    kind="note",
)
_PAGE = MemoryNoteList(items=[_NOTE], total=1)


@asynccontextmanager
async def _client(
    *, app_admin: bool = False, role: OrgRoleName = OrgRoleName.VIEWER
) -> AsyncIterator[AsyncClient]:
    ctx = Principal(
        user_id=PERSON,
        organization_id=ORG,
        active_member_role=role,
        account_is_app_admin=app_admin,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_db_session] = lambda: MagicMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


async def test_a_member_reads_their_own_store() -> None:
    """No permission to ask for: the answer is the same for a Viewer and an Owner."""
    with patch("app.services.memory.MemoryService.mine", new=AsyncMock(return_value=_PAGE)):
        async with _client() as client:
            response = await client.get(f"{ROOT}/mine")

    assert response.status_code == 200
    body = response.json()
    assert body["items"][0]["agent_name"] == "Support"


async def test_the_window_the_caller_asked_for_reaches_the_service() -> None:
    mine = AsyncMock(return_value=_PAGE)
    with patch("app.services.memory.MemoryService.mine", mine):
        async with _client() as client:
            await client.get(f"{ROOT}/mine?skip=40&limit=20")

    assert (mine.await_args.kwargs["skip"], mine.await_args.kwargs["limit"]) == (40, 20)


async def test_suppressing_a_note_goes_through_as_inactive() -> None:
    set_active = AsyncMock(return_value=_NOTE)
    with patch("app.services.memory.MemoryService.set_active", set_active):
        async with _client() as client:
            response = await client.patch(f"{ROOT}/mine/{NOTE}", json={"active": False})

    assert response.status_code == 200
    assert set_active.await_args.kwargs["active"] is False


async def test_deleting_a_note_answers_no_content() -> None:
    with patch("app.services.memory.MemoryService.delete_note", new=AsyncMock()):
        async with _client() as client:
            response = await client.delete(f"{ROOT}/mine/{NOTE}")

    assert response.status_code == 204


async def test_an_app_admin_names_the_tenant_and_the_reason() -> None:
    """The tenant is a parameter rather than whichever the admin had selected: a
    read that used the active organization silently is one nobody could audit."""
    for_person = AsyncMock(return_value=_PAGE)
    with patch("app.services.memory.MemoryService.for_person", for_person):
        async with _client(app_admin=True) as client:
            response = await client.get(
                f"{ROOT}/person/{PERSON}?organization_id={ORG}&reason=DSAR+41"
            )

    assert response.status_code == 200
    assert for_person.await_args.kwargs["reason"] == "DSAR 41"
    assert for_person.await_args.args[1] == ORG


async def test_an_organization_role_is_refused_rather_than_500() -> None:
    with patch(
        "app.services.memory.MemoryService.for_person",
        new=AsyncMock(side_effect=AuthorizationError(message="nope")),
    ):
        async with _client() as client:
            response = await client.get(f"{ROOT}/person/{PERSON}?organization_id={ORG}")

    assert response.status_code == 403


async def test_forgetting_a_person_answers_what_was_removed() -> None:
    """Not 204: a caller has to be able to say how much was actually erased."""
    result = MemoryErasureResult(notes_deleted=3)
    with patch(
        "app.services.memory.MemoryService.forget_person", new=AsyncMock(return_value=result)
    ):
        async with _client() as client:
            response = await client.delete(f"{ROOT}/person/{PERSON}")

    assert response.status_code == 200
    assert response.json() == {"notes_deleted": 3, "claims_deleted": 0}


async def test_clearing_one_agents_store_names_the_agent_in_the_query() -> None:
    """A memory store nobody can clear is a liability (#788)."""
    agent_id = uuid4()
    clear = AsyncMock(return_value=MemoryErasureResult(notes_deleted=2))
    with patch("app.services.memory.MemoryService.clear_agent", clear):
        async with _client() as client:
            response = await client.delete(f"{ROOT}?agent_id={agent_id}")

    assert response.status_code == 200
    assert clear.await_args.args[1] == agent_id

_CLAIM_ID = uuid4()
_CLAIM = {
    "id": _CLAIM_ID,
    "statement": "Prefers short answers",
    "kind": "preference",
    "origin": "agent",
    "status": "current",
    "observed_at": "2026-11-01T10:00:00Z",
}


async def test_a_person_lists_their_claims_and_may_ask_for_the_history() -> None:
    listed = AsyncMock(return_value=MemoryClaimList(items=[MemoryClaimRead(**_CLAIM)], total=1))
    with patch("app.services.memory.MemoryService.my_claims", new=listed):
        async with _client() as client:
            response = await client.get(f"{ROOT}/claims/mine?history=true&limit=10")

    assert response.status_code == 200
    assert response.json()["items"][0]["statement"] == "Prefers short answers"
    assert listed.await_args.kwargs == {
        "skip": 0,
        "limit": 10,
        "history": True,
        "q": "",
        "kind": None,
        "scope": None,
    }


async def test_a_claim_is_read_with_its_ancestry() -> None:
    detail = MemoryClaimDetail(**_CLAIM, withheld=2)
    with patch(
        "app.services.memory.MemoryService.claim_detail", new=AsyncMock(return_value=detail)
    ):
        async with _client() as client:
            response = await client.get(f"{ROOT}/claims/mine/{_CLAIM_ID}")

    assert response.status_code == 200 and response.json()["withheld"] == 2


async def test_a_correction_and_a_retraction_reach_the_service_as_the_caller() -> None:
    corrected = AsyncMock(return_value=MemoryClaimRead(**_CLAIM))
    retracted = AsyncMock(return_value=MemoryClaimRead(**_CLAIM))
    with (
        patch("app.services.memory.MemoryService.correct_claim", new=corrected),
        patch("app.services.memory.MemoryService.retract_claim", new=retracted),
    ):
        async with _client() as client:
            fixed = await client.post(
                f"{ROOT}/claims/mine/{_CLAIM_ID}/correct",
                json={"statement": "Prefers long answers"},
            )
            gone = await client.post(f"{ROOT}/claims/mine/{_CLAIM_ID}/retract")
            empty = await client.post(
                f"{ROOT}/claims/mine/{_CLAIM_ID}/correct", json={"statement": ""}
            )

    assert fixed.status_code == 200 and gone.status_code == 200 and empty.status_code == 422
    assert corrected.await_args.args[1] == _CLAIM_ID
    assert corrected.await_args.args[2].statement == "Prefers long answers"
    assert retracted.await_args.args[1] == _CLAIM_ID


async def test_browser_filters_reach_the_owned_memory_service() -> None:
    listed = AsyncMock(return_value=MemoryClaimList(items=[], total=0))
    with patch("app.services.memory.MemoryService.my_claims", new=listed):
        async with _client() as client:
            response = await client.get(
                f"{ROOT}/claims/mine?q=invoice&kind=decision&scope=agent&skip=100"
            )
    assert response.status_code == 200
    assert listed.await_args.kwargs == {
        "skip": 100,
        "limit": 50,
        "history": False,
        "q": "invoice",
        "kind": "decision",
        "scope": "agent",
    }


@pytest.mark.parametrize("query", ["kind=unknown", "scope=organization", "q=" + "x" * 201])
async def test_browser_filter_contract_refuses_invalid_input(query: str) -> None:
    listed = AsyncMock(return_value=MemoryClaimList(items=[], total=0))
    with patch("app.services.memory.MemoryService.my_claims", new=listed):
        async with _client() as client:
            response = await client.get(f"{ROOT}/claims/mine?{query}")
    assert response.status_code == 422
    listed.assert_not_awaited()


async def test_only_the_reviewed_personal_decision_fields_leave_memory():
    from datetime import UTC, datetime

    from app.schemas.dataset import DatasetCaseRead

    dataset_id = uuid4()
    prepared = AsyncMock(
        return_value=DatasetCaseRead(
            id=uuid4(),
            case_id=uuid4(),
            source="manual",
            input="A delayed shipment",
            reference_answer="Ask for a confirmed date",
            tags=["decision-episode"],
            created_at=datetime.now(UTC),
        )
    )
    review = {
        "dataset_id": str(dataset_id),
        "input": "A delayed shipment",
        "reference_answer": "Ask for a confirmed date",
    }
    with patch("app.services.memory.MemoryService.improve_case", new=prepared):
        async with _client() as client:
            response = await client.post(
                f"{ROOT}/claims/mine/{_CLAIM_ID}/improve-case", json={"confirmed": True, **review}
            )
            unconfirmed = await client.post(
                f"{ROOT}/claims/mine/{_CLAIM_ID}/improve-case", json={"confirmed": False, **review}
            )
            nowhere = await client.post(
                f"{ROOT}/claims/mine/{_CLAIM_ID}/improve-case",
                json={
                    "confirmed": True,
                    "input": "A delayed shipment",
                    "reference_answer": "Ask for a confirmed date",
                },
            )
    assert response.status_code == 201
    assert response.json()["reference_answer"] == "Ask for a confirmed date"
    assert unconfirmed.status_code == 422
    assert nowhere.status_code == 422
    assert prepared.await_args.args[2].dataset_id == dataset_id
    assert prepared.await_args.args[0].user_id == PERSON
    assert prepared.await_args.args[1] == _CLAIM_ID
    prepared.assert_awaited_once()


async def test_personal_note_correction_keeps_revision_and_content() -> None:
    edit = AsyncMock(return_value=_NOTE)
    with patch("app.services.memory.MemoryService.edit_note", edit):
        async with _client() as client:
            response = await client.patch(
                f"{ROOT}/mine/{NOTE}/content",
                json={"content": "Corrected", "expected_updated_at": None},
            )
    assert response.status_code == 200
    assert edit.await_args.args[2].content == "Corrected"
    assert edit.await_args.args[2].expected_updated_at is None


async def test_company_library_object_routes_validate_dates_before_reading() -> None:
    from app.schemas.memory import MemoryObjectPage, MemoryObjectRead, MemoryObjectTimeline

    object_id = uuid4()
    project = MemoryObjectRead(id=object_id, kind="project", name="XYZ")
    listed = AsyncMock(return_value=MemoryObjectPage(items=[project]))
    timeline = AsyncMock(return_value=MemoryObjectTimeline(object=project, items=[]))
    with (
        patch("app.services.memory.MemoryService.objects", new=listed),
        patch("app.services.memory.MemoryService.object_timeline", new=timeline),
    ):
        async with _client() as client:
            page = await client.get(f"{ROOT}/objects?library=organization&kind=project")
            historical = await client.get(
                f"{ROOT}/objects/{object_id}?as_of=2020-01-01T00%3A00%3A00Z"
            )
            refused = await client.get(f"{ROOT}/objects/{object_id}?as_of=2020-01-01")
    assert page.status_code == historical.status_code == 200
    assert refused.status_code == 422
    assert listed.await_args.kwargs["library"] == "organization"
    timeline.assert_awaited_once()
    assert timeline.await_args.kwargs["object_id"] == object_id


async def test_shared_claim_and_note_routes_require_confirmation_on_writes() -> None:
    from app.schemas.memory import SharedMemoryNotePage, SharedMemoryNoteRead

    note = SharedMemoryNoteRead(id=NOTE, name="XYZ", content="Reviewed note")
    claims = MemoryClaimList(items=[MemoryClaimRead(**_CLAIM)], total=1)
    with (
        patch(
            "app.services.memory.MemoryService.shared_claims", new=AsyncMock(return_value=claims)
        ),
        patch(
            "app.services.memory.MemoryService.shared_claim_detail",
            new=AsyncMock(return_value=MemoryClaimDetail(**_CLAIM)),
        ),
        patch(
            "app.services.memory.MemoryService.shared_notes",
            new=AsyncMock(return_value=SharedMemoryNotePage(items=[note])),
        ),
        patch(
            "app.services.memory.MemoryService.publish_claim",
            new=AsyncMock(return_value=claims.items[0]),
        ) as share,
        patch(
            "app.services.memory.MemoryService.publish_note", new=AsyncMock(return_value=note)
        ) as share_note,
    ):
        async with _client() as client:
            assert (await client.get(f"{ROOT}/claims/shared")).status_code == 200
            assert (await client.get(f"{ROOT}/claims/shared/{_CLAIM_ID}")).status_code == 200
            assert (await client.get(f"{ROOT}/notes/shared")).status_code == 200
            assert (
                await client.post(
                    f"{ROOT}/claims/mine/{_CLAIM_ID}/share", json={"confirmed": False}
                )
            ).status_code == 422
            assert (
                await client.post(f"{ROOT}/claims/mine/{_CLAIM_ID}/share", json={"confirmed": True})
            ).status_code == 200
            assert (
                await client.post(
                    f"{ROOT}/mine/{NOTE}/share",
                    json={"confirmed": True, "expected_updated_at": None},
                )
            ).status_code == 200
    share.assert_awaited_once()
    share_note.assert_awaited_once()


async def test_shared_memory_conflict_route_forwards_reviewed_ids() -> None:
    claim = MemoryClaimRead(**_CLAIM)
    with patch(
        "app.services.memory.MemoryService.resolve_shared_conflict",
        new=AsyncMock(return_value=claim),
    ) as resolve:
        async with _client() as client:
            url = f"{ROOT}/claims/shared/{_CLAIM_ID}/resolve"
            assert (await client.post(url, json={"candidate_ids": []})).status_code == 422
            response = await client.post(url, json={"candidate_ids": [str(_CLAIM_ID), str(NOTE)]})
            assert response.status_code == 200
            assert response.json()["id"] == str(_CLAIM_ID)
    resolve.assert_awaited_once()
    assert resolve.await_args.args[2].candidate_ids == [_CLAIM_ID, NOTE]


async def test_manual_memory_routes_forward_the_correct_audience() -> None:
    claim = MemoryClaimRead(**_CLAIM)
    shared = SharedMemoryNoteRead(id=NOTE, name="Handoff", content="Original")
    create_claim = AsyncMock(return_value=claim)
    correct_claim = AsyncMock(return_value=claim)
    create_note = AsyncMock(return_value=_NOTE)
    create_shared = AsyncMock(return_value=shared)
    edit_shared = AsyncMock(return_value=shared)
    prefix = "app.services.memory.MemoryService."
    async with _client() as viewer:
        assert (
            await viewer.post(f"{ROOT}/claims/shared", json={"statement": "A fact"})
        ).status_code == 403
        assert (
            await viewer.post(f"{ROOT}/notes/shared", json={"name": "Handoff", "content": "Note"})
        ).status_code == 403
    with (
        patch(prefix + "create_claim", create_claim),
        patch(prefix + "correct_claim", correct_claim),
        patch(prefix + "create_note", create_note),
        patch(prefix + "create_shared_note", create_shared),
        patch(prefix + "edit_shared_note", edit_shared),
    ):
        async with _client() as viewer:
            assert (
                await viewer.post(f"{ROOT}/claims/mine", json={"statement": "A preference"})
            ).status_code == 201
            assert (
                await viewer.post(
                    f"{ROOT}/mine",
                    json={"name": "Note", "content": "Text", "agent_id": str(_NOTE.agent_id)},
                )
            ).status_code == 201
        async with _client(role=OrgRoleName.OWNER) as owner:
            assert (
                await owner.post(f"{ROOT}/claims/shared", json={"statement": "A fact"})
            ).status_code == 201
            assert (
                await owner.post(
                    f"{ROOT}/notes/shared", json={"name": "Handoff", "content": "Note"}
                )
            ).status_code == 201
            assert (
                await owner.post(
                    f"{ROOT}/claims/shared/{_CLAIM_ID}/correct", json={"statement": "New"}
                )
            ).status_code == 200
            assert (
                await owner.patch(
                    f"{ROOT}/notes/shared/{NOTE}",
                    json={"content": "Updated", "expected_updated_at": None},
                )
            ).status_code == 200
    assert [call.kwargs["library"] for call in create_claim.await_args_list] == [
        "personal",
        "organization",
    ]
    assert correct_claim.await_args.kwargs["library"] == "organization"
    assert edit_shared.await_args.args[1] == NOTE
    create_note.assert_awaited_once()
    create_shared.assert_awaited_once()


async def test_note_maintenance_and_history_use_the_same_private_note_routes() -> None:
    from app.schemas.memory import MemoryNoteRevisionList

    revision = uuid4()
    consent = AsyncMock(return_value=_NOTE.model_copy(update={"auto_update": True}))
    history = AsyncMock(return_value=MemoryNoteRevisionList(items=[], total=0))
    restore = AsyncMock(return_value=_NOTE)
    with (
        patch("app.services.memory.MemoryService.set_note_auto_update", consent),
        patch("app.services.memory.MemoryService.note_revisions", history),
        patch("app.services.memory.MemoryService.restore_note_revision", restore),
    ):
        async with _client() as client:
            enabled = await client.patch(
                f"{ROOT}/mine/{NOTE}/auto-update",
                json={"enabled": True, "expected_updated_at": None},
            )
            page = await client.get(f"{ROOT}/mine/{NOTE}/revisions?skip=5")
            restored = await client.post(
                f"{ROOT}/mine/{NOTE}/revisions/{revision}/restore",
                json={"expected_updated_at": None},
            )
    assert enabled.status_code == 200 and enabled.json()["auto_update"]
    assert page.json() == {"items": [], "total": 0}
    assert history.await_args.kwargs == {"skip": 5, "limit": 5}
    assert restored.status_code == 200
    assert restore.await_args.args[1:3] == (NOTE, revision)


async def test_a_notes_scan_is_read_from_the_callers_own_note() -> None:
    from app.core.exceptions import NotFoundError
    from app.schemas.artifact_scan import ArtifactFindingRead, ArtifactScanRead

    found = ArtifactScanRead(
        findings=[
            ArtifactFindingRead(
                location="content", threat="html_comment", pattern="html_comment", excerpt="<!--"
            )
        ]
    )
    scan = AsyncMock(
        side_effect=[found, NotFoundError(message="Memory note not found", details={})]
    )
    with patch("app.services.memory.MemoryService.note_scan", scan):
        async with _client() as client:
            mine = await client.get(f"{ROOT}/mine/{NOTE}/scan")
            theirs = await client.get(f"{ROOT}/mine/{uuid4()}/scan")
    assert mine.status_code == 200
    assert mine.json()["findings"][0]["location"] == "content"
    assert scan.await_args_list[0].args[1] == NOTE
    assert theirs.status_code == 404


async def test_memory_object_aliases_wire_review_and_undo() -> None:
    primary, alias_id, merge_id = uuid4(), uuid4(), uuid4()
    merge = MemoryObjectMergeRead(
        id=merge_id,
        source=MemoryObjectRead(id=alias_id, kind="company", name="Atlas"),
        target_id=primary,
        merged_at=datetime.now(UTC),
    )
    with (
        patch(
            "app.services.memory.MemoryService.object_merges",
            new=AsyncMock(
                return_value=MemoryObjectMergePage(items=[merge]),
            ),
        ),
        patch(
            "app.services.memory.MemoryService.merge_objects", new=AsyncMock(return_value=merge)
        ) as write,
        patch("app.services.memory.MemoryService.undo_object_merge", new=AsyncMock()) as undo,
    ):
        async with _client() as client:
            path = f"{ROOT}/objects/{primary}/merges"
            unconfirmed = await client.post(path, json={"source_id": str(alias_id)})
            created = await client.post(
                f"{path}?library=organization",
                json={
                    "source_id": str(alias_id),
                    "confirmed": True,
                },
            )
            listed = await client.get(path)
            removed = await client.delete(f"{path}/{merge_id}?library=organization")

    assert (
        unconfirmed.status_code,
        created.status_code,
        listed.status_code,
        removed.status_code,
    ) == (422, 201, 200, 204)
    assert created.json()["id"] == str(merge_id)
    assert listed.json()["items"][0]["source"]["id"] == str(alias_id)
    assert write.await_args is not None and write.await_args.kwargs["target_id"] == primary
    assert undo.await_args is not None and undo.await_args.kwargs["merge_id"] == merge_id


async def test_memory_operations_require_owner_and_expose_typed_progress() -> None:
    async with _client() as client:
        assert (await client.get(f"{ROOT}/inbox-rule")).status_code == 403
        assert (await client.get(f"{ROOT}/object-backfill")).status_code == 403

    rule = MemoryInboxRuleRead(
        version=1,
        mode="shadow",
        sources=["webhook"],
        recipient_ids=[PERSON],
        include_review=True,
    )
    summary = MemoryObjectBackfillRead(
        cutoff=datetime.now(UTC),
        scanned=200,
        linked=5,
        completed_at=None,
    )
    with (
        patch("app.services.memory.MemoryService.inbox_rule", new=AsyncMock(return_value=rule)),
        patch(
            "app.services.memory.MemoryService.update_inbox_rule", new=AsyncMock(return_value=rule)
        ),
        patch(
            "app.services.memory.MemoryService.inbox_decision_counts",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "app.services.memory.MemoryService.object_backfill_status",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.services.memory.MemoryService.run_object_backfill",
            new=AsyncMock(return_value=summary),
        ),
        patch(
            "app.services.memory.MemoryService.advance_object_backfill",
            new=AsyncMock(return_value=summary),
        ),
    ):
        async with _client() as client:
            assert (await client.get(f"{ROOT}/inbox-rule")).json()["mode"] == "shadow"
            saved = await client.put(
                f"{ROOT}/inbox-rule",
                json={
                    "expected_version": 0,
                    "mode": "shadow",
                    "sources": ["webhook"],
                    "recipient_ids": [str(PERSON)],
                    "include_review": True,
                },
            )
            assert saved.status_code == 200 and saved.json()["version"] == 1
            assert (await client.get(f"{ROOT}/inbox-rule/decisions?version=1")).json() == []
            assert (await client.get(f"{ROOT}/object-backfill")).json() is None
            scheduled = await client.post(f"{ROOT}/object-backfill/run", json={"restart": False})
            assert scheduled.status_code == 202 and scheduled.json()["scanned"] == 200
            advanced = await client.post(f"{ROOT}/object-backfill/advance", json={"limit": 200})
            assert advanced.status_code == 200 and advanced.json()["linked"] == 5
            assert (
                await client.post(f"{ROOT}/object-backfill/advance", json={"limit": 201})
            ).status_code == 422


async def test_memory_policy_routes_expose_owner_configuration_and_model_counts() -> None:
    path = "app.services.memory.MemoryService"
    async with _client() as client:
        assert (await client.get(f"{ROOT}/source-authorities")).status_code == 403
        assert (await client.get(f"{ROOT}/inbox-rule/shadow-model?version=1")).status_code == 403
    authority = {"object_kind": "company", "subject": "headcount", "workflow_id": None}
    count = {"baseline_notify": True, "recommendation": "digest", "count": 2}
    with (
        patch(f"{path}.source_authorities", new=AsyncMock(return_value=[authority])),
        patch(f"{path}.update_source_authority", new=AsyncMock(return_value=authority)),
        patch(f"{path}.inbox_shadow_counts", new=AsyncMock(return_value=[count])),
    ):
        async with _client() as client:
            assert (await client.get(f"{ROOT}/source-authorities")).json() == [authority]
            assert (
                await client.put(f"{ROOT}/source-authorities", json=authority)
            ).json() == authority
            assert (await client.get(f"{ROOT}/inbox-rule/shadow-model?version=1")).json() == [count]


@pytest.mark.security
async def test_memory_writes_share_one_rate_per_member(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each write keeps a revision and an audit entry, and a shared note takes 100,000
    characters, so one script must not grow the database without end (#3959 review)."""
    from app.services import rate_limit

    monkeypatch.setattr(rate_limit, "MEMORY_WRITES_PER_MINUTE", 2)
    create_note = AsyncMock(return_value=_NOTE)
    create_shared = AsyncMock(
        return_value=SharedMemoryNoteRead(id=NOTE, name="Handoff", content="Note")
    )
    prefix = "app.services.memory.MemoryService."
    note = {"name": "Note", "content": "Text", "agent_id": str(_NOTE.agent_id)}
    with (
        patch(prefix + "create_note", create_note),
        patch(prefix + "create_shared_note", create_shared),
    ):
        async with _client(role=OrgRoleName.OWNER) as owner:
            first = await owner.post(f"{ROOT}/mine", json=note)
            second = await owner.post(
                f"{ROOT}/notes/shared", json={"name": "Handoff", "content": "Note"}
            )
            third = await owner.post(f"{ROOT}/mine", json=note)

    assert (first.status_code, second.status_code, third.status_code) == (201, 201, 429)
    assert third.json()["error"]["message"] == (
        "Too many memory changes in the last minute. Wait and try again."
    )
    assert create_note.await_count == 1


@pytest.mark.security
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/source-authorities"),
        ("PUT", "/inbox-rule"),
        ("POST", "/objects/{object_id}/merges"),
        ("DELETE", "/objects/{object_id}/merges/{merge_id}"),
        ("PATCH", "/mine/{file_id}/auto-update"),
        ("POST", "/claims/shared/{claim_id}/resolve"),
    ],
)


def test_memory_changes_that_keep_history_count_against_the_write_rate(
    method: str, path: str
) -> None:
    """Each keeps an audit entry or a merge, so each meets the members' write rate
    (#3959 review)."""
    from fastapi.routing import APIRoute

    from app.api.routes.v1.memory import router

    (route,) = [
        route
        for route in router.routes
        if isinstance(route, APIRoute) and route.path == path and method in route.methods
    ]
    assert deps.limit_memory_write in [
        dependency.call for dependency in route.dependant.dependencies
    ]
