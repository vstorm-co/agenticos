"""Cost tracking and budget enforcement.

An agent platform without a hard spending limit is a platform nobody puts a
credit card behind. Two mechanisms, deliberately separate:

*Accounting* - :class:`SpendLedger` records what a run consumed, in tokens and
in dollars, so the cost dashboard has something to read and a monthly total has
something to sum. One ledger per run, whatever the run built: a delegate records
into the ledger of the run that started it, which is what makes the parent's cap
see a delegate's spend before the parent's next request. Each entry is stamped
with the delegation that made it (:func:`booked_to`), so "what did the run cost"
and "what did this delegate cost" are both answerable off one set of prices.

*Enforcement* - :class:`BudgetGuard` is a capability that refuses to issue a
model request once a limit is reached. It stops the run rather than warning
about it, because a warning nobody reads is how a runaway loop spends a month's
budget in an afternoon.

Enforcement happens *before* each request, not after. Checking afterwards means
the request that broke the budget was already paid for, and a loop can overshoot
by one expensive call every time.

Validated provider-reported USD costs take precedence over the `genai-prices`
snapshot. Without one, the snapshot handles tiers and cached tokens. A model
neither source can price is recorded at zero with a warning and flags the run's
total as a floor.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Mapping
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

import anyio
from genai_prices import calc_price
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability, WrapModelRequestHandler
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage, RunUsage, UsageLimits

from app.agents.model_resolver import PROFILE_PRICED_GATEWAYS, otari_price_identity
from app.core.currency import difference_usd, sum_usd
from app.core.exceptions import BadRequestError
from app.schemas.token_pricing import TokenPricing

logger = logging.getLogger(__name__)


class BudgetScope(StrEnum):
    """Which cap bound, as something other than a sentence.

    The two are answerable by different people and the alert for each goes to a
    different audience: an agent's cap is its author's to raise, the
    organization's is not and stops every agent in it. That distinction used to
    exist only inside the human-readable message, so telling them apart meant
    matching a prefix on the string a person reads - which is a decision about
    who gets mailed, resting on the wording of an error.
    """

    AGENT = "agent"
    HOUR = "hour"
    """The agent's share of its month in one clock hour, binding unattended runs (#3959)."""
    GROUP = "group"
    """A department's month, across every agent its members run (#2072)."""
    ORGANIZATION = "organization"
    RUN = "run"
    """One run's own ceiling, set by whoever started it - a workflow step's
    `max_cost_usd`. Metered against this run's ledger, never a period."""

    @property
    def label(self) -> str:
        """How the refusal names it to the person reading it."""
        return _SCOPE_LABELS[self]


_SCOPE_LABELS = {
    BudgetScope.AGENT: "Agent monthly",
    BudgetScope.HOUR: "Agent hourly",
    BudgetScope.GROUP: "Department monthly",
    BudgetScope.ORGANIZATION: "Organization monthly",
    BudgetScope.RUN: "This run's",
}


def usd(amount: Decimal) -> str:
    """Dollars to the cent, or to as many places as it takes not to read as nothing.

    A sub-cent limit beside a spend of `$0.0008` reads as `$0.00` to the cent,
    which says the limit is zero when it is not. Four places hold most such
    limits; six, the column's own precision, hold the rest.
    """
    if Decimal(0) < amount < Decimal("0.0001"):
        return f"${amount:.6f}"
    if Decimal(0) < amount < Decimal("0.01"):
        return f"${amount:.4f}"
    return f"${amount:.2f}"


class BudgetExceeded(Exception):
    """Raised when a run would spend past its limit.

    Not an `AppException`: it is raised inside a model request, propagates out
    of the agent run, and the surface decides how to present it - an error event
    on a WebSocket, a failed row in run history, a message in Slack.
    """

    def __init__(
        self,
        *,
        limit_usd: Decimal,
        spent_usd: Decimal,
        scope: BudgetScope,
        subject: str | None = None,
    ) -> None:
        self.limit_usd = limit_usd
        self.spent_usd = spent_usd
        self.scope = scope
        self.subject = subject
        # A person can sit in several capped departments, so "Department monthly"
        # alone would not say whose cap to go and ask about.
        label = f"{subject} department monthly" if subject else scope.label
        super().__init__(
            f"{label} budget exhausted: ${spent_usd:.4f} spent of {usd(limit_usd)} limit"
        )


UNMETERED_PROVIDERS = frozenset(
    {
        "github_copilot",
        "github-copilot",
        "openai_chatgpt",
        "openai-chatgpt",
        "native-codex",
        "native-claude_code",
        "native-external",
        "kimi_code",
        "alibaba_coding_plan",
        "opencode_go",
        "ollama_cloud",
        "cliproxyapi",
        "subscription_accounts",
        "nous_portal",
        "chutes",
        "synthetic",
    }
)


def price_request(
    usage: RequestUsage | RunUsage,
    model_name: str,
    provider: str | None,
    *,
    custom_pricing: TokenPricing | None = None,
    exchange_rates: Mapping[str, Decimal] | None = None,
) -> Decimal | None:
    """What one model request cost, or `None` if the model is not priced.

    A profile override takes precedence, including an explicit zero. Without
    one, uses a validated provider-reported USD amount when available, otherwise
    delegates to `genai-prices`, which Pydantic maintains and which the
    Pydantic AI stack already depends on. This used to be a hand-written table
    of nine models, and the table was wrong: Gemini 2.5 Pro charges
    $1.25/1M below a 200k-token context and $2.50 above it, so every
    long-context run was reported at half what it cost - and the budget that is
    supposed to stop a runaway loop let it run twice as far. A flat
    dollars-per-million table cannot express that at all, and no amount of care
    in maintaining it would have.

    The same applies to cached and audio tokens, which the table ignored:
    cache reads are a fraction of the input price and were being billed at full
    rate. `RunUsage` is accepted alongside `RequestUsage` because it carries
    the same counts summed over a whole run, which is the granularity a caller
    without a per-request hook - the image describer - can report at.
    `RequestUsage` is handed over as-is - Pydantic AI declares it an
    implementation of `genai_prices.types.AbstractUsage` for exactly this, and
    copying the counts into a second object would only create somewhere for the
    two conventions to disagree about whether `input_tokens` includes the
    cached ones. It does. For aggregated billed usage, native `cost` is retained
    alongside a numeric reported-request counter; arbitrary Decimal extras are
    not accumulated by the SDK.

    Prices come from the snapshot bundled with the package. Nothing here
    reaches the network - a self-hosted deployment should not phone home
    because somebody ran an agent. Refreshing the snapshot is a dependency
    bump, which is a change someone reviews.

    Args:
        usage: Token counts for the request, as the provider reported them.
        model_name: The model as the *response* named it, which is what was
            actually billed - not what the profile asked for.
        provider: The resolved profile's provider, as a hint. A run that fell
            back to another provider reports a model this hint does not match,
            so resolution is retried without it rather than mispricing.
    """
    if custom_pricing is not None:
        return custom_pricing.usd_cost(usage, exchange_rates)
    if _profile_requests(usage, "profile_priced_requests"):
        native = usage.cost
        return (
            native if isinstance(native, Decimal) and native.is_finite() and native >= 0 else None
        )
    if _profile_requests(usage, "profile_unpriced_requests"):
        return None
    if provider in UNMETERED_PROVIDERS:
        # Subscription allowances have no verified per-token USD contract.
        return None
    if (reported := _provider_reported_cost(usage)) is not None:
        return reported
    if _profile_requests(usage, "provider_unpriced_requests"):
        return None
    for name, provider_id in _price_lookups(model_name, provider):
        try:
            return calc_price(usage, name, provider_id=provider_id).total_price
        except LookupError:
            continue
        except ValueError:
            logger.warning("Refused to price %s from usage %r", model_name, usage)
            return None
    return None


