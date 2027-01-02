"""A dataset grant does not grant access to the private conversations copied into it."""

import uuid
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update

from app.api import deps
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.permissions import OrgRoleName
from app.db.models.conversation import Conversation, Message
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.resource_grant import ResourceGrant
from app.db.models.user import User
from app.main import app
from app.schemas.dataset import (
    DatasetCaseContent,
    DatasetCaseCreate,
    DatasetCaseFromMessage,
    DatasetCaseUpdate,
    DatasetCreate,
)
from app.services.dataset import DatasetService, GeneratedCase
from tests.integration.test_datasets import _rated_down_turn
from tests.integration.test_eval_suites import (
    Model,
    _agent,
    _environment,
    _finish_runs,
    _member,
    _owner,
    _suite_data,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]
__all__ = ["_environment"]


@pytest.mark.parametrize("uncertain", [False, True])
async def test_case_text_is_masked_on_every_public_read_and_export_but_not_internal_execution(
    db,
    uncertain: bool,
) -> None:
    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="conversation privacy"))
    _, answer = await _rated_down_turn(db, owner)
    case = await service.add_from_message(
        owner, dataset.id, DatasetCaseFromMessage(message_id=answer.id, with_history=True)
    )
    await service.update_case(
        owner,
        dataset.id,
        case.case_id,
        DatasetCaseUpdate(checks=[{"type": "contains", "value": "30 days"}]),
    )
    if uncertain:
        revisions = (
            await db.scalars(select(DatasetCase).where(DatasetCase.dataset_id == dataset.id))
        ).all()
        for revision in revisions:
            revision.source = "synthetic"
            revision.source_run_id = revision.source_message_id = (
                revision.source_conversation_id
            ) = None
            revision.asked_by_user_id = revision.noted_by_user_id = None
            revision.history_author_ids = [None] * len(revision.history)
            revision.from_conversation = True
        await db.flush()
    version = (await service.read(owner, dataset.id)).latest_version
    db.add(
        ResourceGrant(
            organization_id=owner.organization_id,
            subject_user_id=viewer.user_id,
            resource_type="dataset",
            resource_id=dataset.id,
            level="edit",
        )
    )
    await db.flush()
    overrides = app.dependency_overrides.copy()
    ctx = viewer
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_redis] = lambda: AsyncMock()
    app.dependency_overrides[deps.get_dataset_service] = lambda: service
    path = f"{settings.API_V1_STR}/datasets/{dataset.id}"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for suffix in (
                "/cases",
                "/cases?version=1",
                f"/cases/{case.case_id}",
                f"/cases/{case.case_id}?version={version}",
                "/export?format=jsonl",
                "/export?format=csv",
            ):
                response = await client.get(path + suffix)
                assert response.status_code == 200, response.text
                assert case.input not in response.text
                assert case.counter_example not in response.text
            read = await service.read_case(viewer, dataset.id, case.case_id)
            assert read.masked and not read.history and not read.checks and read.note is None
            assert read.input == "Source unavailable or origin unverified"
            refused = await client.patch(
                f"{path}/cases/{case.case_id}", json={"input": "Overwrite hidden text"}
            )
            assert refused.status_code == 403
            # Metadata edits cannot become a back door to the full revision in their response.
            metadata = await client.patch(f"{path}/cases/{case.case_id}", json={"tags": ["refund"]})
            assert metadata.status_code == 200 and metadata.json()["masked"]
            assert case.input not in metadata.text
            for reader in (owner, replace(owner, active_member_role=OrgRoleName.VIEWER)):
                ctx = reader
                visible = await client.get(f"{path}/cases/{case.case_id}")
                assert visible.status_code == 200
                protected = uncertain and reader.active_member_role == OrgRoleName.VIEWER
                assert visible.json()["masked"] is protected
                assert visible.json()["input"] == (
                    "Source unavailable or origin unverified" if protected else case.input
                )
            ctx = await _owner(db)
            assert (await client.get(f"{path}/cases/{case.case_id}")).status_code == 404
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)

    # An eval still reads the question, history and expected answer from the stored row.
    from app.services.eval_suite import EvalSuiteService

    agent, _ = await _agent(db, owner)
    suites = EvalSuiteService(db)
    stored_dataset = await db.get(Dataset, dataset.id)
    assert stored_dataset is not None
    suite = await suites.create(owner, agent.id, _suite_data(stored_dataset))
    await suites.run_now(owner, agent.id, suite.id)
    prompts: list[str] = []
    await _finish_runs(db, Model(db, answer=lambda prompt: prompts.append(prompt) or "30 days"))
    assert any(case.input in prompt for prompt in prompts)
    stored = (
        await db.scalars(
            select(DatasetCase).where(
                DatasetCase.case_id == case.case_id, DatasetCase.removed_in.is_(None)
            )
        )
    ).one()
    assert stored.input == case.input
    assert stored.from_conversation
    if uncertain:
        assert stored.source == "synthetic" and stored.source_conversation_id is None


