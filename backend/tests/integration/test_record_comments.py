"""A record page's comments, what links to it and the search over page titles (#3900)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.background_job import BackgroundJob
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.organization import OrganizationMember
from app.db.models.record_comment import RecordComment
from app.db.models.virtual_table import VirtualTable
from app.repositories import personal_data as personal_data_repo
from app.repositories import record_comment as comment_repo
from app.repositories import virtual_table as virtual_table_repo
from app.schemas.agent import AgentRunResult
from app.schemas.virtual_table import RecordCommentCreate, RecordCreate, TableCreate
from app.services.notification_center import NotificationCenterService
from app.services.virtual_tables import VirtualTableService
from app.worker.jobs import RUN_AGENT, CommentReply, RunAgent
from tests.integration.virtual_table_support import (
    cid,
    column,
    ctx_for,
    make_org,
    make_user,
    orders_table,
)

pytestmark = pytest.mark.anyio


async def test_a_mention_reaches_only_a_reader_and_leaves_the_inbox_with_the_access(
    db: AsyncSession,
) -> None:
    owner = await make_user(db)
    owner.full_name = "Ada Owner"
    org = await make_org(db, owner=owner)
    reader = await make_user(db)
    reader.full_name = "Rita Reader"
    db.add(
        OrganizationMember(
            id=uuid.uuid4(), organization_id=org.id, user_id=reader.id, role="member"
        )
    )
    await db.flush()
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    record = await service.create_record(
        ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
    )
    row = await db.get(VirtualTable, table.id)
    assert row is not None
    row.visibility = "private"
    await db.flush()

    unseen = await service.create_comment(
        ctx,
        table.id,
        record.record.id,
        RecordCommentCreate(body="@Rita Reader look", mentions=[reader.id]),
    )
    assert unseen.unreached == ["Rita Reader"]

    row.visibility = "org"
    await db.flush()
    told = await service.create_comment(
        ctx,
        table.id,
        record.record.id,
        RecordCommentCreate(
            body="@Rita Reader now you can", parent_id=unseen.comment.id, mentions=[reader.id]
        ),
    )
    assert told.unreached == []
    assert told.comment.parent_id == unseen.comment.id
    assert told.comment.author.name == "Ada Owner"

    reader_ctx = ctx_for(reader, org, role="member")
    center = NotificationCenterService(db)
    inbox, _gates, _next = await center.list_inbox(reader_ctx, after=None, limit=20)
    [notice] = [item for item in inbox if item.event_type == NotificationEventType.MENTIONED]
    assert notice.context_url is not None
    assert f"/tables/{table.id}/records/{record.record.id}?comment=" in notice.context_url
    assert notice.render_context is not None
    assert notice.render_context["record_title"] == "Acme"

    row.visibility = "private"
    await db.flush()
    inbox, _gates, _next = await center.list_inbox(reader_ctx, after=None, limit=20)
    assert [item for item in inbox if item.event_type == NotificationEventType.MENTIONED] == []

    listed = await service.list_comments(ctx, table.id, record.record.id)
    # Both were written in this one transaction, at the same instant: the reply sorts last.
    threaded = sorted(listed.items, key=lambda item: item.parent_id is not None)
    assert [item.id for item in threaded] == [unseen.comment.id, told.comment.id]

    await service.delete_comment(ctx, table.id, record.record.id, unseen.comment.id)
    left = await db.scalar(
        select(func.count())
        .select_from(RecordComment)
        .where(RecordComment.record_id == record.record.id)
    )
    assert left == 0
    stored = await db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.recipient_user_id == reader.id)
    )
    assert stored == 1


async def test_a_deleted_account_stops_being_named_on_what_it_wrote(db: AsyncSession) -> None:
    owner = await make_user(db)
    owner.full_name = "Ada Owner"
    org = await make_org(db, owner=owner)
    other = await make_user(db)
    other.full_name = "Bo Other"
    db.add(
        OrganizationMember(id=uuid.uuid4(), organization_id=org.id, user_id=other.id, role="owner")
    )
    await db.flush()
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    record = await service.create_record(
        ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
    )
    await service.create_comment(
        ctx, table.id, record.record.id, RecordCommentCreate(body="Mine", mentions=[other.id])
    )
    await service.create_comment(
        ctx_for(other, org),
        table.id,
        record.record.id,
        RecordCommentCreate(body="@Ada Owner yours", mentions=[owner.id]),
    )

    theirs = ctx_for(other, org)
    forgotten = await personal_data_repo.forget_table_authorship_of(db, owner.id)

    assert forgotten == 5
    # The update bypasses the session, as the erasure's own commit would. The
    # contexts are built before, since an expired row cannot load lazily here.
    db.expire_all()
    reread = await service.get_record(theirs, table.id, record.record.id)
    assert reread.created_source is not None
    assert (reread.created_source.name, reread.created_source.id) == ("Former member", None)
    [created] = (await service.list_revisions(ctx, table.id, record.record.id)).items
    assert created.actor is not None and created.actor.name == "Former member"
    # Written in one transaction, both share a timestamp; tell them apart by what they say.
    listed = (await service.list_comments(ctx, table.id, record.record.id)).items
    first, second = sorted(listed, key=lambda comment: comment.body != "Mine")
    assert (first.author.name, [item.name for item in first.mentions]) == (
        "Former member",
        ["Bo Other"],
    )
    assert (second.author.name, second.mentions, second.body) == (
        "Bo Other",
        [],
        "@Ada Owner yours",
    )


async def test_a_record_lists_the_records_that_link_to_it(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    customers = await orders_table(service, ctx, name="Customers")
    acme = await service.create_record(
        ctx, customers.id, RecordCreate(values={cid(customers, "Customer"): "Acme"})
    )
    other = await service.create_record(
        ctx, customers.id, RecordCreate(values={cid(customers, "Customer"): "Globex"})
    )
    deals = await service.create_table(
        ctx,
        TableCreate(
            name="Deals",
            columns=[column("Name", "text"), column("Buyer", "link", link_table_id=customers.id)],
        ),
    )
    buyer = cid(deals, "Buyer")
    await service.create_record(
        ctx,
        deals.id,
        RecordCreate(values={cid(deals, "Name"): "Q1 renewal", buyer: [str(acme.record.id)]}),
    )
    await service.create_record(
        ctx,
        deals.id,
        RecordCreate(values={cid(deals, "Name"): "Other", buyer: [str(other.record.id)]}),
    )

    found = await service.linked_from(ctx, customers.id, acme.record.id)

    assert [(item.table_name, item.column_label, item.title) for item in found.records] == [
        ("Deals", "Buyer", "Q1 renewal")
    ]
    assert (found.projects, found.has_more) == ([], False)


async def test_an_agent_asked_in_a_thread_reads_it_and_answers_in_it(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    record = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
        )
    ).record
    root = (
        await service.create_comment(ctx, table.id, record.id, RecordCommentCreate(body="First"))
    ).comment
    for body in ("Second", "Third"):
        await service.create_comment(
            ctx, table.id, record.id, RecordCommentCreate(body=body, parent_id=root.id)
        )
    await service.create_comment(ctx, table.id, record.id, RecordCommentCreate(body="Elsewhere"))
    # One transaction stamps every row with its start; space them as separate requests would.
    rows = (
        await db.scalars(select(RecordComment).where(RecordComment.record_id == record.id))
    ).all()
    order = ["First", "Second", "Third", "Elsewhere"]
    for row in rows:
        row.created_at = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(minutes=order.index(row.body))
    await db.flush()

    def thread(limit: int):
        return comment_repo.list_thread(
            db,
            organization_id=org.id,
            table_id=table.id,
            record_id=record.id,
            thread_id=root.id,
            limit=limit,
        )

    assert [comment.body for comment in await thread(10)] == ["First", "Second", "Third"]
    assert [comment.body for comment in await thread(2)] == ["Second", "Third"]

    asked = await _ask(
        db,
        ctx,
        record.id,
        CommentReply(table_id=table.id, record_id=record.id, thread_id=root.id),
        output="Ship it",
    )
    # Nothing is posted until the asker posts it.
    assert [comment.body for comment in await thread(10)] == ["First", "Second", "Third"]
    waiting = await service.comment_answers(ctx, table.id, record.id)
    assert [item.request.id for item in waiting.items] == [asked.id]

    await service.post_answer(ctx, table.id, record.id, asked.id)
    answer = (await thread(10))[-1]
    assert (answer.body, answer.parent_id) == ("Ship it", root.id)
    payload = RUN_AGENT.load(asked.payload)
    assert answer.source["kind"] == "agent" and answer.source["id"] == str(payload.agent_id)
    assert (await service.comment_answers(ctx, table.id, record.id)).items == []
    with pytest.raises(ConflictError):
        await service.dismiss_answer(ctx, table.id, record.id, asked.id)


async def test_an_answer_waits_for_its_asker_alone(db: AsyncSession) -> None:
    owner, colleague = await make_user(db), await make_user(db)
    org = await make_org(db, owner=owner)
    db.add(
        OrganizationMember(
            id=uuid.uuid4(), organization_id=org.id, user_id=colleague.id, role="member"
        )
    )
    await db.flush()
    ctx, theirs = ctx_for(owner, org), ctx_for(colleague, org, role="member")
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    record = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
        )
    ).record
    root = (
        await service.create_comment(ctx, table.id, record.id, RecordCommentCreate(body="Q"))
    ).comment
    reply = CommentReply(table_id=table.id, record_id=record.id, thread_id=root.id)
    mine = await _ask(db, ctx, record.id, reply, output="Mine")
    dismissed = await _ask(db, ctx, record.id, reply, output="Not this")
    await _ask(db, theirs, record.id, reply, output="Theirs")

    listed = await service.comment_answers(ctx, table.id, record.id)
    assert {item.request.id for item in listed.items} == {mine.id, dismissed.id}
    with pytest.raises(NotFoundError):
        await service.post_answer(theirs, table.id, record.id, mine.id)

    await service.dismiss_answer(ctx, table.id, record.id, dismissed.id)
    listed = await service.comment_answers(ctx, table.id, record.id)
    assert [item.request.id for item in listed.items] == [mine.id]
    with pytest.raises(ConflictError):
        await service.post_answer(ctx, table.id, record.id, dismissed.id)
    bodies = {
        comment.body for comment in (await service.list_comments(ctx, table.id, record.id)).items
    }
    assert bodies == {"Q"}


async def _ask(
    db: AsyncSession,
    ctx: AuthContext,
    record_id: uuid.UUID,
    reply: CommentReply,
    *,
    output: str,
    api_key_id: uuid.UUID | None = None,
) -> BackgroundJob:
    """A completed run `ctx` asked from the record's comments, as the worker leaves it."""
    job = BackgroundJob(
        kind=RUN_AGENT.kind,
        pool="agent",
        status="succeeded",
        max_attempts=1,
        organization_id=ctx.organization_id,
        payload=RUN_AGENT.dump(
            RunAgent(
                agent_id=uuid.uuid4(),
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                api_key_id=api_key_id,
                prompt="?",
                conversation_id=uuid.uuid4(),
                environment_id=None,
                file_ids=[],
                digest="d",
                reply=reply,
            )
        ),
        result=AgentRunResult(
            run_id=uuid.uuid4(), output=output, status="completed", input_tokens=1, output_tokens=1
        ).model_dump(mode="json"),
    )
    db.add(job)
    await db.flush()
    return job