def _profile_requests(usage: RequestUsage | RunUsage, field: str) -> int:
    count = getattr(usage, field, 0)
    return count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0


def _reported_requests(usage: RequestUsage | RunUsage) -> int:
    count = getattr(usage, "provider_reported_requests", 0)
    return count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0


def _provider_reported_cost(usage: RequestUsage | RunUsage) -> Decimal | None:
    reported = getattr(usage, "provider_reported_cost_usd", None)
    if isinstance(reported, Decimal) and reported.is_finite() and reported >= 0:
        return reported
    native = usage.cost
    if (
        _reported_requests(usage)
        and isinstance(native, Decimal)
        and native.is_finite()
        and native >= 0
    ):
        return native
    return None


def _price_lookups(model_name: str, provider: str | None) -> list[tuple[str, str | None]]:
    """Where to look for a price, most specific first.

    The name as billed, under the profile's provider and then under any. Then,
    for an aggregator's `vendor/model`, the vendor's own entry: OpenRouter
    passes the vendor's price through, and the snapshot lists a model under its
    vendor well before it lists every aggregator's spelling of it -
    `anthropic/claude-sonnet-5.5` was unpriced, so every request through it was
    booked at $0 and no budget could stop the run. The vendor spells a version
    with dashes where the aggregator uses a dot, so both are tried.

    OpenRouter also answers to an OpenAI model's bare name, which is how the
    embedding catalog spells its models there, so a bare name through it is
    priced as OpenAI's own; without a vendor the snapshot cannot place an
    embedding model at all, and every knowledge search was booked at $0.
    """
    if provider in PROFILE_PRICED_GATEWAYS:
        # A gateway can charge a markup or choose a route at a different rate.
        # The model maker's price does not establish the rate the gateway bills.
        return []
    if provider == "otari":
        identity = otari_price_identity(model_name)
        if identity is None:
            return []
        vendor, bare = identity
        return [(name, vendor) for name in dict.fromkeys((bare, bare.replace(".", "-")))]
    lookups: list[tuple[str, str | None]] = [(model_name, provider), (model_name, None)]
    vendor, slash, bare = model_name.partition("/")
    if slash:
        lookups += [(name, vendor) for name in dict.fromkeys((bare, bare.replace(".", "-")))]
    elif provider == "openrouter":
        lookups.append((model_name, "openai"))
    # OpenRouter adds a release suffix and calls the upstream vendor `mistralai`.
    # Resolve this published embedding id to the snapshot entry, without guessing
    # prices for other dated models.
    if model_name == "mistralai/mistral-embed-2312":
        lookups.append(("mistral-embed", "mistral"))
    return lookups if provider else lookups[1:]


@dataclass
class SpendEntry:
    """What one model request consumed, and which agent in the run consumed it."""

    model_name: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    priced: bool
    provider_reported: bool = False
    """Whether this entry includes a provider bill rather than only catalog prices."""
    cache_read_tokens: int = 0
    """Of `input_tokens`, those served from the provider's cache - priced lower."""
    cache_write_tokens: int = 0
    """Of `input_tokens`, those written to the provider's cache - priced higher."""

    delegation: str | None = None
    """The delegation whose agent issued this request, or `None` for the run's own.

    Stamped from :func:`booked_to` at the moment the entry is recorded, which is
    the only moment the answer is available: a run has one ledger and every agent
    in the tree records into it, so by the time anyone reads the ledger back there
    is nothing on an entry to say who made it.

    The innermost delegation, not the outermost - a delegate's own delegate sets
    the attribution again, so a grandchild's requests are stamped with the
    grandchild. That is what keeps a mid-tree delegate's share from containing its
    own delegates' spend, which is the same money its delegates' rows already
    record (agenticos#180).

    This is the *panel* attribution: :meth:`SpendLedger.share_of` reads it, and a
    delegation panel shows an agent only what its own requests cost. It is not what
    a monthly total is summed off - see :attr:`billed_to`.
    """

    billed_to: str | None = None
    """Which agent-row this request bills to, or `None` for the run's own agent.

    A *second* attribution beside :attr:`delegation`, because the two answer
    different questions and diverge for exactly one shape. `delegation` is the
    innermost delegation - what the panel shows. `billed_to` is the nearest
    delegation with an `agent_runs` row of its own, which is the nearest *published*
    delegate: an inline specialist has no row, so its spend has to land in some
    row's month, and the honest one is its published ancestor's (agenticos#228).

    They are equal for every request a published delegate makes on its own account,
    and they differ only under an inline specialist: its entry is stamped
    `delegation=<the specialist>` so its panel keeps its own share, and
    `billed_to=<the published ancestor>` so its spend still reaches a month. Stamped
    from :func:`booked_to`, which advances `billed_to` only across a delegation that
    has its own row and leaves an inline one inheriting its ancestor's.

    `None` - the run's own agent - is what the top-level run row already sums as the
    whole ledger, so an inline specialist directly under the run's own agent needs
    no delegated row: :meth:`SpendLedger.billed_share_of` never reads `None`.
    """

    custom_pricing: bool = False
    """Whether a profile override supplied this entry, including invalid usage."""

    booked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    """When the request was booked: what puts it inside or outside a period cap's
    window, such as the hourly breaker's (#3959 review). A resumed run's opening
    balance carries the moment it parked."""

    counts_toward_cap: bool = True
    """Whether a dollar cap is supposed to count this entry.

    A remote A2A call is billed on the other system's account, and a coding agent
    on the person's own computer on theirs, so neither spends anything a cap
    counts. Both are still booked unpriced, which keeps the run's cost a floor,
    but they must not make the cap unenforceable (#4501).
    """