async def test_private_source_warning_names_somebody_else_but_not_the_conversation_owner(
    db,
) -> None:
    owner = await _owner(db)
    curator = await _member(db, owner, OrgRoleName.OWNER)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    person = await db.get(User, owner.user_id)
    assert person is not None
    person.full_name = "Pat"
    _, answer = await _rated_down_turn(db, owner)
    service = DatasetService(db)
    own = await service.source_privacy(owner, answer.id)
    other = await service.source_privacy(curator, answer.id)
    assert not own.private_to_other
    assert other.private_to_other and other.owner_name == "Pat"
    with pytest.raises(NotFoundError):
        await service.source_privacy(viewer, answer.id)


async def _held(db, dataset_id) -> list[DatasetCase]:
    return list(
        await db.scalars(
            select(DatasetCase)
            .where(DatasetCase.dataset_id == dataset_id, DatasetCase.removed_in.is_(None))
            .order_by(DatasetCase.position)
            .execution_options(populate_existing=True)
        )
    )


async def test_a_source_check_without_a_person_or_for_an_unknown_message_finds_nothing(
    db,
) -> None:
    owner = await _owner(db)
    _, answer = await _rated_down_turn(db, owner)
    service = DatasetService(db)

    with pytest.raises(NotFoundError, match="Message not found"):
        await service.source_privacy(owner, uuid.uuid4())
    with pytest.raises(NotFoundError, match="Message not found"):
        await service.source_privacy(replace(owner, user_id=None), answer.id)


async def test_a_source_check_answers_another_tenant_or_a_hidden_thread_as_an_unknown_id(
    db,
) -> None:
    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    stranger = await _owner(db)
    _, answer = await _rated_down_turn(db, owner)
    service = DatasetService(db)

    refusals = []
    for reader, message_id in (
        (owner, uuid.uuid4()),
        (stranger, answer.id),
        (viewer, answer.id),
    ):
        with pytest.raises(NotFoundError) as refused:
            await service.source_privacy(reader, message_id)
        refusals.append((refused.value.message, refused.value.details))

    assert refusals == [("Message not found", None)] * 3


@pytest.mark.parametrize("uncertain", [False, True])
async def test_a_masked_case_is_never_a_twin_of_a_guessed_question(db, uncertain: bool) -> None:
    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="twins", visibility="org"))
    _, answer = await _rated_down_turn(db, owner)
    case = await service.add_from_message(
        owner, dataset.id, DatasetCaseFromMessage(message_id=answer.id)
    )

    if uncertain:
        await db.execute(
            update(DatasetCase)
            .where(DatasetCase.case_id == case.case_id)
            .values(
                source="synthetic",
                source_conversation_id=None,
                source_message_id=None,
                source_run_id=None,
                asked_by_user_id=None,
                from_conversation=True,
            )
        )
    alone = await service.list_cases(viewer, dataset.id, same_input=case.input)
    typed = await service.add_case(
        owner, dataset.id, DatasetCaseCreate(input=case.input, reference_answer="Yes.")
    )

    for_owner = await service.list_cases(owner, dataset.id, same_input=case.input, limit=1)
    for_viewer = await service.list_cases(viewer, dataset.id, same_input=case.input, limit=1)

    assert (alone.total, alone.items) == (0, [])
    assert (for_owner.total, [item.case_id for item in for_owner.items]) == (2, [case.case_id])
    assert (for_viewer.total, [item.case_id for item in for_viewer.items]) == (1, [typed.case_id])


@pytest.mark.security
async def test_a_case_written_before_the_flag_is_masked_by_its_source(db) -> None:
    """A writer from before `from_conversation` leaves it unset on a copied or drafted case."""
    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="older", visibility="org"))
    _, answer = await _rated_down_turn(db, owner)
    await service.add_from_message(owner, dataset.id, DatasetCaseFromMessage(message_id=answer.id))
    drafted = GeneratedCase(
        content=DatasetCaseContent(input="Can I return a kettle?", reference_answer="Yes."),
        source_conversation_id=answer.conversation_id,
    )
    await service.add_generated(owner, await service.lock_for_edit(owner, dataset.id), [drafted])
    await db.execute(
        update(DatasetCase)
        .where(DatasetCase.dataset_id == dataset.id)
        .values(from_conversation=False)
    )

    reads = (await service.list_cases(viewer, dataset.id)).items

    assert [read.masked for read in reads] == [True, True]