async def test_asks_from_another_key_do_not_crowd_out_the_browser_s_answer(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#3959 review: newer asks made with a key filled the limit, then were all
    filtered out, and the browser's undecided answer was never listed."""
    from app.services.virtual_tables import drafts

    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    record = (
        await service.create_record(
            ctx, table.id, RecordCreate(values={cid(table, "Customer"): "Acme"})
        )
    ).record
    root = (
        await service.create_comment(ctx, table.id, record.id, RecordCommentCreate(body="Q"))
    ).comment
    reply = CommentReply(table_id=table.id, record_id=record.id, thread_id=root.id)
    mine = await _ask(db, ctx, record.id, reply, output="Mine")
    key = uuid.uuid4()
    for n in range(3):
        await _ask(db, ctx, record.id, reply, output=f"key {n}", api_key_id=key)
    monkeypatch.setattr(drafts, "WAITING_ANSWERS", 2)

    listed = await service.comment_answers(ctx, table.id, record.id)

    assert [item.request.id for item in listed.items] == [mine.id]


async def test_page_titles_are_searched_as_text_never_as_a_pattern(db: AsyncSession) -> None:
    owner = await make_user(db)
    org = await make_org(db, owner=owner)
    ctx = ctx_for(owner, org)
    service = VirtualTableService(db)
    table = await orders_table(service, ctx)
    customer = cid(table, "Customer")
    for name in ("Acme Corp", "Beta", "100% sure"):
        await service.create_record(ctx, table.id, RecordCreate(values={customer: name}))

    async def titles(search: str) -> list[str]:
        found = await virtual_table_repo.search_titles(
            db, organization_id=org.id, titles={table.id: customer}, search=search, limit=10
        )
        return sorted(title for _table, _record, title in found)

    assert await titles("acme") == ["Acme Corp"]
    assert await titles("%") == ["100% sure"]
    assert await titles("_") == []
    assert (
        await virtual_table_repo.search_titles(
            db, organization_id=org.id, titles={}, search="acme", limit=10
        )
        == []
    )