@dataclass(frozen=True)
class SpendShare:
    """What one agent in a run booked into the run's single ledger.

    A share rather than a delta. The obvious way to describe a delegation's cost is
    what the shared total grew by while it ran, and it is wrong twice over: a
    background delegation is settled when it is next polled, so everything the
    parent spent in between lands on the child, and a mid-tree delegate's window
    contains what its own delegates spent, which their rows record again.

    The defaults are the honest answer where nothing is metering - a preview, or a
    unit test - rather than a cost nobody measured.
    """

    cost_usd: Decimal = Decimal(0)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    has_unpriced_models: bool = False
    """Whether any request in this share went unpriced - the cost is then a floor.

    Named as :attr:`SpendLedger.has_unpriced_models` is, because it is the same
    question asked of part of the ledger rather than all of it. What differs is the
    answer: an unpriced parent makes the *run's* total a floor and says nothing
    about a delegate that ran on a priced model.
    """


@dataclass
class SpendLedger:
    """Accumulated cost for a single run.

    Held per run rather than per agent: a run is the unit a user waits on, the
    unit that can be cancelled, and the unit whose cost is worth showing next to
    its transcript.
    """

    run_id: UUID | None = None
    agent_id: UUID | None = None
    organization_id: UUID | None = None
    entries: list[SpendEntry] = field(default_factory=list)

    @property
    def total_usd(self) -> Decimal:
        return sum_usd(entry.cost_usd for entry in self.entries)

    def total_since(self, moment: datetime) -> Decimal:
        """What the entries booked at or after `moment` cost."""
        return sum_usd(entry.cost_usd for entry in self.entries if entry.booked_at >= moment)

    @property
    def input_tokens(self) -> int:
        return sum(entry.input_tokens for entry in self.entries)

    @property
    def output_tokens(self) -> int:
        return sum(entry.output_tokens for entry in self.entries)

    @property
    def cache_read_tokens(self) -> int:
        """Of :attr:`input_tokens`, those read from the provider's cache (#2170)."""
        return sum(entry.cache_read_tokens for entry in self.entries)

    @property
    def cache_write_tokens(self) -> int:
        """Of :attr:`input_tokens`, those written to the provider's cache (#2170)."""
        return sum(entry.cache_write_tokens for entry in self.entries)

    @property
    def has_unpriced_models(self) -> bool:
        """Whether any request could not be priced - the total is then a floor."""
        return any(not entry.priced for entry in self.entries)

    @property
    def has_unpriced_cap_usage(self) -> bool:
        """Whether unpriced usage a dollar cap counts makes that cap unenforceable.

        Off-cap entries such as a remote A2A call still mark
        :attr:`has_unpriced_models`, because the run's total is a floor. They do
        not belong here: the cap never counted that spend, so a later priced
        request can still be checked against what the cap does count.
        """
        return any(not entry.priced and entry.counts_toward_cap for entry in self.entries)

    def share_of(self, delegation: str) -> SpendShare:
        """What one delegation booked into this ledger, and nothing else.

        The same numbers the run's own total is made of, filtered rather than
        recomputed: one price per request, looked up once, so a delegation's cost
        and the run's cost cannot disagree about what a request cost. That is the
        property a second pricing path - `TaskHandle.usage` priced again on the way
        past - would give up, and `BudgetGuard.for_delegate` exists because pricing
        the same request twice through two catalogs is exactly how a run gets
        under-reported.

        Exact in every mode and at every depth, because attribution is stamped when
        the request is recorded rather than inferred from when the delegation was
        looked at. Zero for a delegation that made no request of its own - a
        delegate the library refused, or one whose whole job was to delegate
        further.

        Filtered on :attr:`SpendEntry.delegation`, the innermost stamp - so this is
        the *panel* number, an agent's own requests and not its inline specialists'.
        What a monthly total is summed off is :meth:`billed_share_of`.
        """
        return self._share_where(lambda entry: entry.delegation == delegation)

    def billed_share_of(self, billed_to: str) -> SpendShare:
        """What bills to one published delegate's row: its own spend and its inline
        specialists'.

        Filtered on :attr:`SpendEntry.billed_to` rather than
        :attr:`SpendEntry.delegation`, which is the whole of the difference. An
        inline specialist's entry is stamped to the specialist for the panel and to
        its nearest published ancestor for the row, so this share is the one that
        makes the ancestor's month whole again without inventing a row for the
        specialist (agenticos#228). For a published delegate with no inline
        specialist below it the two shares are identical.

        Only ever asked of a delegation that has a row - a published delegate - so
        `None` (the run's own agent) is not a key here: its spend is the whole
        ledger the top-level run row already carries.
        """
        return self._share_where(lambda entry: entry.billed_to == billed_to)

    def _share_where(self, matches: Callable[[SpendEntry], bool]) -> SpendShare:
        """The share of the ledger the matching entries make up.

        One summation for both attributions, so the panel number and the row number
        are the same arithmetic over a different filter and cannot drift in how they
        add tokens or decide `has_unpriced_models`.
        """
        mine = [entry for entry in self.entries if matches(entry)]
        return SpendShare(
            cost_usd=sum_usd(entry.cost_usd for entry in mine),
            input_tokens=sum(entry.input_tokens for entry in mine),
            output_tokens=sum(entry.output_tokens for entry in mine),
            cache_read_tokens=sum(entry.cache_read_tokens for entry in mine),
            cache_write_tokens=sum(entry.cache_write_tokens for entry in mine),
            has_unpriced_models=any(not entry.priced for entry in mine),
        )

    def book(self, entry: SpendEntry) -> SpendEntry:
        """Add one entry to the ledger, attributed to whatever is spending here.

        The only way in, so there is exactly one place attribution is stamped. An
        entry appended around this is an entry that belongs to the run's own agent
        whoever made it - which is how a delegate's requests came to be counted as
        the parent's, and how they would be again.

        A copy rather than the caller's object: `record` builds a fresh entry, but a
        caller with an entry of its own - a resumed run's opening balance - would
        otherwise have that object mutated by being booked.

        Both attributions are stamped here, from the two context variables
        :func:`booked_to` sets together: `delegation` for the panel and `billed_to`
        for the row. Stamping them anywhere but the one way in is how a delegate's
        spend came to be counted as the parent's, and how it would be again.
        """
        booked = replace(entry, delegation=_booked_to.get(), billed_to=_billed_to.get())
        self.entries.append(booked)
        observed = _observed.get()
        if observed is not None:
            observed.append(booked)
        return booked

    def record(
        self,
        model_name: str,
        usage: RequestUsage | RunUsage,
        provider: str | None = None,
        *,
        custom_pricing: TokenPricing | None = None,
        counts_toward_cap: bool = True,
    ) -> SpendEntry:
        cost = price_request(usage, model_name, provider, custom_pricing=custom_pricing)
        reported = (
            None
            if provider in {"github_copilot", "github-copilot"}
            else _provider_reported_cost(usage)
        )
        custom_requests = _profile_requests(usage, "profile_priced_requests")
        custom_unpriced = _profile_requests(usage, "profile_unpriced_requests")
        reported_requests = _reported_requests(usage)
        incomplete = (
            custom_unpriced > 0
            or _profile_requests(usage, "provider_unpriced_requests") > 0
            or (0 < custom_requests + reported_requests < usage.requests)
        )
        if cost is None:
            logger.warning("No price for model %s - run cost will be under-reported", model_name)
        elif incomplete:
            logger.warning(
                "Aggregated usage contains requests without reported prices - run cost is partial"
            )
        return self.book(
            SpendEntry(
                model_name=model_name,
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cost_usd=cost if cost is not None else Decimal(0),
                priced=cost is not None and not incomplete,
                custom_pricing=custom_requests + custom_unpriced > 0,
                provider_reported=reported is not None and custom_requests + custom_unpriced == 0,
                # The split the price was computed from, kept so a run can be
                # reconciled with a provider's console (#2170).
                cache_read_tokens=usage.cache_read_tokens or 0,
                cache_write_tokens=usage.cache_write_tokens or 0,
                counts_toward_cap=counts_toward_cap,
            )
        )

    def record_cost(self, model_name: str, cost_usd: Decimal | None) -> SpendEntry:
        """Book a call priced by the unit rather than by the token.

        Speech is sold per character and video per second (#2259, #2260), and
        `genai-prices` lists neither, so the caller prices the call from its own
        catalog and books the amount here. No tokens are recorded because none
        were billed. `None` is a call the catalog could not price: it is booked at
        zero and flags the run's total as a floor, as an unpriced model is.
        """
        if cost_usd is None:
            logger.warning("No price for %s - run cost will be under-reported", model_name)
        return self.book(
            SpendEntry(
                model_name=model_name,
                input_tokens=0,
                output_tokens=0,
                cost_usd=cost_usd if cost_usd is not None else Decimal(0),
                priced=cost_usd is not None,
            )
        )


