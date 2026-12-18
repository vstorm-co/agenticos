"""Dataset repository (PostgreSQL async).

Cases are read through a version: the versions a revision is held by are kept
on the revision (see `app.db.models.dataset`), so every case read here takes a
version id rather than a dataset id. Minting a version is the service's to
sequence; the pieces it is built from are here.
"""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any, get_args
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Integer,
    Select,
    and_,
    case,
    column,
    exists,
    func,
    or_,
    select,
    true,
    values,
)
from sqlalchemy import update as update_rows
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Scope
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation
from app.db.models.dataset import Dataset, DatasetCase, DatasetVersion
from app.db.models.eval_run import EvalRun, EvalRunStatus
from app.db.models.eval_suite import EvalSuite
from app.repositories._search import contains_ci
from app.repositories._visibility import reached_by_scope, shared_with_caller, visible_to_caller
from app.schemas.dataset import (
    CaseSourceLiteral,
    DatasetSort,
    DatasetStats,
    DatasetTagCount,
    DatasetTagGroup,
    ExpectationMix,
)


def _asks(question: str) -> ColumnElement[bool]:
    """A case asking this question, compared without regard to case, surrounding
    space or how the space inside it runs."""
    spaced = func.btrim(func.regexp_replace(DatasetCase.input, r"\s+", " ", "g"))
    return func.lower(spaced) == " ".join(question.split()).lower()


async def get(db: AsyncSession, dataset_id: UUID, *, organization_id: UUID) -> Dataset | None:
    result = await db.execute(
        select(Dataset).where(Dataset.id == dataset_id, Dataset.organization_id == organization_id)
    )
    return result.scalar_one_or_none()


async def get_by_name(db: AsyncSession, name: str, *, organization_id: UUID) -> Dataset | None:
    result = await db.execute(
        select(Dataset).where(Dataset.name == name, Dataset.organization_id == organization_id)
    )
    return result.scalar_one_or_none()


