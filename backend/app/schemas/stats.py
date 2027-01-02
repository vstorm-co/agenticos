"""What the dashboard's usage endpoint answers with.

One composed response on purpose: the cards reading it ask about the same
window, so they share one query, one loading state and one failure instead of
eight half-loaded answers drifting apart. Every block is a slice of the same
set of runs, which is what keeps the numbers mutually consistent - the status
counts sum to `total_runs` because they are the same rows counted twice.

The set is the work agents did: evals measure an agent and platform work is what
nobody uses, so neither is a run here and each has its own part of `cost`. Narrowed
to one person, the counts hold the runs they made and the cost everything agents did
in their name, their routines and watches included.

That set is **top-level runs only**: a delegated run's tokens are already
inside its parent's row, so counting both would bill one run twice, and a
delegated row copies its parent's `user_id` and `surface`, so counting both
would also invent a second person and a second arrival. `by_agent` is the one
block that departs from this and says why on
:func:`app.repositories.agent_run.runs_by_agent`; its bars can therefore
exceed `total_runs`, and nothing sums them. Narrowed to one person it keeps to
top-level runs too, because an agent and not they started a delegated one.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema
from app.schemas.message_rating import RatingSummary


class DayCount(BaseSchema):
    """One UTC day's runs, how many completed, and what they cost.

    Days with no runs are present with zeroes, so a series is dense and a
    sparkline has one point per day rather than one point per day that
    happened to be busy.
    """

    date: date
    runs: int
    completed: int
    partial: int = 0
    cost_usd: Decimal


class TimeBucket(BaseSchema):
    """One step of the timeline: the runs that started in it, how they ended and cost."""

    start: datetime
    runs: int
    completed: int
    partial: int = 0
    failed: int = Field(
        default=0, description="Failed, ran out of budget or were stopped in a loop"
    )
    cost_usd: Decimal


class Timeline(BaseSchema):
    """The window's runs over time, at a step chosen for how much there is.

    A day is the wrong step for an organization whose every run happened this
    afternoon: thirty points, twenty-nine of them zero, and the whole story
    squeezed into the last pixel. The server picks the finest step - a minute
    up to a week - that draws the span between the window's first run and now
    in at most 48 points, and shows at least 12 where the window has room, so
    a quiet afternoon reads in minutes and a busy quarter in weeks. Dense:
    steps with no runs carry zeroes.
    """

    step_seconds: int = Field(description="How wide each bucket is, in seconds")
    buckets: list[TimeBucket]


class SurfaceCount(BaseSchema):
    """Runs admitted by one surface, as recorded on the run.

    Historical wrinkle: widget runs recorded before the `embed` surface existed
    are stored as `web`, and early Mattermost runs as `api`. Old periods fold
    those into the surface they were recorded under - nothing is backfilled.
    """

    surface: str
    surface_name: str = Field(
        description=(
            "What the console calls these runs, as a run's own `surface_name`. The "
            "`proactive` surface has one row for each name. `GET /runs?surface=` takes the "
            "name, and with `source=conversation` it lists the runs behind a row"
        )
    )
    runs: int


class AgentCount(BaseSchema):
    """One agent's share of the window's runs."""

    agent_id: UUID
    name: str
    runs: int


class StatusCount(BaseSchema):
    """Runs that ended (or are parked) in one status."""

    status: str
    runs: int


class ModelCount(BaseSchema):
    """Runs executed by one model, as recorded on each run (`model_label`).

    Null means the run recorded no label - reported as its own row rather than
    folded into a model it may not have used.
    """

    model_label: str | None
    provider: str | None = Field(
        default=None,
        description=(
            "Which provider served it, as recorded on the run. One model reached "
            "through two providers - Claude direct and through OpenRouter - is two rows."
        ),
    )
    runs: int
    tool_args_repaired: int = Field(
        default=0,
        description=(
            "Tool calls of these runs whose malformed arguments were repaired rather "
            "than retried - how often this model sends broken JSON"
        ),
    )


class LatencyMs(BaseSchema):
    """Started-to-finished percentiles over the window's finished runs.

    Null when nothing in the window has an `ended_at` - an honest "no answer
    yet", distinct from a fast zero.
    """

    p50: int | None
    p95: int | None


class ActiveUsers(BaseSchema):
    """How many members used an agent themselves, against how many there are.

    A count, deliberately not a table of names: adoption is answerable without
    shipping a surveillance table. A routine, a watch or a triggered workflow
    working in a member's name while they are away does not make them active, and
    an embedded widget's visitors are not its publisher.
    """

    active: int
    total_members: int


class ProviderCost(BaseSchema):
    """One provider's share of the window's model spend."""

    provider: str | None
    cost_usd: Decimal


class CostBlock(BaseSchema):
    """The window's whole bill, and the parts it is made of.

    `period_usd` is models **plus ingestion**, which is the same arithmetic
    `spend.organization_spend_since` measures a monthly cap on. It used to be
    models alone, so the dashboard's headline and the month-to-date line under
    it were two different definitions of cost sitting on one card with nothing
    saying so - on a deployment that indexes documents they simply disagreed.

    `model_usd`, `eval_usd`, `authoring_usd`, `background_usd` and `ingestion_usd`
    sum to it. They are separate fields rather than a computed split because
    ingestion is answered by a table of its own and a reader deciding where the
    money went should not have to subtract.

    `previous_period_usd` is the whole bill too, so the change against the last
    window compares like with like.

    `by_provider` splits everything but `ingestion_usd`, by the provider each run used
    itself. For the organization and for a group its rows are those of `GET /spend`.

    `eval_usd` is what eval runs, their judge and trying a workflow step on its cases
    cost - inside `period_usd`, because it is money spent, but outside `model_usd`,
    which is the agents' work as every other figure on the dashboard is.
    `authoring_usd` is what
    the platform's improvers cost - the authoring assistant proposing changes to
    agents, and the knowledge-gap classifier and drafter finding and filling what
    a knowledge base lacks: they run on the eval surface too, but are not
    measurement, so they are named apart from `eval_usd`. `background_usd` is what
    platform work cost: what the platform does on its own to look after people, such
    as preparing nightly suggestions, keeping their memory tidy, proposing follow-up
    questions and deciding whether a watched channel wants an answer, and a watch's
    checks that found nothing.

    The calendar month-to-date figure still lives on `GET /spend`: it
    reconciles against an invoice and must not move with a period filter.
    """

    period_usd: Decimal
    previous_period_usd: Decimal
    model_usd: Decimal
    eval_usd: Decimal
    authoring_usd: Decimal = Decimal(0)
    background_usd: Decimal = Decimal(0)
    ingestion_usd: Decimal
    by_provider: list[ProviderCost]


class ScopedRatingSummary(RatingSummary):
    """The rating summary's shape, bounded to a window and a scope.

    Same bones as the deployment-wide `GET /admin/ratings/summary` so the
    chart ports, plus the envelope saying which window and whose answers:
    `scope=org` is the organization's, `scope=own` the caller's own
    conversations. `ratings_by_day` stays sparse - days nobody rated are
    absent, as in the admin summary.
    """

    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    scope: Literal["org", "own"]


class VersionUsageRow(BaseSchema):
    """One published version's share of the window - the compare card's row.

    `agent_version_id` survives on runs after the version is deleted (the
    foreign key SET-NULLs), so a null id with a null number is "a deleted
    version" - kept as a row rather than dropped, because the runs happened.
    Ratings count thumbs given in the window on messages this version
    produced; a version that predates message-level version stamping shows
    zero rather than borrowing a neighbour's numbers.
    """

    agent_version_id: UUID | None
    version: int | None
    runs: int
    completed_runs: int
    partial_runs: int = 0
    p95_ms: int | None
    avg_cost_usd: Decimal | None
    like_count: int
    rating_count: int


class PersonUsageRow(BaseSchema):
    """One person's share of the window - the who-is-using-it card's row.

    Runs with no user behind them are excluded rather than collected into an
    "unattributed" row: a channel message from somebody with no account, and a
    run whose user was deleted (the foreign key SET-NULLs), both land in that
    bucket, and neither is a person this card can name. That exclusion is also
    what keeps the card consistent with the `active_users` count it sits
    under, which counts distinct non-null users over the same rows.

    `runs` and `last_run_at` are what the person did themselves. `automatic_runs` is
    the rest of the agent work in their name: routines, watches, table columns,
    workflows that started on their own and channel replies. The two add up to the
    person's runs with `source=conversation` in `GET /runs`. `cost_usd` is the cost
    of both; `background_usd` is what platform work for them cost, on top of
    `cost_usd`.
    Somebody with no use of their own, but with automatic runs or a cost, has a row
    last, with no runs and no date.

    Ordered by `runs`, deliberately not by cost - the same rows sorted by
    spend read as a league table, and the question the card answers is
    adoption. Cost rides along as a column because the alternative is the
    reader cross-referencing it by hand.
    """

    user_id: UUID
    email: str
    full_name: str | None
    runs: int
    automatic_runs: int = 0
    cost_usd: Decimal
    background_usd: Decimal = Decimal(0)
    last_run_at: datetime | None = None


class PeopleWithoutUse(BaseSchema):
    """People a window cost money who used no agent in it, all of them together.

    Over the whole window, however few rows `by_user` was asked for.
    """

    people: int
    cost_usd: Decimal


class HourCount(BaseSchema):
    """Runs started in one weekday-and-hour slot - the rhythm card's cell.

    `weekday` is Postgres' `dow`, so **0 is Sunday**; the client maps it onto
    whatever its locale calls the first day. Sparse: a slot nobody ever ran in
    is absent rather than present with a zero, because 168 rows of mostly
    nothing is a lot of envelope for an empty deployment.

    UTC, like every other bucket here. An organization spread across timezones
    reads its own rhythm shifted, which is the honest answer until a run
    records the zone it arrived from.
    """

    weekday: int
    hour: int
    runs: int


class UsageStats(BaseSchema):
    """The answer of `GET /stats/usage` - one envelope, sections per question.

    A composed request fills every `by_*` block plus `latency_ms` and `cost`;
    within it, `scope=org` carries `active_users` and `scope=own` carries
    `pending_approvals` instead - how many of the caller's runs are parked on
    somebody's decision, which answers "why is my agent stuck" for a member
    who cannot see the approval queue. A `group_by` request fills only its own
    section and leaves the composed blocks null: it is a different question
    about the same window, and computing eight answers nobody asked for would
    be waste dressed as consistency.
    """

    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    scope: Literal["org", "own"]
    total_runs: int | None = None
    previous_total_runs: int | None = None
    first_run_at: datetime | None = Field(
        default=None,
        description=(
            "When the first run this request's filter counts started, however far outside the "
            "window. Null when there has never been one, which `total_runs` of 0 cannot say."
        ),
    )
    by_day: list[DayCount] | None = None
    timeline: Timeline | None = None
    by_surface: list[SurfaceCount] | None = None
    by_agent: list[AgentCount] | None = None
    agents_on_duty: list[UUID] | None = Field(
        default=None,
        description=(
            "`scope=org` only: agents that are in use whether or not `by_agent` holds a run "
            "of theirs. Somebody's active watch runs on them, or the platform records its own "
            "work under them, as it does under AgenticOS"
        ),
    )
    by_status: list[StatusCount] | None = None
    partial_runs: int | None = Field(
        default=None,
        description=(
            "Of the runs counted `completed` in `by_status`, those whose answer is only "
            "part of what was asked. They stay in the `completed` count so the statuses "
            "still sum to `total_runs`; a card that reports clean completions subtracts them."
        ),
    )
    by_model: list[ModelCount] | None = None
    latency_ms: LatencyMs | None = None
    cost: CostBlock | None = None
    active_users: ActiveUsers | None = None
    pending_approvals: int | None = None
    automatic_runs: int | None = Field(
        default=None,
        description=(
            "Only in one person's window: what agents did in their name without them "
            "starting it, such as routines and watches. `total_runs` leaves it out"
        ),
    )
    agent_id: UUID | None = None
    by_version: list[VersionUsageRow] | None = None
    by_user: list[PersonUsageRow] | None = None
    people_without_use: PeopleWithoutUse | None = Field(
        default=None,
        description=(
            "With `group_by=user`: how many people agents or the platform worked for in "
            "the window without them using an agent themselves, and what that cost"
        ),
    )
    by_hour: list[HourCount] | None = None


class AgentAttention(BaseSchema):
    """One agent with something to look at in the window.

    Counts only: the answers, runs and results behind them stay behind each
    one's own gate.

    Attributes:
        agent_id: The agent.
        name: Its name.
        rated_down: Answers of its runs in the window somebody rated down, each
            counted once - only the runs improving it reads as evidence, and only
            of the version its default environment serves now.
        failed_runs: Those runs that failed, ran out of budget or were stopped in
            a loop - not an eval's, a test's or a delegate's, and not an earlier
            version's.
        failing_suites: Its active eval suites whose latest result alerts its owner -
            anything but a pass, as `EvalSuiteResultStatus.alerting` says.
        can_edit: Whether the caller may edit it, a grant included - where Improve is offered.
    """

    agent_id: UUID
    name: str
    rated_down: int
    failed_runs: int
    failing_suites: int
    can_edit: bool


class AgentAttentionList(BaseSchema):
    """The agents that need attention in a window, those with the most first."""

    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    items: list[AgentAttention]