_booked_to: ContextVar[str | None] = ContextVar("spend_booked_to", default=None)
"""Which delegation the spend in this task belongs to, if it belongs to one.

Read by :meth:`SpendLedger.record` rather than passed to it, for the reason
:func:`metered_by` is a context variable too: the guard that records a request is
built per agent, while the delegation that is running is per *task* - a fan-out of
three runs three delegations in three asyncio tasks against one guard.

The *innermost* delegation, and what the panel is read off (:meth:`share_of`).
"""

_billed_to: ContextVar[str | None] = ContextVar("spend_billed_to", default=None)
"""Which agent-row the spend in this task bills to, if it bills to a delegate's.

The companion to :data:`_booked_to`, and it advances only across a delegation with
a row of its own - a published delegate. An inline specialist leaves it pointing at
whatever it was, which is its nearest published ancestor, so the specialist's spend
lands in that ancestor's month while `_booked_to` still names the specialist for its
panel (agenticos#228). `None` is the run's own agent, whose row is the whole ledger.
"""


@contextmanager
def booked_to(delegation: str, *, has_own_row: bool) -> Generator[None]:
    """Attribute what is metered inside this block to one delegation.

    Opened around the tool call that starts a delegation, which is what makes it
    reach both kinds. A `sync` delegation runs inside the block. A background one
    is an `asyncio.Task` created inside it, and `asyncio` copies the current
    context into every task - so the whole of that delegation, including its own
    nested delegations and whatever their tools embed, is booked to it long after
    the block has closed in the caller.

    Nested rather than exclusive: a delegate's own delegation sets this again, so
    the innermost one wins and each level is attributed only what it spent itself.

    Two attributions are set together, because a request has to answer two
    questions at once - which panel, and which month. `delegation` is always the
    innermost, for the panel. `has_own_row` says whether this delegation is a
    published delegate (one with its own `agent_runs` row): if it is, its spend
    bills to itself; if it is an inline specialist, it has no row, so what is
    metered here bills to its nearest published ancestor - whatever was billed here
    already. Setting them together is the point - any window in which only one held
    would attribute a request to a panel and a month that disagree.
    """
    billed = delegation if has_own_row else _billed_to.get()
    booked_token = _booked_to.set(delegation)
    billed_token = _billed_to.set(billed)
    try:
        yield
    finally:
        _billed_to.reset(billed_token)
        _booked_to.reset(booked_token)


_active_ledger: ContextVar[SpendLedger | None] = ContextVar("active_spend_ledger", default=None)


_observed: ContextVar[list[SpendEntry] | None] = ContextVar("observed_spend", default=None)


def ambient_run() -> tuple[UUID | None, UUID | None]:
    """The trusted organization and run paying for the current model request."""
    ledger = _active_ledger.get()
    return (ledger.organization_id, ledger.run_id) if ledger else (None, None)


@contextmanager
def observe_spend() -> Generator[list[SpendEntry]]:
    """Collect just this task's receipts, including calls from a copied thread context.

    A search outside a billable run still needs its usage for Activity. Its temporary
    ledger is never persisted as spend.
    """
    entries: list[SpendEntry] = []
    token = _observed.set(entries)
    try:
        with metered_by(_active_ledger.get() or SpendLedger()):
            yield entries
    finally:
        _observed.reset(token)


@contextmanager
def metered_by(ledger: SpendLedger) -> Generator[None]:
    """Attribute ambient model usage inside this block to `ledger`.

    Exists for spend the request wrapper cannot see. Embedding calls go through
    a process-global service that serves every run and every ingestion job at
    once - it cannot take a ledger as a parameter without threading a billing
    argument through the whole retrieval stack, and it cannot hold one as state
    without concurrent callers writing into each other's totals. A context
    variable is the mechanism built for exactly this: it travels with the task
    (and into `to_thread`, which copies the context), so whatever the block
    embeds is booked to the run - or the ingestion job - that asked for it.
    """
    token = _active_ledger.set(ledger)
    try:
        yield
    finally:
        _active_ledger.reset(token)


_active_guard: ContextVar[BudgetGuard | None] = ContextVar("active_budget_guard", default=None)
"""The guard whose caps an ambient call inside this block must re-check.

The companion to :data:`_active_ledger`. A ledger says *where* ambient spend is
booked; a guard says *whether* it may be spent at all. Both are context variables
for the same reason: the run that owns them is one task, while the ambient call
that must consult them - a system reminder, a compaction summary - runs deeper in
the same task tree and cannot be handed the guard as an argument through the
library it borrows.
"""


@contextmanager
def guarded_by(guard: BudgetGuard) -> Generator[None]:
    """Let code outside the request wrapper ask whether the budget is spent.

    The sibling of :func:`metered_by`, and it exists for the same gap read from
    the other end. `metered_by` books what a capability's own model calls cost;
    this is what lets one *refuse* before making them. `BudgetGuard` checks
    inside `wrap_model_request`, which only wraps the host agent's requests - a
    capability that runs its own `Agent` (a browse deciding its next step, a
    compaction summary) goes nowhere near it, so an exhausted budget stopped the
    turn's next request and not the twenty-five the tool was about to make.
    """
    token = _active_guard.set(guard)
    try:
        yield
    finally:
        _active_guard.reset(token)