@pytest.mark.security
@pytest.mark.parametrize("authorship", ["note", "history"])
async def test_an_edit_of_a_case_with_chat_authorship_stays_masked(db, authorship: str) -> None:
    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="noted", visibility="org"))
    case = await service.add_case(
        owner,
        dataset.id,
        DatasetCaseCreate(input="Can I return a kettle?", reference_answer="Yes."),
    )
    await db.execute(
        update(DatasetCase)
        .where(DatasetCase.dataset_id == dataset.id)
        .values(
            noted_by_user_id=owner.user_id if authorship == "note" else None,
            history_author_ids=[owner.user_id] if authorship == "history" else [],
            history=[{"role": "user", "content": "Earlier question"}]
            if authorship == "history"
            else [],
            from_conversation=False,
        )
    )
    await service.update_case(
        owner, dataset.id, case.case_id, DatasetCaseUpdate(reference_answer="Within 30 days.")
    )

    [read] = (await service.list_cases(viewer, dataset.id)).items

    assert read.masked and read.input != "Can I return a kettle?"


@pytest.mark.security
async def test_a_reviewed_case_whose_chat_is_gone_is_still_masked(db) -> None:
    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="reviewed", visibility="org"))
    await service.add_reviewed_case(
        owner,
        dataset.id,
        DatasetCaseContent(input="Can I return a kettle?", reference_answer="Yes."),
        asked_by=owner.user_id,
        source_run_id=None,
        source_conversation_id=None,
    )

    [read] = (await service.list_cases(viewer, dataset.id)).items

    assert read.masked and read.input != "Can I return a kettle?"


@pytest.mark.security
async def test_cases_from_one_conversation_are_masked_together_and_once_it_is_gone(db) -> None:
    """Cases sharing a conversation are shown or hidden by one access check; nobody, and
    then everybody once the conversation is deleted, reads a case from it masked - copied
    or generated. A case generated from no chat is never masked."""
    owner = await _owner(db)
    as_viewer = replace(owner, active_member_role=OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="one conversation"))
    _, answer = await _rated_down_turn(db, owner)
    copied = await service.add_from_message(
        owner, dataset.id, DatasetCaseFromMessage(message_id=answer.id)
    )
    drafted = GeneratedCase(
        content=DatasetCaseContent(input="Can I return a kettle?", reference_answer="Yes."),
        source_conversation_id=answer.conversation_id,
    )
    plain = GeneratedCase(
        content=DatasetCaseContent(input="Do you sell kettles?", reference_answer="Yes.")
    )
    await service.add_generated(
        owner, await service.lock_for_edit(owner, dataset.id), [drafted, plain]
    )

    shown = (await service.list_cases(as_viewer, dataset.id)).items
    hidden = await service.case_reads(replace(owner, user_id=None), await _held(db, dataset.id))
    # The messages first: in one of the orders Postgres may clear a deleted chat's links, it
    # checks a case of this same transaction against a message that is already gone.
    await db.execute(delete(Message).where(Message.conversation_id == answer.conversation_id))
    await db.execute(delete(Conversation).where(Conversation.id == answer.conversation_id))
    gone = {
        read.case_id: read
        for read in await service.case_reads(as_viewer, await _held(db, dataset.id))
    }

    generated, unlinked = (read.case_id for read in shown[1:])
    assert [read.masked for read in shown] == [False, False, False]
    assert [read.input for read in shown] == [
        copied.input,
        "Can I return a kettle?",
        "Do you sell kettles?",
    ]
    assert [read.masked for read in hidden] == [True, True, False]
    assert copied.input not in {read.input for read in hidden}
    assert gone[copied.case_id].masked
    assert gone[copied.case_id].input != copied.input
    assert gone[generated].masked
    assert gone[generated].input != "Can I return a kettle?"
    assert not gone[unlinked].masked