async def lock(db: AsyncSession, dataset_id: UUID, *, organization_id: UUID) -> Dataset | None:
    """The dataset locked until the transaction ends, read afresh.

    What serializes minting: the next version's number and the membership it
    copies are both read after this, so two edits to one dataset queue rather
    than both writing version N+1.
    """
    result = await db.execute(
        select(Dataset)
        .where(Dataset.id == dataset_id, Dataset.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def lock_revision(
    db: AsyncSession, revision_id: UUID, *, organization_id: UUID
) -> DatasetCase | None:
    """One case revision held in share mode until the transaction ends, read afresh.

    An erasure updates the row, so a writer holding this sees an erasure that
    committed first, and one that starts later waits for the writer and then
    clears what it wrote. Share mode, because writers of the same revision -
    two arms of one eval, a grade written beside them - must not queue on each
    other, and a score's foreign key already holds a weaker lock on the row.
    """
    result = await db.execute(
        select(DatasetCase)
        .where(DatasetCase.id == revision_id, DatasetCase.organization_id == organization_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


def _dataset_order_by(sort: DatasetSort) -> tuple[Any, ...]:
    return (
        (func.coalesce(Dataset.updated_at, Dataset.created_at).desc(), Dataset.name.asc())
        if sort == "updated"
        else (Dataset.name.asc(),)
    )


def _listing_product_clauses(
    *,
    organization_id: UUID,
    user_id: UUID,
    shared_with_me: bool,
    shared_ids: Sequence[UUID],
    edit_scope: Scope | None = None,
    edit_ids: Sequence[UUID] = (),
    run_scope: Scope | None = None,
    run_ids: Sequence[UUID] = (),
    search: str | None = None,
    judge_id: UUID | None = None,
    judge_is_default: bool = False,
    agent_id: UUID | None = None,
    asking: str | None = None,
) -> list[ColumnElement[bool]]:
    """Product filters for dataset listing; view reach is engine-owned via `filter_query`."""
    where: list[ColumnElement[bool]] = [Dataset.organization_id == organization_id]
    if shared_with_me:
        where.append(
            shared_with_caller(
                Dataset.owner_user_id,
                Dataset.visibility,
                Dataset.id,
                user_id=user_id,
                shared_ids=shared_ids,
            )
        )
    if edit_scope is not None:
        where.append(
            reached_by_scope(
                Dataset.owner_user_id,
                Dataset.visibility,
                Dataset.id,
                scope=edit_scope,
                user_id=user_id,
                granted_ids=edit_ids,
            )
        )
    if run_scope is not None:
        where.append(
            reached_by_scope(
                Dataset.owner_user_id,
                Dataset.visibility,
                Dataset.id,
                scope=run_scope,
                user_id=user_id,
                granted_ids=run_ids,
            )
        )
        where.append(
            exists(
                select(DatasetVersion.id).where(
                    DatasetVersion.dataset_id == Dataset.id,
                    DatasetVersion.number == Dataset.latest_version,
                    DatasetVersion.case_count > 0,
                )
            )
        )
    if search:
        where.append(contains_ci(Dataset.name, search) | contains_ci(Dataset.description, search))
    if judge_id is not None:
        picked = Dataset.scoring["judge"]["agent_id"].astext
        grading = or_(
            Dataset.scoring["judge"]["enabled"].as_boolean().is_(True),
            Dataset.scoring["reference"]["enabled"].as_boolean().is_(True),
        )
        where.append(
            or_(picked == str(judge_id), and_(picked.is_(None), grading))
            if judge_is_default
            else picked == str(judge_id)
        )
    if agent_id is not None:
        where.append(_tests_agent(agent_id, organization_id=organization_id))
    if asking is not None:
        where.append(
            exists(
                select(DatasetCase.id).where(
                    DatasetCase.dataset_id == Dataset.id,
                    DatasetCase.removed_in.is_(None),
                    _asks(asking),
                )
            )
        )
    return where


def listing_select(
    *,
    organization_id: UUID,
    user_id: UUID,
    shared_with_me: bool = False,
    shared_ids: Sequence[UUID] = (),
    edit_scope: Scope | None = None,
    edit_ids: Sequence[UUID] = (),
    run_scope: Scope | None = None,
    run_ids: Sequence[UUID] = (),
    search: str | None = None,
    judge_id: UUID | None = None,
    judge_is_default: bool = False,
    agent_id: UUID | None = None,
    asking: str | None = None,
    sort: DatasetSort = "name",
) -> Select[Dataset]:
    """Product-only `Select` for dataset listing (no see-all / grant view authz except `shared_with_me`).

    Pair with `AuthorizationService.filter_query(principal, Action.DATASETS_VIEW, q)`
    when `shared_with_me` is False.
    """
    return (
        select(Dataset)
        .where(
            *_listing_product_clauses(
                organization_id=organization_id,
                user_id=user_id,
                shared_with_me=shared_with_me,
                shared_ids=shared_ids,
                edit_scope=edit_scope,
                edit_ids=edit_ids,
                run_scope=run_scope,
                run_ids=run_ids,
                search=search,
                judge_id=judge_id,
                judge_is_default=judge_is_default,
                agent_id=agent_id,
                asking=asking,
            )
        )
        .order_by(*_dataset_order_by(sort))
    )


async def page_listing(
    db: AsyncSession,
    query: Select[Dataset],
    *,
    skip: int,
    limit: int,
) -> tuple[list[Dataset], int]:
    """Page and count an already-scoped dataset listing `Select`."""
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset(skip).limit(limit))
    return list(result.scalars().all()), total


def _legacy_view_clause(
    *,
    user_id: UUID,
    see_all: bool,
    shared_ids: Sequence[UUID],
    shared_with_me: bool,
) -> ColumnElement[bool] | None:
    """Legacy view authz for `list_visible` callers not yet on `filter_query`."""
    if shared_with_me or see_all:
        return None
    return visible_to_caller(
        Dataset.owner_user_id,
        Dataset.visibility,
        Dataset.id,
        user_id=user_id,
        shared_ids=shared_ids,
    )


async def list_visible(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    shared_with_me: bool = False,
    edit_scope: Scope | None = None,
    edit_ids: Sequence[UUID] = (),
    run_scope: Scope | None = None,
    run_ids: Sequence[UUID] = (),
    search: str | None = None,
    judge_id: UUID | None = None,
    judge_is_default: bool = False,
    agent_id: UUID | None = None,
    asking: str | None = None,
    sort: DatasetSort = "name",
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Dataset], int]:
    """The datasets one member may see, filtered and paged, with the total.

    Args:
        see_all: True when the caller's role reaches the whole organization.
        shared_ids: Dataset ids explicitly shared with this member.
        shared_with_me: Narrow to rows shared with the caller and not their own.
        edit_scope: Narrow to the rows the caller may also edit: their role's
            scope for editing, with `edit_ids` granted at edit level. None
            narrows nothing.
        run_scope: Narrow, the same way, to the rows the caller may run, with
            `run_ids` granted at the level running takes - and to those whose
            newest version holds a case, since there is nothing to run otherwise.
        judge_id: Narrow to the datasets of this judge: the ones that picked
            it, grading or not, and when `judge_is_default` the ones that
            picked none and grade with the judge or the reference comparison.
        agent_id: Narrow to the datasets that test this agent: made for it, checked
            by one of its eval suites, or run against it.
        asking: Narrow to the datasets whose newest version holds a case asking
            this question, compared as `list_cases`' `same_input` compares.
    """
    where = _listing_product_clauses(
        organization_id=organization_id,
        user_id=user_id,
        shared_with_me=shared_with_me,
        shared_ids=shared_ids,
        edit_scope=edit_scope,
        edit_ids=edit_ids,
        run_scope=run_scope,
        run_ids=run_ids,
        search=search,
        judge_id=judge_id,
        judge_is_default=judge_is_default,
        agent_id=agent_id,
        asking=asking,
    )
    view_clause = _legacy_view_clause(
        user_id=user_id,
        see_all=see_all,
        shared_ids=shared_ids,
        shared_with_me=shared_with_me,
    )
    if view_clause is not None:
        where.append(view_clause)
    order_by = _dataset_order_by(sort)
    items = await db.execute(
        select(Dataset).where(*where).order_by(*order_by).offset(skip).limit(limit)
    )
    total = await db.scalar(select(func.count(Dataset.id)).where(*where))
    return list(items.scalars().all()), total or 0


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    owner_user_id: UUID | None,
    name: str,
    description: str | None,
    visibility: str,
    agent_id: UUID | None = None,
    skill_id: UUID | None = None,
    improvement_holdout_share: Decimal = Decimal("0.5"),
) -> Dataset:
    dataset = Dataset(
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        name=name,
        description=description,
        visibility=visibility,
        agent_id=agent_id,
        skill_id=skill_id,
        improvement_holdout_share=improvement_holdout_share,
    )
    db.add(dataset)
    await db.flush()
    await db.refresh(dataset)
    return dataset


def _in_suite_of(agent_id: UUID, *, organization_id: UUID) -> ColumnElement[bool]:
    return Dataset.id.in_(
        select(EvalSuite.dataset_id).where(
            EvalSuite.agent_id == agent_id, EvalSuite.organization_id == organization_id
        )
    )


def _tests_agent(agent_id: UUID, *, organization_id: UUID) -> ColumnElement[bool]:
    """A dataset that tests the agent: made for it, watched by one of its suites, or run
    against it."""
    return or_(
        Dataset.agent_id == agent_id,
        _in_suite_of(agent_id, organization_id=organization_id),
        Dataset.id.in_(
            select(EvalRun.dataset_id).where(
                EvalRun.agent_id == agent_id, EvalRun.organization_id == organization_id
            )
        ),
    )


async def testing_agent(
    db: AsyncSession, agent_id: UUID, *, organization_id: UUID
) -> list[Dataset]:
    """The datasets that test this agent, as the `agent` filter of `list_visible` reads it.

    The one made for it first, then its suites', then the one it last finished an eval
    run on, so the first is the agent's own questions when it has any.
    """
    last_run = (
        select(func.max(EvalRun.ended_at))
        .where(
            EvalRun.dataset_id == Dataset.id,
            EvalRun.agent_id == agent_id,
            EvalRun.organization_id == organization_id,
            EvalRun.status == EvalRunStatus.COMPLETED.value,
        )
        .scalar_subquery()
    )
    result = await db.execute(
        select(Dataset)
        .where(
            Dataset.organization_id == organization_id,
            _tests_agent(agent_id, organization_id=organization_id),
        )
        .order_by(
            case((Dataset.agent_id == agent_id, 0), else_=1),
            case((_in_suite_of(agent_id, organization_id=organization_id), 0), else_=1),
            last_run.desc().nulls_last(),
            func.coalesce(Dataset.updated_at, Dataset.created_at).desc(),
            Dataset.id,
        )
    )
    return list(result.scalars().all())


async def for_agent(db: AsyncSession, agent_id: UUID, *, organization_id: UUID) -> list[Dataset]:
    """The datasets made to test this agent, the most recently changed first."""
    result = await db.execute(
        select(Dataset)
        .where(Dataset.organization_id == organization_id, Dataset.agent_id == agent_id)
        .order_by(func.coalesce(Dataset.updated_at, Dataset.created_at).desc(), Dataset.id)
    )
    return list(result.scalars().all())


async def for_skill(db: AsyncSession, skill_id: UUID, *, organization_id: UUID) -> Dataset | None:
    """The skill's own test questions, when it has them."""
    result = await db.execute(
        select(Dataset).where(
            Dataset.organization_id == organization_id, Dataset.skill_id == skill_id
        )
    )
    return result.scalar_one_or_none()


async def update(db: AsyncSession, *, dataset: Dataset, update_data: dict[str, Any]) -> Dataset:
    for field, value in update_data.items():
        setattr(dataset, field, value)
    db.add(dataset)
    await db.flush()
    await db.refresh(dataset)
    return dataset


async def delete(db: AsyncSession, dataset: Dataset) -> None:
    await db.delete(dataset)
    await db.flush()


async def get_case_revision(
    db: AsyncSession, revision_id: UUID, *, organization_id: UUID
) -> DatasetCase | None:
    """One revision of a case, by its own id."""
    return await db.scalar(
        select(DatasetCase).where(
            DatasetCase.id == revision_id, DatasetCase.organization_id == organization_id
        )
    )


async def get_version(
    db: AsyncSession, dataset_id: UUID, number: int, *, organization_id: UUID
) -> DatasetVersion | None:
    result = await db.execute(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset_id,
            DatasetVersion.number == number,
            DatasetVersion.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def list_versions(
    db: AsyncSession, dataset_id: UUID, *, organization_id: UUID, skip: int = 0, limit: int = 50
) -> tuple[list[DatasetVersion], int]:
    """A dataset's versions, newest first, with the total."""
    where = (
        DatasetVersion.dataset_id == dataset_id,
        DatasetVersion.organization_id == organization_id,
    )
    items = await db.execute(
        select(DatasetVersion)
        .where(*where)
        .order_by(DatasetVersion.number.desc())
        .offset(skip)
        .limit(limit)
    )
    total = await db.scalar(select(func.count(DatasetVersion.id)).where(*where))
    return list(items.scalars().all()), total or 0


async def create_version(
    db: AsyncSession,
    *,
    dataset_id: UUID,
    organization_id: UUID,
    number: int,
    case_count: int,
    change: str,
    changed_cases: int,
    created_by_user_id: UUID | None,
) -> DatasetVersion:
    version = DatasetVersion(
        dataset_id=dataset_id,
        organization_id=organization_id,
        number=number,
        case_count=case_count,
        change=change,
        changed_cases=changed_cases,
        created_by_user_id=created_by_user_id,
    )
    db.add(version)
    await db.flush()
    await db.refresh(version)
    return version


def _held(version_id: UUID) -> ColumnElement[bool]:
    """Join a version to the revisions it holds: those its number falls within."""
    return and_(
        DatasetVersion.id == version_id,
        DatasetCase.dataset_id == DatasetVersion.dataset_id,
        DatasetCase.added_in <= DatasetVersion.number,
        or_(DatasetCase.removed_in.is_(None), DatasetCase.removed_in > DatasetVersion.number),
    )


async def list_cases(
    db: AsyncSession,
    version_id: UUID,
    *,
    organization_id: UUID,
    skip: int = 0,
    limit: int | None = 50,
    same_input: str | None = None,
) -> list[DatasetCase]:
    """A version's cases in their order. `limit=None` reads them all, for an export.

    `same_input` keeps the cases asking that question, compared without regard
    to case, surrounding space or how the space inside it runs.
    """
    query = (
        select(DatasetCase)
        .join(DatasetVersion, _held(version_id))
        .where(DatasetCase.organization_id == organization_id)
        .order_by(DatasetCase.position.asc())
        .offset(skip)
    )
    if same_input is not None:
        query = query.where(_asks(same_input))
    if limit is not None:
        query = query.limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def held_message_ids(
    db: AsyncSession, version_id: UUID, *, organization_id: UUID
) -> set[UUID]:
    """The answers a version's cases were made from, by message id."""
    result = await db.execute(
        select(DatasetCase.source_message_id)
        .join(DatasetVersion, _held(version_id))
        .where(
            DatasetCase.organization_id == organization_id,
            DatasetCase.source_message_id.is_not(None),
        )
    )
    return {message_id for (message_id,) in result.all() if message_id is not None}


TOP_TAGS = 3


async def case_stats(
    db: AsyncSession, dataset_ids: Sequence[UUID], *, organization_id: UUID
) -> dict[UUID, DatasetStats]:
    """What the newest version of each dataset tests against, counted.

    The newest version is read once and every count is taken at it, so a case
    added while the counts are taken changes none of them. A dataset with no
    version yet is absent; the caller's default is all zeros.
    """
    if not dataset_ids:
        return {}
    newest = await db.execute(
        select(Dataset.id, Dataset.latest_version).where(
            Dataset.id.in_(dataset_ids),
            Dataset.organization_id == organization_id,
            Dataset.latest_version > 0,
        )
    )
    return await case_stats_at(db, dict(newest.tuples().all()), organization_id=organization_id)


async def train_case_counts(
    db: AsyncSession, versions: Mapping[UUID, int], *, organization_id: UUID
) -> dict[UUID, int]:
    """How many questions each dataset's version numbered in `versions` keeps for training.

    Counted as an Improve search reads them: the stored `train` partition, without the
    cases anonymised after their person was erased. One query for any number of
    datasets; a dataset with none is absent.
    """
    if not versions:
        return {}
    pinned = values(
        column("dataset_id", PG_UUID(as_uuid=True)), column("number", Integer), name="pinned"
    ).data(list(versions.items()))
    result = await db.execute(
        select(DatasetCase.dataset_id, func.count())
        .join(pinned, pinned.c.dataset_id == DatasetCase.dataset_id)
        .where(
            DatasetCase.organization_id == organization_id,
            DatasetCase.added_in <= pinned.c.number,
            or_(DatasetCase.removed_in.is_(None), DatasetCase.removed_in > pinned.c.number),
            DatasetCase.improvement_partition == "train",
            DatasetCase.anonymised_at.is_(None),
        )
        .group_by(DatasetCase.dataset_id)
    )
    return dict(result.tuples().all())


async def case_stats_at(
    db: AsyncSession, versions: Mapping[UUID, int], *, organization_id: UUID
) -> dict[UUID, DatasetStats]:
    """What each dataset's version numbered in `versions` tests against, counted.

    Three queries for any number of datasets - counts, common tags and complete tag groups -
    so a listing page costs the same whichever size it is. Each runs as its own
    statement and sees what committed before it, so all three are held to the
    same version numbers rather than to whatever is newest when each runs.
    """
    if not versions:
        return {}
    pinned = values(
        column("dataset_id", PG_UUID(as_uuid=True)), column("number", Integer), name="pinned"
    ).data(list(versions.items()))
    held = (
        select(
            DatasetCase.dataset_id,
            DatasetCase.reference_answer,
            DatasetCase.counter_example,
            DatasetCase.expected_tool_calls,
            DatasetCase.checks,
            DatasetCase.source,
            DatasetCase.tags,
            DatasetCase.improvement_partition,
        )
        .join(pinned, pinned.c.dataset_id == DatasetCase.dataset_id)
        .where(
            DatasetCase.organization_id == organization_id,
            DatasetCase.added_in <= pinned.c.number,
            or_(DatasetCase.removed_in.is_(None), DatasetCase.removed_in > pinned.c.number),
        )
        .subquery()
    )
    sources: tuple[CaseSourceLiteral, ...] = get_args(CaseSourceLiteral)
    has_reference = func.nullif(held.c.reference_answer, "").is_not(None)
    has_counter = func.nullif(held.c.counter_example, "").is_not(None)
    compared = has_reference | has_counter
    has_calls = func.jsonb_array_length(held.c.expected_tool_calls) > 0
    has_checks = func.jsonb_array_length(held.c.checks) > 0
    mixes = [
        (checks, calls, reference)
        for checks in (False, True)
        for calls in (False, True)
        for reference in (False, True)
    ]
    counts = await db.execute(
        select(
            held.c.dataset_id,
            func.count().filter(has_reference),
            func.count().filter(has_counter),
            func.count().filter(has_calls),
            func.count().filter(has_checks),
            *(func.count().filter(held.c.source == source) for source in sources),
            *(
                func.count().filter(
                    has_checks.is_(checks), has_calls.is_(calls), compared.is_(reference)
                )
                for checks, calls, reference in mixes
            ),
            func.count().filter(held.c.improvement_partition == "train"),
            func.count().filter(held.c.improvement_partition == "holdout"),
        ).group_by(held.c.dataset_id)
    )
    stats: dict[UUID, DatasetStats] = {}
    for row in counts.all():
        mixed = row[5 + len(sources) : -2]
        stats[row[0]] = DatasetStats(
            train_cases=row[-2],
            holdout_cases=row[-1],
            with_reference=row[1],
            with_counter_example=row[2],
            with_tool_calls=row[3],
            with_checks=row[4],
            by_source=dict(zip(sources, row[5 : 5 + len(sources)], strict=True)),
            expectation_mix=[
                ExpectationMix(checks=checks, tool_calls=calls, reference=reference, cases=cases)
                for (checks, calls, reference), cases in zip(mixes, mixed, strict=True)
                if cases > 0
            ],
        )

    tag = func.jsonb_array_elements_text(held.c.tags).table_valued("value").lateral("tag")
    used = func.count()
    rank = func.row_number().over(
        partition_by=held.c.dataset_id, order_by=(used.desc(), tag.c.value.asc())
    )
    ranked = (
        select(held.c.dataset_id, tag.c.value.label("tag"), used.label("cases"), rank.label("rank"))
        .select_from(held)
        .join(tag, true())
        .group_by(held.c.dataset_id, tag.c.value)
        .subquery()
    )
    tags = await db.execute(
        select(ranked.c.dataset_id, ranked.c.tag, ranked.c.cases)
        .where(ranked.c.rank <= TOP_TAGS)
        .order_by(ranked.c.dataset_id, ranked.c.rank)
    )
    # The pinned versions keep all three statements on one set of revisions; a
    # dataset the counts did not see is still skipped rather than raised on.
    for dataset_id, name, cases in tags.all():
        if dataset_id in stats:
            stats[dataset_id].top_tags.append(DatasetTagCount(tag=name, cases=cases))
    groups = await db.execute(
        select(
            held.c.dataset_id, held.c.tags, has_checks, has_calls, compared, func.count()
        ).group_by(held.c.dataset_id, held.c.tags, has_checks, has_calls, compared)
    )
    for dataset_id, group_tags, checks, calls, reference, cases in groups.all():
        if dataset_id not in stats:
            continue
        stats[dataset_id].tag_groups.append(
            DatasetTagGroup(
                tags=group_tags, checks=checks, tool_calls=calls, reference=reference, cases=cases
            )
        )
    return stats


async def stored_revisions(db: AsyncSession, *, organization_id: UUID) -> int:
    """How many case revisions an organization's datasets store, all of them together."""
    total = await db.scalar(
        select(func.count(DatasetCase.id)).where(DatasetCase.organization_id == organization_id)
    )
    return int(total or 0)


async def find_case(
    db: AsyncSession, version_id: UUID, case_id: UUID, *, organization_id: UUID
) -> tuple[DatasetCase, int] | None:
    """The revision of a case a version holds, and its position there."""
    result = await db.execute(
        select(DatasetCase, DatasetCase.position)
        .join(DatasetVersion, _held(version_id))
        .where(
            DatasetCase.case_id == case_id,
            DatasetCase.organization_id == organization_id,
        )
    )
    row = result.one_or_none()
    return None if row is None else (row[0], row[1])


async def case_from_message(
    db: AsyncSession, version_id: UUID, message_id: UUID, *, organization_id: UUID
) -> DatasetCase | None:
    """The case of a version made from this agent answer, if one was."""
    result = await db.execute(
        select(DatasetCase)
        .join(DatasetVersion, _held(version_id))
        .where(
            DatasetCase.source_message_id == message_id,
            DatasetCase.organization_id == organization_id,
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def messages_held(
    db: AsyncSession, version_id: UUID, message_ids: Sequence[UUID], *, organization_id: UUID
) -> set[UUID]:
    """Which of these agent answers a version already holds a case made from."""
    result = await db.execute(
        select(DatasetCase.source_message_id)
        .join(DatasetVersion, _held(version_id))
        .where(
            DatasetCase.source_message_id.in_(message_ids),
            DatasetCase.organization_id == organization_id,
        )
    )
    return {message_id for message_id in result.scalars() if message_id is not None}


async def last_position(db: AsyncSession, version_id: UUID, *, organization_id: UUID) -> int:
    """The highest position a version uses, or -1 when it holds nothing."""
    value = await db.scalar(
        select(func.max(DatasetCase.position))
        .join(DatasetVersion, _held(version_id))
        .where(DatasetCase.organization_id == organization_id)
    )
    return -1 if value is None else value


async def add_cases(db: AsyncSession, cases: list[DatasetCase]) -> None:
    """Write new case revisions, each already placed. Their ids are set before the flush returns."""
    db.add_all(cases)
    await db.flush()


async def close_revisions(
    db: AsyncSession, revision_ids: Sequence[UUID], *, organization_id: UUID, at: int
) -> None:
    """Leave these revisions out of version `at` and every version after it.

    Only a revision still held by the newest version, and added before `at`, is
    closed, so no version that already exists can change what it holds.
    """
    if not revision_ids:
        return
    await db.execute(
        update_rows(DatasetCase)
        .where(
            DatasetCase.id.in_(revision_ids),
            DatasetCase.organization_id == organization_id,
            DatasetCase.removed_in.is_(None),
            DatasetCase.added_in < at,
        )
        .values(removed_in=at)
    )
    await db.flush()


async def hold_case_sources(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_id: UUID | None,
    conversation_id: UUID | None,
) -> tuple[UUID | None, UUID | None]:
    """The run and conversation a new case may link to, held until it is inserted.

    `FOR KEY SHARE` is the lock the case's own foreign keys would take, so neither
    row can be deleted between this read and the insert; one that is gone, or in
    another organization, comes back as `None` and the case links nothing.
    """
    run = (
        None
        if run_id is None
        else await db.scalar(
            select(AgentRun.id)
            .where(AgentRun.id == run_id, AgentRun.organization_id == organization_id)
            .with_for_update(key_share=True)
        )
    )
    conversation = (
        None
        if conversation_id is None
        else await db.scalar(
            select(Conversation.id)
            .where(
                Conversation.id == conversation_id,
                Conversation.organization_id == organization_id,
            )
            .with_for_update(key_share=True)
        )
    )
    return run, conversation