def require_ambient_price(
    provider: str,
    model_name: str,
    *,
    custom_pricing: TokenPricing | None = None,
    exchange_rates: Mapping[str, Decimal] | None = None,
    price_per_request: Decimal | None = None,
) -> None:
    """Refuse a price-dependent provider request when a USD ceiling cannot be enforced.

    Called by providers whose new model IDs have no reviewed price snapshot.
    Uncapped runs keep the existing partial-cost accounting contract.
    Unpriced usage that a cap does not count, such as a remote A2A call billed
    on another system's account, does not make the ceiling unenforceable.
    """
    guard = _active_guard.get()
    if guard is None or not guard.limits:
        return
    probe = RequestUsage(input_tokens=1, output_tokens=1)
    if custom_pricing is not None:
        # Input includes cached tokens. Probe one token in each billing category.
        probe = RequestUsage(
            input_tokens=3, output_tokens=1, cache_read_tokens=1, cache_write_tokens=1
        )
    if guard.ledger.has_unpriced_cap_usage or (
        price_per_request is None
        and price_request(
            probe,
            model_name,
            provider,
            custom_pricing=custom_pricing,
            exchange_rates=exchange_rates,
        )
        is None
    ):
        raise BadRequestError(
            message="This request cannot enforce the active dollar budget because its price is unknown or earlier usage is unpriced. Choose a priced model and start a new run.",
            details={"provider": provider, "model": model_name},
        )


async def assert_ambient_budget() -> None:
    """Refuse the caller's own model request if the run has reached a ceiling.

    A no-op where nothing is counting - a preview, a test, the CLI - for the
    reason :func:`record_ambient_usage` is: a capability should not refuse to
    work because nobody is billing.

    Raises:
        BudgetExceeded: A ceiling this run is under has been reached.
    """
    guard = _active_guard.get()
    if guard is not None:
        await guard.assert_within_budget()


def record_ambient_usage(
    model_name: str,
    usage: RequestUsage | RunUsage,
    provider: str | None = None,
    *,
    custom_pricing: TokenPricing | None = None,
    counts_toward_cap: bool = True,
) -> None:
    """Book one model call to whichever ledger is active, if any is.

    Callers that meter (an agent run, an ingestion job) open a
    :func:`metered_by` block; callers that have nothing to bill - the CLI, a
    warmup - simply have no active ledger, and the call is a no-op rather than
    an error. Silence is deliberate: an embedding provider should not refuse to
    embed because nobody is counting.

    `counts_toward_cap` is false for work billed to an account other than the
    organization's - see :attr:`SpendEntry.counts_toward_cap`.
    """
    ledger = _active_ledger.get()
    if ledger is not None:
        ledger.record(
            model_name,
            usage,
            provider,
            custom_pricing=custom_pricing,
            counts_toward_cap=counts_toward_cap,
        )


def record_ambient_cost(model_name: str, cost_usd: Decimal | None) -> None:
    """Book a unit-priced call to whichever ledger is active, if any is.

    The counterpart of :func:`record_ambient_usage` for a call the caller priced
    itself - see :meth:`SpendLedger.record_cost`. A no-op where nothing is
    metering, for the same reason.
    """
    ledger = _active_ledger.get()
    if ledger is not None:
        ledger.record_cost(model_name, cost_usd)


async def can_afford_ambient_call(cost_usd: Decimal = Decimal(0)) -> bool:
    """Whether an auxiliary model call may be made under the active guard.

    `True` when no guard is active - a preview, the CLI, an ingestion warmup -
    so those paths keep the unchanged behaviour of spending whatever they need.
    Under a run's guard it defers to :meth:`BudgetGuard.can_afford_next_request`,
    so an ambient call is refused before it spends past a cap the way a real
    request would be (agenticos#1808). The caller degrades to its own model-free
    fallback rather than raising the run.

    Args:
        cost_usd: What the call is known to cost before it is made - a clip of
            speech or video priced from its length. Zero, the default, is the
            token-billed call nobody can price in advance, which is refused only
            once a cap is already reached.
    """
    guard = _active_guard.get()
    if guard is None:
        return True
    return await guard.can_afford_next_request(cost_usd)


@asynccontextmanager
async def ambient_call_admission(
    cost_usd: Decimal = Decimal(0), *, wait_seconds: float
) -> AsyncGenerator[bool]:
    """Admit an auxiliary model call under the active guard, if any.

    Yields `True` when no guard is active, for the reason
    :func:`can_afford_ambient_call` does. Under a run's guard it is
    :meth:`BudgetGuard.ambient_admission`: concurrent calls hold their estimated
    cost until they settle, so a fan-out cannot spend past a cap one request per
    sibling.
    """
    guard = _active_guard.get()
    if guard is None:
        yield True
        return
    async with guard.ambient_admission(cost_usd, wait_seconds=wait_seconds) as admitted:
        yield admitted


def reserved_limits(limits: UsageLimits | None) -> UsageLimits | None:
    """The run's limits with one request held back for an ambient call's own request.

    An ambient call runs after the parent request already cleared its own limit
    check, so a nested run spending the last slot would let that approved request
    push the run one past `request_limit`. Holding the slot back makes the nested
    run raise first; the caller falls back to its model-free path, which costs no
    request, and the budget holds.
    """
    if limits is None or limits.request_limit is None:
        return limits
    return replace(limits, request_limit=max(0, limits.request_limit - 1))


@contextmanager
def metered_nested_run(usage: RunUsage, model_name: str | None) -> Generator[RunUsage]:
    """A private usage for a nested ambient run, booked concurrency-safely.

    Yields a *copy* of `usage` for the nested `Agent.run` to spend into, and folds
    only that run's own spend back into the shared `usage` on exit. The obvious
    alternative - letting the nested run spend into the shared `ctx.usage` and
    booking the snapshot/delta around it - double-counts under a concurrent
    fan-out: two ambient runs sharing one `ctx.usage` each read the other's
    increments inside their own before/after window and book the sum twice
    (agenticos#1811). Spending into a private copy makes each run's delta its own.

    The copy carries the run's running totals, so :func:`reserved_limits` and the
    request, token and cost caps still meter the nested run against where the run
    already is rather than from zero. On exit the own-spend is added to the shared
    `usage` and booked once through :func:`record_ambient_usage`; a run that spent
    nothing books nothing. With `model_name` `None` the caller books each response
    itself - a model behind fallbacks has no one name a price is found under.
    """
    private = copy(usage)
    start = copy(private)
    try:
        yield private
    finally:
        own = private - start
        if own != RunUsage():
            usage.incr(own)
            if model_name is not None:
                record_ambient_usage(model_name, own)


@dataclass(frozen=True)
class UsageSnapshot:
    """The token counts, billed USD and provenance before a nested model call."""

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost: Decimal | None
    requests: int
    reported_requests: int
    profile_priced_requests: int = 0
    profile_unpriced_requests: int = 0
    unmeasured_requests: int = 0
    provider_unpriced_requests: int = 0