async def test_a_draft_from_another_organizations_message_is_attributed_to_nobody(db) -> None:
    owner = await _owner(db)
    stranger = await _owner(db)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="attribution"))
    questions = []
    for ctx in (owner, stranger):
        _, answer = await _rated_down_turn(db, ctx)
        question = await db.scalar(
            select(Message).where(
                Message.conversation_id == answer.conversation_id,
                Message.content == "How long do I have to return it?",
            )
        )
        assert question is not None
        questions.append(question)
    drafts = [
        GeneratedCase(
            content=DatasetCaseContent(input=f"Drafted {index}?", reference_answer="Yes."),
            source_message_id=question.id,
        )
        for index, question in enumerate(questions)
    ]

    await service.add_generated(owner, await service.lock_for_edit(owner, dataset.id), drafts)

    held = await _held(db, dataset.id)
    assert [case.asked_by_user_id for case in held] == [owner.user_id, None]


async def test_review_hides_answers_notes_and_judge_evidence_without_runs_view(db) -> None:
    from app.db.models.case_score import CaseScore
    from app.schemas.scoring import DatasetScoring
    from app.services.scoring import ScoringService

    owner = await _owner(db)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    service = DatasetService(db)
    dataset = await service.create(owner, DatasetCreate(name="private review"))
    run, message = await _rated_down_turn(db, owner)
    case = await service.add_from_message(
        owner, dataset.id, DatasetCaseFromMessage(message_id=message.id)
    )
    stored = CaseScore(
        organization_id=owner.organization_id,
        dataset_id=dataset.id,
        case_revision_id=case.id,
        case_id=case.case_id,
        run_id=run.id,
        agent_id=run.agent_id,
        answer="PRIVATE_ANSWER",
        scoring=DatasetScoring().model_dump(mode="json"),
        results=[
            {
                "scorer": "judge",
                "name": "PRIVATE_NAME",
                "required": True,
                "status": "fail",
                "reason": "PRIVATE_REASON",
                "rule": "PRIVATE_RULE",
                "unverified_quotes": ["PRIVATE_QUOTE"],
                "judge_said": "PRIVATE_JUDGE",
            }
        ],
        passed=False,
        human_passed=False,
        human_note="PRIVATE_NOTE",
        review_state="done",
    )
    db.add(stored)
    await db.flush()
    scores = ScoringService(db)
    visible = await scores.list_scores(owner, dataset.id)
    assert visible.items[0].answer == "PRIVATE_ANSWER"
    masked = await scores.list_scores(viewer, dataset.id)
    read = masked.items[0]
    assert read.answer_hidden and read.case_masked
    assert "PRIVATE_" not in read.model_dump_json()
    assert case.input not in read.model_dump_json()


_SECRET = "ghp_" + "a1B2" * 9