def usage_counts(usage: RunUsage) -> UsageSnapshot:
    """Snapshot counts and cost before a nested call mutates the shared usage.

    Native `cost` and the reported-request counter survive the SDK's aggregation,
    unlike a request's arbitrary decimal metadata. Keeping both allows the delta
    to book billed USD without treating a mixed, partly unpriced run as complete.
    """
    return UsageSnapshot(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        cost=usage.cost,
        requests=usage.requests,
        reported_requests=_reported_requests(usage),
        profile_priced_requests=_profile_requests(usage, "profile_priced_requests"),
        profile_unpriced_requests=_profile_requests(usage, "profile_unpriced_requests"),
        unmeasured_requests=usage.unmeasured_requests,
        provider_unpriced_requests=_profile_requests(usage, "provider_unpriced_requests"),
    )


def usage_delta(before: UsageSnapshot, usage: RunUsage) -> RunUsage | None:
    """What a nested call added, including billed USD and its provenance.

    Returns `None` when nothing changed. An unchanged cost can still be a real
    zero-cost response: a new reported-request counter distinguishes that from
    a response whose cost was omitted.
    """
    after = usage_counts(usage)
    if after == before:
        return None
    reported_requests = after.reported_requests - before.reported_requests
    profile_priced = after.profile_priced_requests - before.profile_priced_requests
    profile_unpriced = after.profile_unpriced_requests - before.profile_unpriced_requests
    provider_unpriced = after.provider_unpriced_requests - before.provider_unpriced_requests
    cost = (
        difference_usd(after.cost, before.cost or Decimal(0))
        if after.cost is not None
        and (after.cost != before.cost or reported_requests > 0 or profile_priced > 0)
        else None
    )
    delta = RunUsage(
        input_tokens=after.input_tokens - before.input_tokens,
        output_tokens=after.output_tokens - before.output_tokens,
        cache_read_tokens=after.cache_read_tokens - before.cache_read_tokens,
        cache_write_tokens=after.cache_write_tokens - before.cache_write_tokens,
        requests=after.requests - before.requests,
        unmeasured_requests=after.unmeasured_requests - before.unmeasured_requests,
        cost=cost,
    )
    if reported_requests > 0:
        setattr(delta, "provider_reported_requests", reported_requests)  # noqa: B010 - SDK extra usage counter
    if profile_priced > 0:
        setattr(delta, "profile_priced_requests", profile_priced)  # noqa: B010 - SDK usage counter
    if profile_unpriced > 0:
        setattr(delta, "profile_unpriced_requests", profile_unpriced)  # noqa: B010 - SDK usage counter
    if provider_unpriced > 0:
        setattr(delta, "provider_unpriced_requests", provider_unpriced)  # noqa: B010 - SDK usage counter
    return delta


PeriodSpendLookup = Callable[[], Awaitable[Decimal]]


@dataclass(frozen=True)
class SpendLimit:
    """One cap, what it is called when it stops a run, and the spend it meters.

    A run can be under several caps at once - the agent's own and the
    organization's - and they are not variations on one number. **Each meters
    its own spend.** An agent's cap measured against the organization's total
    would be exhausted by its neighbours' runs, which is precisely what makes
    it not a cap; and an organization's cap measured against one agent's spend
    would never bind. That is why the lookup travels with the limit instead of
    being shared.

    It follows that two caps cannot be collapsed with `min()`. Taking the
    tighter of two numbers is only meaningful when both are measured against the
    same quantity, and these are not - so every cap is its own entry, the first
    one to bind stops the run, and `scope` is how the person reading the
    refusal learns which.

    `period_spend` is `None` where there is no database to ask - a preview -
    in which case the cap meters only what this run's ledger has booked.
    """

    scope: BudgetScope
    limit_usd: Decimal
    period_spend: PeriodSpendLookup | None = None
    subject_id: UUID | None = None
    """Which department a `GROUP` limit is; a person can be under several."""
    subject_name: str | None = None
    period_start: Callable[[], datetime] | None = None
    """Where the cap's window starts now, for a window that moves while a run
    lasts - the hourly breaker's. The run's own spend counts from it, not from
    the run's start, and its baseline is read again for each new window."""

    @property
    def key(self) -> str:
        """What its baseline is cached under: two departments, or two hours, are
        two quantities."""
        key = f"{self.scope}:{self.subject_id}" if self.subject_id else str(self.scope)
        if self.period_start is not None:
            key = f"{key}@{self.period_start().isoformat()}"
        return key

    def run_spend(self, ledger: SpendLedger) -> Decimal:
        """What this run has spent inside this cap's window."""
        if self.period_start is None:
            return ledger.total_usd
        return ledger.total_since(self.period_start())


@dataclass
class RunSpendState:
    """The part of a budget check that every agent in one run must share.

    One run can build more than one agent: a delegation runs a second agent's
    whole conversation inside a turn of the first. Those agents share a ledger,
    which is what makes a delegate's cost count against the cap somebody set -
    but two things beside the ledger have to be shared too, and both for reasons
    that are invisible until they break.

    `baselines` is what the month had already booked before this run started,
    read once from the database. Per guard it would be read once *per agent*, and
    a fan-out reads it concurrently - on the request's `AsyncSession`, which is
    not concurrency-safe, so the failure is not a slow query but a corrupted
    session shared by everything else in the request.

    `check` is what stops that. It serialises the *check*, never the request:
    holding a lock across a model call would put every delegate's requests in a
    queue behind the parent's, which is most of what a fan-out is for. It cannot
    prevent an overshoot - no check knows what a request will cost before it is
    made, which is what `max_fanout` bounds instead - and it does not try to.

    `reserved`, `in_flight` and `settled` are the ambient calls admitted by
    :meth:`BudgetGuard.ambient_admission` and not yet settled: what they were
    estimated to cost, how many there are, and the event the next settle sets.
    """

    baselines: dict[str, Decimal] = field(default_factory=dict)
    check: asyncio.Lock = field(default_factory=asyncio.Lock)
    reserved: Decimal = Decimal(0)
    in_flight: int = 0
    settled: asyncio.Event = field(default_factory=asyncio.Event)


class RefusedAfterAnswer(Exception):
    """A refusal raised after the model answered, carrying the answer it refused.

    The answer was paid for. A capability that refuses a response as it arrives -
    a guardrail screening a tool call's arguments - raises inside the request,
    past :class:`BudgetGuard`'s chance to record it, so the run would be stored
    as costing nothing for a call the provider billed. The guard records what
    the refusal carries before letting it go.
    """

    response: ModelResponse | None = None