async def _graded_with_passages(db):
    """An eval run's score whose judge found passages in an organization base, holding
    a token, in the owner's personal base, and one kept without naming its base."""
    from decimal import Decimal

    from app.db.models.case_score import CaseScore
    from app.db.models.dataset import DatasetVersion
    from app.db.models.eval_run import ArmRole, ArmSource, EvalRun, EvalRunArm, EvalRunCase
    from app.db.models.knowledge_base import KnowledgeBase
    from app.repositories import eval_run_repo
    from app.schemas.scoring import DatasetScoring

    owner = await _owner(db)
    bases = {}
    for name, scope in (("shared", "org"), ("personal", "personal")):
        base = KnowledgeBase(
            organization_id=owner.organization_id,
            name=f"{name}-{uuid.uuid4().hex[:6]}",
            collection_name=f"{name}_{uuid.uuid4().hex[:8]}",
            embedding_model="text-embedding-3-small",
            embedding_dim=1536,
            scope=scope,
            visibility="org",
            owner_user_id=owner.user_id if scope == "personal" else None,
        )
        db.add(base)
        bases[name] = base
    await db.flush()
    dataset = await DatasetService(db).create(owner, DatasetCreate(name="graded by search"))
    run, message = await _rated_down_turn(db, owner)
    case = await DatasetService(db).add_from_message(
        owner, dataset.id, DatasetCaseFromMessage(message_id=message.id)
    )
    version = await db.scalar(
        select(DatasetVersion)
        .where(DatasetVersion.dataset_id == dataset.id)
        .order_by(DatasetVersion.number.desc())
    )
    assert version is not None
    arm = EvalRunArm(
        role=ArmRole.CANDIDATE.value,
        position=0,
        source=ArmSource.DRAFT.value,
        spec={},
        spec_hash="d",
        model_label="m",
    )
    eval_run = await eval_run_repo.create(
        db,
        organization_id=owner.organization_id,
        run=EvalRun(
            agent_id=run.agent_id,
            dataset_id=dataset.id,
            dataset_version_id=version.id,
            status="completed",
            scoring={},
            scoring_hash="s",
            estimate_usd=Decimal("1"),
        ),
        arms=[arm],
    )
    score = CaseScore(
        organization_id=owner.organization_id,
        dataset_id=dataset.id,
        case_revision_id=case.id,
        case_id=case.case_id,
        run_id=run.id,
        agent_id=run.agent_id,
        eval_run_id=eval_run.id,
        answer="Thirty days.",
        scoring=DatasetScoring().model_dump(mode="json"),
        results=[
            {
                "scorer": "judge",
                "name": "correctness",
                "required": True,
                "status": "pass",
                "reason": "It matches the handbook.",
                "knowledge": [
                    {
                        "source": "SHARED_SOURCE",
                        "quote": f"SHARED_PASSAGE key {_SECRET}",
                        "knowledge_base_ids": [str(bases["shared"].id)],
                    },
                    {
                        "source": "PERSONAL_SOURCE",
                        "quote": "PERSONAL_PASSAGE",
                        "knowledge_base_ids": [str(bases["personal"].id)],
                    },
                    {"source": "LEGACY_SOURCE", "quote": "LEGACY_PASSAGE"},
                ],
            }
        ],
        passed=True,
        review_state="none",
    )
    db.add(score)
    await db.flush()
    await eval_run_repo.add_cases(
        db,
        organization_id=owner.organization_id,
        cases=[
            EvalRunCase(
                eval_run_id=eval_run.id,
                arm_id=arm.id,
                case_id=case.case_id,
                case_revision_id=case.id,
                position=0,
                attempt=0,
                answer="Thirty days.",
                calls=[],
                case_score_id=score.id,
            )
        ],
    )
    return owner, dataset, eval_run


def _passages(reads) -> str:
    return " ".join(
        f"{found.source} {found.quote}"
        for read in reads
        for result in read.results
        for found in result.knowledge
    )


async def test_a_judge_s_passages_reach_only_readers_of_the_answer_and_the_collection(db) -> None:
    from app.core.permissions import Perm
    from app.services.scoring import ScoringService

    owner, dataset, _ = await _graded_with_passages(db)
    builder = await _member(db, owner, OrgRoleName.BUILDER)
    viewer = await _member(db, owner, OrgRoleName.VIEWER)
    keyed = replace(
        builder,
        api_key_id=uuid.uuid4(),
        key_scopes=frozenset({Perm.DATASETS_VIEW, Perm.RUNS_VIEW, Perm.AGENTS_VIEW}),
    )
    scores = ScoringService(db)

    async def seen_by(reader) -> str:
        return _passages((await scores.list_scores(reader, dataset.id)).items)

    seen_by_owner = await seen_by(owner)
    assert "SHARED_PASSAGE key [redacted:github_token]" in seen_by_owner
    assert "PERSONAL_PASSAGE" in seen_by_owner
    assert _SECRET not in seen_by_owner and "LEGACY" not in seen_by_owner
    seen_by_builder = await seen_by(builder)
    assert "SHARED_PASSAGE" in seen_by_builder
    assert "PERSONAL" not in seen_by_builder and "LEGACY" not in seen_by_builder
    assert await seen_by(keyed) == ""
    assert await seen_by(viewer) == ""


async def test_an_eval_run_s_cases_show_only_the_passages_their_reader_may_read(db) -> None:
    from app.services.eval_run import EvalRunService

    owner, _, eval_run = await _graded_with_passages(db)
    builder = await _member(db, owner, OrgRoleName.BUILDER)
    runs = EvalRunService(db)

    async def seen_by(reader) -> str:
        cases = await runs.cases(reader, eval_run.id)
        return _passages(
            attempt.score
            for case in cases.items
            for attempt in case.attempts
            if attempt.score is not None
        )

    seen_by_owner = await seen_by(owner)
    assert "PERSONAL_PASSAGE" in seen_by_owner
    assert "SHARED_PASSAGE key [redacted:github_token]" in seen_by_owner
    assert "LEGACY" not in seen_by_owner
    seen_by_builder = await seen_by(builder)
    assert "SHARED_PASSAGE" in seen_by_builder
    assert "PERSONAL" not in seen_by_builder and "LEGACY" not in seen_by_builder
    assert _SECRET not in seen_by_builder