class _SentMark(WrapperModel):
    """Marks the attempt in flight as sent, for the guard that wraps it.

    A request counts as sent from the moment it is handed to the provider: a
    stream sends it inside `__aenter__` and then waits there for the first
    chunk, so a cancel during that wait was billed. It is unmarked again only
    when the call fails with an ordinary exception, which means the provider
    refused it or it never went out; a cancellation is a `BaseException` and
    stays marked.
    """

    def __init__(self, wrapped: Model, guard: BudgetGuard) -> None:
        super().__init__(wrapped)
        self._guard = guard

    def _mark(self, sent: bool) -> None:
        self._guard.attempt_sent = sent
        if sent and self._guard.serving_provider is not None:
            self._guard.served_by = self._guard.serving_provider(self.wrapped)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        self._mark(True)
        try:
            return await self.wrapped.request(messages, model_settings, model_request_parameters)
        except Exception:
            self._mark(False)
            raise

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        self._mark(True)
        opened = False
        try:
            async with self.wrapped.request_stream(
                messages, model_settings, model_request_parameters, run_context
            ) as stream:
                opened = True
                yield stream
        except Exception:
            if not opened:
                self._mark(False)
            raise


@dataclass
class BudgetGuard(AbstractCapability[Any]):
    """Stops a run from issuing a model request it cannot afford.

    Wraps the model request rather than the whole run so the check happens at
    every step of an agent loop - the place where cost is actually incurred and
    where a runaway loop must be caught.

    Every ceiling a run is under is one entry in `limits`: the agent's month
    and the organization's month. There is deliberately no second spelling for
    either of them. A cap that meters a database period and one that meters
    this run's ledger differ only in whether their :class:`SpendLimit` carries
    a lookup, and a field of their own for the ledger kind is what let the
    agent's monthly cap sit next to the organization's, sharing one
    organization-wide number, for as long as it did.

    Limits are checked in order and the first to bind stops the run, naming
    itself in the refusal. Callers order them narrowest first, so an operator is
    told about the ceiling closest to them - the one they can act on - before one
    they may not be allowed to move.
    """

    ledger: SpendLedger = field(default_factory=SpendLedger)
    provider: str | None = None
    limits: list[SpendLimit] = field(default_factory=list)
    run_state: RunSpendState = field(default_factory=RunSpendState, repr=False)
    attempt_sent: bool = field(default=False, init=False, repr=False)
    """Whether the attempt in flight reached the provider, to tell a cut-off from a refusal.

    Cleared when a request starts and flipped by the wrapper model. It lives on the
    guard rather than in a context variable because a streamed request opens in the
    consuming task, which does not inherit the context `wrap_model_request` runs in.
    """
    serving_provider: Callable[[Model], str | None] | None = field(default=None, repr=False)
    """The provider of the profile behind a model, for a run that can fall back to another."""
    served_by: str | None = field(default=None, init=False, repr=False)
    """The provider of the attempt sent last, which prices the response it returned."""

    def get_wrapper_model(self, model: Model) -> Model:
        return _SentMark(model, self)

    def for_delegate(self, *, provider: str | None) -> BudgetGuard:
        """A guard for a second agent spending against this same run.

        Shares the ledger, the limits and the read baselines, so the delegate's
        requests are checked against a total the parent is also adding to and the
        parent's caps are the ones that bind. What it does *not* share is
        `provider`, and that is the whole reason this is a method rather than
        passing the same instance around: the guard prices what it records, so a
        delegate on Anthropic metered through a guard built for OpenAI is priced
        against the wrong catalog - silently, and usually as unpriced, which
        under-reports the run and sets `cost_is_partial` on a run that was
        perfectly priceable.
        """
        return BudgetGuard(
            ledger=self.ledger,
            provider=provider,
            limits=self.limits,
            run_state=self.run_state,
        )

    async def _baseline_for(self, limit: SpendLimit) -> Decimal:
        """What this limit's period had already booked when the run started.

        Fetched once per run: re-querying per request would put a database round
        trip in the hot path of every agent step, and the ledger covers what this
        run adds. Cached *per limit* rather than once for the guard, because the
        limits measure different quantities - sharing one cached number is how an
        agent's own cap silently starts reading the organization's total again.

        Cached on `run_state` rather than on the guard, so a delegation reads it
        once for the whole run instead of once per delegate.
        """
        if limit.period_spend is None:
            return Decimal(0)
        if limit.key not in self.run_state.baselines:
            self.run_state.baselines[limit.key] = await limit.period_spend()
        return self.run_state.baselines[limit.key]

    async def _first_exceeded(self, cost_usd: Decimal = Decimal(0)) -> SpendLimit | None:
        """The first ceiling the run has reached, or would pass by spending `cost_usd`.

        The non-raising core of the budget check: the under-lock baseline+total
        loop, so both the refusing form (:meth:`assert_within_budget`) and the
        predicate an ambient call asks (:meth:`can_afford_next_request`) decide off
        one piece of arithmetic and cannot disagree about when a cap binds.

        Under `run_state.check`, because `_baseline_for` may query the database on
        a session that several concurrent delegations are sharing. The lock is
        released before the model request itself - see :class:`RunSpendState`.
        """
        async with self.run_state.check:
            return await self._exceeded_while_checking(cost_usd)

    async def _exceeded_while_checking(self, cost_usd: Decimal) -> SpendLimit | None:
        """:meth:`_first_exceeded` for a caller already holding `run_state.check`."""
        for limit in self.limits:
            spent = sum_usd((await self._baseline_for(limit), limit.run_spend(self.ledger)))
            if spent >= limit.limit_usd or sum_usd((spent, cost_usd)) > limit.limit_usd:
                return limit
        return None

    def _unpriced_override(self) -> bool:
        return bool(self.limits) and any(
            entry.custom_pricing and not entry.priced for entry in self.ledger.entries
        )

    async def assert_within_budget(self) -> None:
        """Refuse the next request if the run has already reached a ceiling.

        The refusing form of the check, used both by :meth:`wrap_model_request`
        before the host agent's request and by :func:`assert_ambient_budget` for a
        capability that runs its own `Agent` outside that wrapper.

        Raises:
            BudgetExceeded: A ceiling this run is under has been reached.
        """
        if self._unpriced_override():
            raise BadRequestError(
                message="This request cannot enforce the active dollar budget because earlier custom-priced usage is incomplete. Start a new run with valid usage counts.",
                details={"code": "CUSTOM_PRICING_INCOMPLETE"},
            )
        limit = await self._first_exceeded()
        if limit is not None:
            spent = sum_usd((await self._baseline_for(limit), limit.run_spend(self.ledger)))
            raise BudgetExceeded(
                limit_usd=limit.limit_usd,
                spent_usd=spent,
                scope=limit.scope,
                subject=limit.subject_name,
            )

    async def can_afford_next_request(self, cost_usd: Decimal = Decimal(0)) -> bool:
        """Whether the run may issue another model request under every cap.

        The non-raising form of the check :meth:`wrap_model_request` makes before a
        request. An ambient call that constructs its own `Agent` - a system
        reminder, a compaction summary - asks this before it spends, because it
        does not pass through the wrapper that would otherwise refuse it
        (agenticos#1808). `cost_usd` is the request's price where it is known in
        advance, which refuses a call that would carry the run past a cap rather
        than only one made after the cap is reached. Nothing is reserved by asking:
        two calls priced at once can each fit and together pass the cap, which is
        the overshoot :class:`RunSpendState` already accepts for concurrent work.
        """
        return not self._unpriced_override() and await self._first_exceeded(cost_usd) is None

    @asynccontextmanager
    async def ambient_admission(
        self, cost_usd: Decimal = Decimal(0), *, wait_seconds: float
    ) -> AsyncGenerator[bool]:
        """Admit one ambient call against the caps, holding its estimated cost until it settles.

        Yields `False` without admitting when a cap is reached, or when no room
        opens within `wait_seconds` - at once for a `wait_seconds` of zero; the
        caller then skips the call the way it would at an exhausted budget.
        Yields `True` once admitted, and settles the admission on leaving the
        block - on an exception, a timeout or a cancellation as on success.

        :meth:`can_afford_next_request` reserves nothing, so calls checked at
        once all see the same ledger and each can pass the cap. Here every
        admitted call holds an estimate of its cost until it settles. A call is
        admitted when nothing else is in flight - the single request that may
        pass a cap, as the run's own request may - or when its estimate fits
        under every cap beside the others'. Otherwise it waits for one to
        settle and asks again, so far from a cap calls still run concurrently
        and near one they run one at a time.

        The estimate is `cost_usd` where the caller knows it, else the largest
        single request this run has booked. With neither, nothing is known about
        the call's cost, and it is admitted only when nothing else is in flight.
        Concurrent ambient calls therefore pass a cap by at most one request
        while none costs more than its estimate. The estimate is per request: an
        admitted call that retries its output makes further requests, checked
        only against what has been spent (:func:`assert_ambient_budget`).
        """
        if not self.limits:
            yield True
            return
        held = await self._reserve_ambient(cost_usd, wait_seconds)
        if held is None:
            yield False
            return
        try:
            yield True
        finally:
            self._settle_ambient(held)

    def _ambient_estimate(self, cost_usd: Decimal) -> Decimal | None:
        if cost_usd > 0:
            return cost_usd
        booked = [entry.cost_usd for entry in self.ledger.entries if entry.cost_usd > 0]
        return max(booked) if booked else None

    async def _fits_beside_reserved(self, estimate: Decimal) -> bool:
        for limit in self.limits:
            spent = sum_usd((await self._baseline_for(limit), limit.run_spend(self.ledger)))
            if sum_usd((spent, self.run_state.reserved, estimate)) > limit.limit_usd:
                return False
        return True

    async def _reserve_ambient(self, cost_usd: Decimal, wait_seconds: float) -> Decimal | None:
        """What the admitted call holds, or `None` when it is refused or its wait ran out."""
        state = self.run_state
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while True:
            async with state.check:
                if self._unpriced_override() or await self._exceeded_while_checking(cost_usd):
                    return None
                estimate = self._ambient_estimate(cost_usd)
                if state.in_flight == 0 or (
                    estimate is not None and await self._fits_beside_reserved(estimate)
                ):
                    held = estimate or Decimal(0)
                    state.reserved = sum_usd((state.reserved, held))
                    state.in_flight += 1
                    return held
                settled = state.settled
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining > 0:
                with suppress(TimeoutError):
                    async with asyncio.timeout(remaining):
                        await settled.wait()
                    continue
            logger.warning(
                "An ambient call found no room under a budget cap within %.0f s and was skipped",
                wait_seconds,
            )
            return None

    def _settle_ambient(self, held: Decimal) -> None:
        # Synchronous, so a cancellation cannot interrupt it between the two halves.
        state = self.run_state
        state.reserved = difference_usd(state.reserved, held)
        state.in_flight -= 1
        settled, state.settled = state.settled, asyncio.Event()
        settled.set()

    async def headroom(self) -> Decimal | None:
        """How much this run may still spend before the tightest cap binds, or `None` uncapped.

        What a voice call passes as its `cost_limit` and checks its worst case
        against at setup (#54). Each cap meters its own spend, so this is the
        smallest of the per-cap remainders, never a `min()` of the caps
        themselves. Never negative: a cap already passed has no room.
        """
        async with self.run_state.check:
            remaining: Decimal | None = None
            for limit in self.limits:
                left = difference_usd(
                    limit.limit_usd,
                    sum_usd((await self._baseline_for(limit), limit.run_spend(self.ledger))),
                )
                remaining = left if remaining is None else min(remaining, left)
        return None if remaining is None else max(remaining, Decimal(0))

    def refresh_baselines(self) -> None:
        """Forget what other runs had booked, so the next check reads it again (#54).

        A voice call can last fifty minutes while the month moves underneath it.
        The lookups open short sessions of their own (`agent_period_spend`,
        `org_period_spend` in the runner), never the run's shared one, so a
        heartbeat may call this and then `can_afford_next_request`.
        """
        self.run_state.baselines.clear()

    async def wrap_model_request(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        handler: WrapModelRequestHandler,
    ) -> ModelResponse:
        """Check the budget, make the request, then record what it cost."""
        await self.assert_within_budget()

        self.attempt_sent = False
        self.served_by = None
        try:
            with guarded_by(self):
                response = await handler(request_context)
        except RefusedAfterAnswer as refused:
            if refused.response is not None:
                self._record(refused.response)
            raise
        except anyio.get_cancelled_exc_class():
            if not self.attempt_sent:
                # Cancelled because the request failed before it reached the
                # provider, so there is nothing to bill.
                raise
            # Cut off mid-flight: the provider may have billed what it had
            # generated, and nothing says how much. Booked unpriced, so the run's
            # cost reads as a floor. A user's stop that cancels a request is
            # booked the same way.
            self.ledger.book(
                SpendEntry(
                    model_name=request_context.model.model_name,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=Decimal(0),
                    priced=False,
                )
            )
            raise
        self._record(response)
        return response

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Check the budget again before another attempt at the same request.

        `wrap_model_request` checks once per request, before the first attempt; a
        fallback to another model, or a retry, is another call that can cost.

        Raises:
            BudgetExceeded: A ceiling this run is under has been reached.
        """
        if request_context.attempt > 1:
            await self.assert_within_budget()
        return request_context

    def _record(self, response: ModelResponse) -> None:
        for attempt in getattr(response, "failed_attempts", None) or ():
            # A response a hook rejected was billed though it never answered.
            if attempt.usage is not None:
                self.ledger.record(attempt.model_name, attempt.usage, attempt.provider_name)
        model_name = getattr(response, "model_name", None) or "unknown"
        usage = getattr(response, "usage", None)
        if usage is not None:
            provider = self.served_by or self.provider
            if (
                (provider in UNMETERED_PROVIDERS or provider in PROFILE_PRICED_GATEWAYS)
                and response.provider_name is not None
                and response.provider_name not in UNMETERED_PROVIDERS
            ):
                # An explicitly configured fallback may have billed a metered API.
                provider = response.provider_name
            self.ledger.record(model_name, usage, provider)
