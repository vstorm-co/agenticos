"""How often one caller may reach a public surface.

Eleven of this platform's surfaces are reachable without a session: the public run
API, the widget's script, its config endpoint, its socket, a hosted page's config,
that page's logo and its file upload, the dictation a page and a widget share, a
public artifact link, the signed address an artifact's page is served from, and
the signed link a visitor's socket hands out for a file the agent generated. Every
one of them answers a caller nobody signed in, most read a row before they decide
anything, and between them and somebody else's model budget there was, until #39,
nothing at all - a limiter was constructed in `app/core/rate_limit.py`,
registered on the app, and used by no route, while a second Redis-backed one sat
unimported in `app/services/rate_limit/` and could not have been imported anyway:
it read `get_redis` from a module that does not define one.

The count is load-bearing rather than decorative: it said "three" while five
existed, which is how a public route acquires no gate - nothing complains, and
the next reader takes the number for the sweep.

What replaced both is this module, and the shape is deliberately
`app/services/channels/dedupe.py`:

*The count is in the deployment's shared Redis, never in this process.*
Production runs `uvicorn --workers 4`, so a per-process counter lets through
four times what it says it does - and a limit that is wrong by the worker count
is worse than no limit, because it reads as one that holds. The channel
router's per-account allowance counts through here too, for the same reason:
its own per-process dict was off by the worker count and never forgot a caller.

*A fixed window, not a rolling one.* `INCR` plus an `EXPIRE … NX`, two
commands, and a caller who arrives at the end of one window and again at the
start of the next gets up to twice the allowance across that boundary. That is
the honest cost of the simplest correct thing, and it is acceptable for what
these limits are: a ceiling on how fast a stranger may open sockets and spend
somebody's money, not a traffic shaper.

*It fails open, loudly.* A Redis nobody can reach means the limit is not
applied and a warning is logged. Refusing a visitor their answer because a
cache blipped is the worse failure of the two, and it is the same trade-off,
for the same reason, as the deduplication claim. The `Decision` says when that
happened (`metered=False`), so a surface whose per-caller limit is a production
control - a channel bot's `rate_limit_rpm` - can keep a per-process floor under
the caller for as long as the outage lasts rather than none at all.
"""

import asyncio
import hashlib
import logging
import secrets
import time
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass
from threading import Lock
from uuid import UUID

from anyio import fail_after
from redis.exceptions import RedisError
from starlette.requests import HTTPConnection

from app.agents.mcp_apps import MAX_PAGE_EVENT_BYTES
from app.clients.redis import RedisClient
from app.core.config import settings
from app.core.exceptions import RateLimitError
from app.core.permissions import AuthContext

logger = logging.getLogger(__name__)

_redis: RedisClient | None = None

# The longest a caller may be before it is replaced by a digest. The auth limiter
# counts a submitted login identifier, which an unauthenticated caller controls
# and need not keep short - so a raw interpolation lets one request store the
# whole value as a Redis key, and the body limit permits tens of megabytes. Past
# this bound the caller becomes a fixed-size hash; a real identifier (an email is
# at most 254 characters, plus a short prefix) never reaches it (#947).
_MAX_CALLER_LEN = 320


def configure(redis: RedisClient | None) -> None:
    """Hand over the shared Redis client, or withdraw it with `None`.

    Called by the lifespan next to where the client is created, and for the same
    reason as `channel_dedupe.configure`: the limit is only as wide as the Redis
    every worker already shares, and a second pool to the same server would be
    one more thing the shutdown path has to know about.
    """
    global _redis
    _redis = redis


@dataclass(frozen=True)
class Limit:
    """How many attempts one caller gets, and over how long."""

    attempts: int
    window_seconds: int = 60


@dataclass(frozen=True)
class Decision:
    """Whether this attempt is allowed, and when to try again if not.

    `metered` says whether the answer came from a count at all. It is `False`
    on the two fail-open paths - no limiter configured, a Redis that could not
    be reached - where `allowed` is a default rather than a decision, so a
    surface that must keep a floor under a caller while Redis is down can tell
    the two apart and count locally instead of reading "allowed" as "inside".
    """

    allowed: bool
    retry_after_seconds: int
    metered: bool = True


def caller_ip(connection: HTTPConnection) -> str:
    """The address a per-IP limit counts against.

    `X-Forwarded-For` is read only when `RATE_LIMIT_TRUST_FORWARDED_FOR` says
    to, and the default is not to, because the header is set by whoever is
    calling: trusting it unconditionally turns a per-IP limit into a per-header
    limit that anybody bypasses by varying one string.

    The cost of the default is the mirror image, and a deployment behind a proxy
    has to know about it: every caller then arrives as the proxy, shares one
    bucket, and a busy site behind a CDN exhausts the widget's allowance for
    everybody at once. Turn the setting on when a proxy in front of this
    deployment is the only thing that can reach it - `docs/configuration.md`
    has the sentence.

    The **rightmost** hop is read, not the leftmost. `X-Forwarded-For` is a list
    the client starts and each proxy appends to, and nginx's
    `$proxy_add_x_forwarded_for` and Cloudflare both *add* the peer address
    rather than replacing the list - so the leftmost entry is whatever the client
    typed, and counting it hands the limiter back to anyone willing to vary a
    header. The last entry is the one the trusted proxy itself wrote, which is why
    this setting is only safe with exactly one such proxy in front; a deployment
    with two has to collapse the header to one hop at its edge.

    Works for a WebSocket as well as a request: both are `HTTPConnection`, and
    the socket handshake needs the same answer.
    """
    if settings.RATE_LIMIT_TRUST_FORWARDED_FOR:
        forwarded = connection.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[-1].strip() or "unknown"
    return connection.client.host if connection.client else "unknown"


def _bounded(caller: str) -> str:
    """A caller short enough to be a Redis key, digesting anything oversized."""
    if len(caller) <= _MAX_CALLER_LEN:
        return caller
    return f"h:{hashlib.sha256(caller.encode()).hexdigest()}"


async def consume(*, surface: str, caller: str, limit: Limit) -> Decision:
    """Count one attempt by `caller` against `surface`, and say whether it may.

    Allowed when the limiter cannot count - see the module docstring. The log
    line is the only thing that distinguishes "under the limit" from "not
    limited at all", so it is a warning rather than a debug.
    """
    if _redis is None:
        # The surface, never the caller: a caller is an address, a sign-in email,
        # a key's digest or a visitor's subject, and none of it says more about a
        # limiter nobody configured than which surface went unmetered.
        logger.warning("Rate limiting not configured - %s reached unmetered", surface)
        return Decision(allowed=True, retry_after_seconds=0, metered=False)

    key = f"ratelimit:{surface}:{_bounded(caller)}"
    try:
        used = await _redis.count_in_window(key, ttl=limit.window_seconds)
    except Exception:
        logger.warning("rate_limit_redis_unavailable", exc_info=True)
        return Decision(allowed=True, retry_after_seconds=0, metered=False)

    if used > limit.attempts:
        return Decision(allowed=False, retry_after_seconds=limit.window_seconds)
    return Decision(allowed=True, retry_after_seconds=0)


@dataclass(slots=True)
class _LocalWindow:
    opened: float
    count: int = 0


class LocalWindows:
    """A per-process fixed window, for the attempts the shared limiter could not count.

    `consume` is the limit that holds across workers, and it fails open when
    Redis is down or nobody configured one. For a public widget's socket that is
    the documented trade; where the limit is a production control - a channel
    bot's per-sender `rate_limit_rpm` (`SECURITY.md`), and every surface where a
    stranger's attempt is a paid call (`consume_floored`) - a limiter that
    vanishes for the length of a Redis outage lets a caller go as fast as they
    like until it recovers. So this stands in for exactly that stretch: wrong by
    the worker count, which is the defect the shared limiter exists to fix, and
    still a floor where there would have been none.

    Bounded: every write drops the windows that have expired, so the map is the
    size of the callers seen in the last minute, not of every caller since the
    process started - which is what the dict this replaces did.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._windows: dict[str, _LocalWindow] = {}
        self._clock = clock

    def __len__(self) -> int:
        return len(self._windows)

    def window(self, caller: str, window_seconds: int) -> _LocalWindow:
        """A transfer keeps this object even if the next window replaces it."""
        now = self._clock()
        for key in [
            k for k, window in self._windows.items() if now - window.opened >= window_seconds
        ]:
            del self._windows[key]
        return self._windows.setdefault(caller, _LocalWindow(now))

    def consume(self, caller: str, *, attempts: int, window_seconds: int) -> bool:
        window = self.window(caller, window_seconds)
        window.count += 1
        return window.count <= attempts


_floor = LocalWindows()


async def consume_floored(*, surface: str, caller: str, limit: Limit) -> Decision:
    """`consume`, with a per-process floor for as long as it cannot count.

    For the surfaces where a stranger's attempt costs the organization money -
    a dictation, a voice call - and the limit is all that bounds it: failing
    open there turns a Redis outage into unlimited paid calls on a public link.
    """
    decision = await consume(surface=surface, caller=caller, limit=limit)
    if decision.metered:
        return decision
    if _floor.consume(
        f"{surface}:{_bounded(caller)}",
        attempts=limit.attempts,
        window_seconds=limit.window_seconds,
    ):
        return decision
    return Decision(allowed=False, retry_after_seconds=limit.window_seconds, metered=False)


async def require_write_budget(
    *,
    surface: str,
    organization_id: UUID,
    user_id: UUID,
    member_limit: Limit,
    organization_limit: Limit,
) -> None:
    """Bound writes that can notify an entire organization, even during a Redis outage."""
    for name, caller, limit in (
        (surface, f"{organization_id}:{user_id}", member_limit),
        (f"{surface}_org", str(organization_id), organization_limit),
    ):
        decision = await consume_floored(surface=name, caller=caller, limit=limit)
        if not decision.allowed:
            raise RateLimitError(details={"retry_after_seconds": decision.retry_after_seconds})


async def exhausted(*, surface: str, caller: str, limit: Limit) -> bool:
    """Whether `caller` has used all of `limit` on `surface`, without counting a hit.

    For a check made before work that may not happen: an attempt is counted only
    once it has failed, but a caller already over the line is turned away before
    the work. False when the limiter cannot read, as `consume` allows then.
    """
    if _redis is None:
        return False
    try:
        used = await _redis.get(f"ratelimit:{surface}:{_bounded(caller)}")
    except Exception:
        logger.warning("rate_limit_redis_unavailable", exc_info=True)
        return False
    return used is not None and int(used) >= limit.attempts


async def consume_with_local_floor(*, surface: str, caller: str, limit: Limit) -> Decision:
    """`consume_floored`, under the name the Virtual Tables and page routes call it by.

    For a surface whose per-caller limit is a storage or database boundary - a table
    write, a page's data load - and so must not vanish for the length of a Redis outage.
    """
    return await consume_floored(surface=surface, caller=caller, limit=limit)


def run_limit() -> Limit:
    """What one caller may spend the public run API on, per minute."""
    return Limit(attempts=settings.RATE_LIMIT_RUN_PER_MINUTE)


def api_key_limit() -> Limit:
    """Requests per minute one organization API key may make, on any public route."""
    return Limit(attempts=settings.RATE_LIMIT_API_KEY_PER_MINUTE)


def attachment_read_limit() -> Limit:
    """How many chat attachments one person may send to a parser connection, per minute."""
    return Limit(attempts=settings.CHAT_ATTACHMENT_READS_PER_MINUTE)


def organization_attachment_read_limit() -> Limit:
    """How many chat attachments one organization may send to its parser connections, per
    minute, whoever uploads them."""
    return Limit(attempts=settings.CHAT_ATTACHMENT_ORG_READS_PER_MINUTE)


def ml_limit() -> Limit:
    """What one caller may ask the standalone ML services for, per minute."""
    return Limit(attempts=settings.RATE_LIMIT_ML_PER_MINUTE)


FORKS_PER_MINUTE = 10
"""How many conversations one member may fork in one organization, per minute."""


def fork_limit() -> Limit:
    """What one member may fork in one organization, per minute.

    A fork is a small request that stores a copy of a whole conversation, so the
    thing rationed is how fast one member can grow the shared database by forking
    the same long thread again and again. Ten a minute is far past what somebody
    trying approaches by hand does.
    """
    return Limit(attempts=FORKS_PER_MINUTE)


def table_write_limit() -> Limit:
    """What one member may write to Virtual Tables in one organization, per minute.

    Every write stores a history row and, with an idempotency key, a receipt, so the
    thing rationed is how fast a tenant can grow the shared database with requests that
    are each tiny (#1823).
    """
    return Limit(attempts=settings.RATE_LIMIT_TABLE_WRITES_PER_MINUTE)


RECORD_COMMENTS_PER_MINUTE = 20
"""Far above a person typing, and the bound on how fast one member's comments fan out:
each can name up to 20 readers of the table, and each named reader is told in the app
and by email (#3959 review)."""


def record_comment_limit() -> Limit:
    """What one member may write as record comments in one organization, per minute."""
    return Limit(attempts=RECORD_COMMENTS_PER_MINUTE)


MEMORY_WRITES_PER_MINUTE = 30
"""Far above a person reviewing their memory, and the bound on how fast one member's
claims and notes grow the shared database: each write keeps its revision and an audit
entry, and a shared note takes up to 100,000 characters (#3959 review)."""


def memory_write_limit() -> Limit:
    """What one member may write into memory in one organization, per minute."""
    return Limit(attempts=MEMORY_WRITES_PER_MINUTE)


def artifact_data_limit() -> Limit:
    """How many times one member may load a live page's data in one organization, per minute.

    Each load runs every binding's view as a query, so the thing rationed is what an
    open page refreshing itself, or a loop calling the route, costs the database.
    """
    return Limit(attempts=settings.RATE_LIMIT_ARTIFACT_DATA_PER_MINUTE)


def artifact_public_data_limit() -> Limit:
    """How many times one public page's data may be read from the tables per minute, across
    all its visitors - only reads that missed the cache, which are what costs the database."""
    return Limit(attempts=settings.RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE)


def artifact_share_request_limit() -> Limit:
    """How many requests to share a page or to open one a member may file per hour.

    Each one lands in the page owner's notifications, so the thing rationed is how
    often one person can interrupt somebody else.
    """
    return Limit(attempts=settings.RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR, window_seconds=3600)


def artifact_action_limit() -> Limit:
    """How many runs one member may start from one page's actions per minute.

    Each run is admitted work, so the thing rationed is a page's script asking in a loop
    on a member's behalf.
    """
    return Limit(attempts=settings.RATE_LIMIT_ARTIFACT_ACTIONS_PER_MINUTE)


_held_here: set[str] = set()
"""The in-flight claims this process holds while the shared Redis cannot take them."""


async def _claim(redis: RedisClient, key: str, token: str, ttl_seconds: int) -> bool | None:
    """Take `key` for `token`: whether it was free, or `None` when Redis could not say."""
    try:
        return await redis.set(key, token, ttl=ttl_seconds, nx=True)
    except Exception:
        logger.warning("in_flight_limit_redis_unavailable", exc_info=True)
        return None


async def _release(redis: RedisClient, key: str, token: str) -> None:
    try:
        await redis.delete_if_equals(key, token)
    except Exception:
        # The claim's TTL frees it.
        logger.warning("in_flight_limit_release_failed", exc_info=True)


async def _renew_claim(redis: RedisClient, key: str, token: str, ttl_seconds: int) -> None:
    """Renew an active claim; Redis outages retain the documented per-process floor."""
    while True:
        await asyncio.sleep(ttl_seconds / 3)
        try:
            held = await redis.expire_if_equals(key, token, ttl_seconds)
        except (RedisError, OSError, TimeoutError) as error:
            logger.warning(
                "in_flight_limit_renewal_unavailable", extra={"error_type": type(error).__name__}
            )
            continue
        if not held:
            logger.warning("in_flight_limit_claim_lost")
            return


@asynccontextmanager
async def one_in_flight(
    surface: str, caller: str, *, ttl_seconds: int, message: str, renew: bool = False
) -> AsyncGenerator[None]:
    """Hold the one claim `caller` has on `surface` for the body, or refuse at once.

    The claim is a Redis key taken with `SET NX EX`, holding a token of this call's
    own, and released by deleting it only while it still holds that token. With
    `renew=True` the holder extends it every third of the TTL until the body exits;
    the TTL then recovers crashed holders. Otherwise a body outliving the TTL may
    lose its claim, and its release leaves a successor's claim alone. While Redis is
    down or a renewal fails, the logged fallback bounds the caller per process. The
    fallback cannot enforce a limit across workers.

    Raises:
        RateLimitError: `caller` already holds the claim; `message` says so.
    """
    if ttl_seconds <= 0:
        raise ValueError("An in-flight claim needs a positive TTL")
    key = f"inflight:{surface}:{_bounded(caller)}"
    if renew and key in _held_here:
        raise RateLimitError(message=message, details={"retry_after_seconds": 1})
    token = secrets.token_urlsafe(16)
    redis = _redis
    claimed = None if redis is None else await _claim(redis, key, token, ttl_seconds)
    if claimed is None:
        logger.warning("In-flight limit held per process - %s", surface)
        redis = None
        claimed = key not in _held_here
        if claimed:
            _held_here.add(key)
    if not claimed:
        raise RateLimitError(message=message, details={"retry_after_seconds": 1})
    local_claim = redis is None or renew
    if local_claim:
        _held_here.add(key)
    renewer = (
        asyncio.create_task(_renew_claim(redis, key, token, ttl_seconds))
        if renew and redis is not None
        else None
    )
    try:
        yield
    finally:
        try:
            if renewer is not None:
                renewer.cancel()
                with suppress(asyncio.CancelledError):
                    await renewer
        finally:
            if local_claim:
                _held_here.discard(key)
            if redis is not None:
                await _release(redis, key, token)


async def reserve_slot(stack: AsyncExitStack, surface: str, owner: UUID, slots: int) -> bool:
    """Reserve one renewable slot across workers, falling back locally with Redis down."""
    # Spread concurrent opens over the organization budget instead of
    # probing every occupied slot first on each new connection.
    start = secrets.randbelow(slots)
    for offset in range(slots):
        slot = (start + offset) % slots
        try:
            await stack.enter_async_context(
                one_in_flight(
                    surface,
                    f"{owner}:{slot}",
                    ttl_seconds=90,
                    renew=True,
                    message="No free slots",
                )
            )
        except RateLimitError:
            continue
        return True
    return False


@asynccontextmanager
async def eval_computation(ctx: AuthContext) -> AsyncGenerator[None]:
    """Shared admission for comparisons and eval-backed verdict writes and grades.

    The caller checks the operation's own permissions first: every caller holds
    runs:view, and an eval-backed write also holds the dataset's own permission
    and access to the agent that answered.
    """
    async with one_in_flight(
        "eval_comparison",
        f"org:{ctx.organization_id}",
        ttl_seconds=120,
        renew=True,
        message="A comparison is already running for this organization. Wait and try again.",
    ):
        # A busy refusal must not spend the shared work budget.
        for caller, attempts in (
            (f"org:{ctx.organization_id}:user:{ctx.subject_id}", 30),
            (f"org:{ctx.organization_id}", 60),
        ):
            decision = await consume_with_local_floor(
                surface="eval_comparison", caller=caller, limit=Limit(attempts=attempts)
            )
            if not decision.allowed:
                raise RateLimitError(
                    message="Too many comparisons and eval verdict updates. Wait and try again.",
                    details={"retry_after_seconds": decision.retry_after_seconds},
                )
        yield


def dictation_limit() -> Limit:
    """What one person may dictate into the composer, per minute."""
    return Limit(attempts=settings.RATE_LIMIT_DICTATION_PER_MINUTE)


def voice_preview_limit() -> Limit:
    """How many voices one person may listen to in the Builder, per minute."""
    return Limit(attempts=settings.RATE_LIMIT_VOICE_PREVIEW_PER_MINUTE)


def export_limit() -> Limit:
    """What one caller may ask for a personal-data export, per hour.

    Per hour rather than per minute, because the thing being rationed is not
    load: assembling everything about a person into one document is cheap and is
    the shape of a data breach when the caller is not who they claim to be. A
    person exporting themselves does it once; a stolen session walking the
    deployment's people does it repeatedly (#1421).
    """
    return Limit(attempts=settings.RATE_LIMIT_EXPORT_PER_HOUR, window_seconds=3_600)


def auth_limit() -> Limit:
    """How many auth attempts one caller gets per minute.

    The one surface where the cost of an attempt is the defence rather than a
    detail: `verify_password` is bcrypt, ~170ms with no suspension point, so an
    unmetered `/login` flood saturates a worker's event loop with no credentials
    at all. Counted per IP and per submitted address both - see
    `deps.enforce_auth_limit` - because the two stop different attacks.
    """
    return Limit(attempts=settings.RATE_LIMIT_AUTH_PER_MINUTE)


async def hosted_admission_allowed(public_key: str) -> Decision:
    """Whether this hosted page may be configured again right now.

    Keyed on the page rather than on the caller's address, because on this one
    route the caller is not the visitor: the page's config is fetched
    server-side, so `request.client.host` is the frontend's own address and every
    visitor in the deployment shares one bucket. At the widget's allowance that
    was ten page loads a minute for the whole deployment, answered as a 404 by
    the page - and `RATE_LIMIT_TRUST_FORWARDED_FOR` could not fix it, because a
    server-side `fetch` sends no such header to read.

    What this bounds is therefore one page, not one visitor, so the allowance is
    its own and a much wider one: it exists to stop a single key being hammered
    into a database load, not to ration visitors. **Nothing here rations spend** -
    that is the socket, counted per address, and the key's 192 bits are what make
    guessing one a non-strategy.
    """
    return await consume(
        surface="hosted_config",
        caller=f"key:{public_key}",
        limit=Limit(attempts=settings.RATE_LIMIT_HOSTED_PAGE_PER_MINUTE),
    )


async def public_artifact_allowed(public_key: str) -> Decision:
    """Whether a public artifact link may be opened again right now.

    Keyed on the link, for `hosted_admission_allowed`'s reason: the page asks for
    it server-side, so the address is the frontend's own. What it bounds is one
    link being hammered into database reads; the key's 192 bits are what make
    finding one by guessing a non-strategy.
    """
    return await consume(
        surface="public_artifact",
        caller=f"key:{public_key}",
        limit=Limit(attempts=settings.RATE_LIMIT_HOSTED_PAGE_PER_MINUTE),
    )


async def form_page_allowed(token: str) -> Decision:
    """Whether a workflow's public form may be read again right now.

    Keyed on the form, for `hosted_admission_allowed`'s reason: the page asks for
    it server-side, so the address is the frontend's own.
    """
    return await consume(
        surface="workflow_form_page",
        caller=f"form:{token}",
        limit=Limit(attempts=settings.RATE_LIMIT_HOSTED_PAGE_PER_MINUTE),
    )


async def form_submission_allowed(token: str) -> Decision:
    """Whether a workflow's public form may take another submission right now.

    Per form: each submission starts a run its publisher pays for, and the
    console's server is the one caller every visitor arrives as.
    """
    return await consume(
        surface="workflow_form_submission",
        caller=f"form:{token}",
        limit=Limit(attempts=settings.RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE),
    )


async def workflow_webhook_allowed(exposure_id: str) -> Decision:
    """Whether a workflow's webhook may start another run right now.

    Per exposure, and spent only once a delivery's signature has verified and it
    would start a run: a stranger who knows the address must not be able to use
    up the real sender's allowance.
    """
    return await consume(
        surface="workflow_webhook",
        caller=f"exposure:{exposure_id}",
        limit=Limit(attempts=settings.RATE_LIMIT_WORKFLOW_WEBHOOK_PER_MINUTE),
    )


async def workflow_webhook_ip_allowed(connection: HTTPConnection) -> Decision:
    """Whether this address may send the webhook doors another request right now.

    Counted before the exposure is looked up, so probing for live ids is not free.
    """
    return await consume(
        surface="workflow_webhook_ip",
        caller=f"ip:{caller_ip(connection)}",
        limit=Limit(attempts=settings.RATE_LIMIT_WORKFLOW_WEBHOOK_IP_PER_MINUTE),
    )


_office_lock = Lock()
_exporting: set[UUID] = set()


@contextmanager
def office_export_slot(organization_id: UUID) -> Generator[None]:
    """Reserve capacity for one full export request before reading its body.

    DOCX and PPTX share at most half the file pool (two slots at most) and
    a single organization cannot take both. Reject surplus work without waiting.
    """
    maximum = max(1, min(2, settings.FILE_IO_MAX_WORKERS // 2))
    with _office_lock:
        if organization_id in _exporting or len(_exporting) >= maximum:
            raise RateLimitError(
                message="Too many active Office exports", details={"retry_after_seconds": 1}
            )
        _exporting.add(organization_id)
    try:
        yield
    finally:
        with _office_lock:
            _exporting.remove(organization_id)


ARTIFACT_CONTENT_LOADS_PER_MINUTE = 10
"""How often one signed artifact address may be loaded in a minute.

A frame loads its address once and a reload or two after that; the console and
the public page mint a fresh one each time they draw the frame. Ten is room for
that and no more.
"""


async def artifact_content_allowed(token: str) -> Decision:
    """Whether the page behind this signed address may be served again right now.

    Keyed on the address, not the caller's. The token is minted by this server -
    behind a grant, or behind the public link's own limit - so it cannot be
    varied for free the way a visitor key can, and one leaked address replayed
    from anywhere spends one allowance. Getting more means minting more: through
    a public link that spends the link's own allowance, but a member's
    `GET /artifacts/{id}/view` mints one per call with no limit of its own, so
    for somebody the artifact's access rules admit this caps one address, not
    how often they load the page. The address is also the one thing every viewer
    has of their own: counting per network address would put a whole office
    behind one proxy in one bucket.

    The address is a bearer credential for minutes, so it is counted by its
    digest and never written into a Redis key as it is.
    """
    return await consume(
        surface="artifact_content",
        caller=f"token:{hashlib.sha256(token.encode()).hexdigest()}",
        limit=Limit(attempts=ARTIFACT_CONTENT_LOADS_PER_MINUTE),
    )


ARTIFACT_FILE_LOADS_PER_MINUTE = 360
"""One frame can contain 300 slide objects plus range and preview requests."""


@dataclass(frozen=True, slots=True)
class _ArtifactStream:
    organization_id: UUID
    public: bool
    caller_digest: bytes


# This pool protects one API process. The organization byte budget below
# applies across workers. Only admitted streams occupy the bounded list.
_STREAMS_PER_WORKER = 16
_STREAMS_PER_ORG = 10
_PUBLIC_STREAMS_PER_WORKER = 10
_PUBLIC_STREAMS_PER_ORG = 8
_STREAMS_PER_CALLER = 6
_stream_lock = Lock()
_streams: list[_ArtifactStream] = []


@contextmanager
def artifact_stream(organization_id: UUID, *, public: bool, caller: str) -> Generator[None]:
    """Reserve capacity for other organizations and for signed-in readers.

    Use the verified App owner and audience. Issuing more signed addresses
    cannot bypass the organization cap. Never retain a bearer token in the pool.
    """
    stream = _ArtifactStream(organization_id, public, hashlib.sha256(caller.encode()).digest())
    with _stream_lock:
        owned = [s for s in _streams if s.organization_id == organization_id]
        if (
            len(_streams) >= _STREAMS_PER_WORKER
            or len(owned) >= _STREAMS_PER_ORG
            or owned.count(stream) >= _STREAMS_PER_CALLER
            or (
                public
                and (
                    sum(s.public for s in owned) >= _PUBLIC_STREAMS_PER_ORG
                    or sum(s.public for s in _streams) >= _PUBLIC_STREAMS_PER_WORKER
                )
            )
        ):
            raise RateLimitError(
                message="Too many active App downloads", details={"retry_after_seconds": 1}
            )
        _streams.append(stream)
    try:
        yield
    finally:
        with _stream_lock:
            _streams.remove(stream)


# Split the 1 GiB per-organization allowance between two independent audiences.
ARTIFACT_BYTES_PER_AUDIENCE = 512 * 1024 * 1024
_artifact_bytes = LocalWindows()


@dataclass(slots=True)
class ArtifactTransfer:
    sent: int = 0


def _download_limit() -> RateLimitError:
    return RateLimitError(
        message="App download limit exceeded", details={"retry_after_seconds": 60}
    )


@asynccontextmanager
async def artifact_transfer(
    organization_id: UUID, amount: int, *, public: bool
) -> AsyncGenerator[ArtifactTransfer]:
    """Admit the whole range before headers, then charge only completed sends.

    Track the same window locally even while Redis is healthy. Each reservation
    has a unique ID so cleanup is safe after a timeout, retry or window rollover.
    """
    audience = "public" if public else "members"
    key = f"ratelimit:artifact_bytes:org:{organization_id}:{audience}"
    window = _artifact_bytes.window(key, 60)
    if window.count + amount > ARTIFACT_BYTES_PER_AUDIENCE:
        raise _download_limit()
    transfer = ArtifactTransfer()
    token = secrets.token_hex(16)
    redis = _redis
    window.count += amount
    try:
        if redis is not None:
            try:
                with fail_after(2):
                    allowed = await redis.reserve_bytes(
                        key, token, amount=amount, maximum=ARTIFACT_BYTES_PER_AUDIENCE, ttl=60
                    )
            except RedisError, OSError, TimeoutError:
                logger.warning("artifact_byte_reservation_unavailable", exc_info=True)
            else:
                if not allowed:
                    redis = None
                    raise _download_limit()
        yield transfer
    finally:
        window.count -= amount - transfer.sent
        if redis is not None:
            try:
                # A disconnect can cancel the request's task during cleanup.
                with fail_after(2, shield=True):
                    await redis.settle_bytes(key, token, sent=transfer.sent)
            except RedisError, OSError, TimeoutError:
                logger.warning("artifact_byte_settlement_unavailable", exc_info=True)


async def artifact_file_allowed(token: str) -> Decision:
    """Count all attachment reads for one signed page separately from its reloads."""
    return await consume(
        surface="artifact_file",
        caller=f"token:{hashlib.sha256(token.encode()).hexdigest()}",
        limit=Limit(attempts=ARTIFACT_FILE_LOADS_PER_MINUTE),
    )


MCP_APP_PAGE_MAX_BYTES = MAX_PAGE_EVENT_BYTES
"""Maximum decoded HTML per upstream page, before the trusted bridge is added."""
MCP_APP_PAGE_CALL_BYTES_PER_MINUTE = 64 * 1024 * 1024
MCP_APP_PAGE_MEMBER_BYTES_PER_MINUTE = 128 * 1024 * 1024
MCP_APP_PAGE_LOADS_PER_MINUTE = MCP_APP_PAGE_CALL_BYTES_PER_MINUTE // MCP_APP_PAGE_MAX_BYTES
"""Eight loads per saved call; every attempt reserves the full 8 MiB, even on failure."""
MCP_APP_PAGE_PROCESS_CONCURRENCY = 16
"""Maximum simultaneous page fetches per process; not a Python process RSS limit."""

MCP_APP_RELAYS_PER_MINUTE = 300
"""How many calls a person's MCP Apps pages may relay to their servers in a minute.

Wide, because a page draws itself through them: a dashboard asks for each of its
widgets on load and again for each change of range. A ceiling on a page calling
in a loop, which spends the server's allowance and not this deployment's.
"""


_mcp_page_floor = LocalWindows()
_mcp_page_active = 0


async def mcp_app_page_allowed(organization_id: UUID, member_id: UUID, call_id: UUID) -> Decision:
    """Reserve bounded page bytes under stable member and saved-call identities.

    Reserving the maximum before contacting the server bounds unknown outcomes
    and failed reads too. Local windows count every admission, including healthy
    Redis periods, so switching Redis on/off never resets the outage floor.
    """
    member = f"org:{organization_id}:user:{member_id}"
    for caller, maximum_bytes in (
        (member, MCP_APP_PAGE_MEMBER_BYTES_PER_MINUTE),
        (f"{member}:call:{call_id}", MCP_APP_PAGE_CALL_BYTES_PER_MINUTE),
    ):
        attempts = maximum_bytes // MCP_APP_PAGE_MAX_BYTES
        if not _mcp_page_floor.consume(caller, attempts=attempts, window_seconds=60):
            return Decision(allowed=False, retry_after_seconds=60, metered=False)
        decision = await consume(
            surface="mcp_app_page", caller=caller, limit=Limit(attempts=attempts)
        )
        if not decision.allowed:
            return decision
    return decision


@asynccontextmanager
async def mcp_app_page_load(
    organization_id: UUID, member_id: UUID, call_id: UUID
) -> AsyncGenerator[None]:
    """Bound process memory and same-document upstream concurrency through response completion.

    Redis owns the document claim across workers; its outage retains the local
    claim. The process ceiling is always enforced, with immediate refusal rather
    than an unbounded waiting queue. Both are released on errors/cancellation.
    """
    global _mcp_page_active
    if _mcp_page_active >= MCP_APP_PAGE_PROCESS_CONCURRENCY:
        raise RateLimitError(
            message="Too many page loads are active. Try again shortly.",
            details={"retry_after_seconds": 1},
        )
    _mcp_page_active += 1
    try:
        decision = await mcp_app_page_allowed(organization_id, member_id, call_id)
        if not decision.allowed:
            raise RateLimitError(
                message="Too many page loads. Try again shortly.",
                details={"retry_after_seconds": decision.retry_after_seconds},
            )
        async with one_in_flight(
            "mcp_app_page",
            f"org:{organization_id}:user:{member_id}:call:{call_id}",
            ttl_seconds=90,
            renew=True,
            message="This page is already loading. Try again shortly.",
        ):
            yield
    finally:
        _mcp_page_active -= 1


async def mcp_app_relay_allowed(organization_id: UUID, subject_id: UUID) -> Decision:
    """Whether a person's MCP Apps pages may relay another call to their servers now."""
    return await consume_floored(
        surface="mcp_app_relay",
        caller=f"org:{organization_id}:user:{subject_id}",
        limit=Limit(attempts=MCP_APP_RELAYS_PER_MINUTE),
    )


EMBED_GENERATED_MEDIA_LOADS_PER_MINUTE = 120
"""How often one signed link to a generated file may be fetched in a minute.

Wider than an artifact address's because a player does not fetch once: a clip is
requested in byte ranges - a probe, the body in pieces, more on every seek and
every replay - so a single play is a dozen requests or more. A hundred and twenty
is room for a visitor scrubbing through a video, and a ceiling on one leaked link
replayed into whole-file reads, which every range still costs on the server.
"""


async def embed_generated_media_allowed(token: str) -> Decision:
    """Whether the file behind this signed link may be served again right now.

    Keyed on the link, for `artifact_content_allowed`'s reasons: the request
    reaches this deployment through the hosted page's own proxy, so its address
    is the frontend's; and the link is minted here, for one stored file, so it
    cannot be varied for free. A link has one spelling - the expiry carries no
    leading zero - and `limit_embed_generated_media` counts only a link whose
    signature holds, so any other string is refused uncounted. A bearer
    credential for hours, so it is counted by its digest.
    """
    return await consume(
        surface="embed_generated_media",
        caller=f"token:{hashlib.sha256(token.encode()).hexdigest()}",
        limit=Limit(attempts=EMBED_GENERATED_MEDIA_LOADS_PER_MINUTE),
    )


TRIGGER_DELIVERIES_PER_MINUTE = 60
"""How many verified deliveries one event trigger fires in a minute.

Each is an agent run. A provider sending a burst of real events stays well under
it; what it bounds is a signing secret that leaked, or a relay misconfigured into
a loop, firing runs until the organization's budget is gone.
"""


async def trigger_delivery_allowed(trigger_id: UUID) -> Decision:
    """Whether this event trigger may fire on one more verified delivery right now.

    Keyed on the trigger and counted only after the signature holds, so nobody
    without the secret can spend the allowance and starve the real integration.
    """
    return await consume(
        surface="trigger_delivery",
        caller=f"trigger:{trigger_id}",
        limit=Limit(attempts=TRIGGER_DELIVERIES_PER_MINUTE),
    )


async def hosted_logo_allowed(public_key: str) -> Decision:
    """Whether this hosted page's logo may be served again right now.

    Keyed on the page, not the address, for the same reason as
    `hosted_admission_allowed`: the browser fetches the logo from the page's own
    origin, so the request that reaches this deployment comes from the frontend
    server's own `fetch` and carries its address. Per address that was one bucket
    for every hosted page's logo at once, answered as the broken-image glyph the
    proxy route exists to remove. Its own surface rather than sharing the config
    one, so a page's logo fetches and its config fetches do not spend each other's
    allowance.
    """
    return await consume(
        surface="hosted_logo",
        caller=f"key:{public_key}",
        limit=Limit(attempts=settings.RATE_LIMIT_HOSTED_PAGE_PER_MINUTE),
    )


async def embed_upload_allowed(
    connection: HTTPConnection, *, public_key: str, visitor: str
) -> Decision:
    """Whether this caller may store another file on this page right now.

    **Two counters, and one of them is not optional.** This is the first thing on
    a public surface that writes bytes to the deployment's own disk, and the two
    things a stranger has are an address and a continuity key. Counting only the
    key bounds nothing at all: the key is minted by the browser and any 32 hex
    characters is a valid one, so a script that varies it gets the allowance again
    per file. Counting only the address is the limit that holds, and the key is
    what stops one browser on a shared address from spending everybody's.

    So both, and both have to allow it. The address is counted first, because it
    is the one that cannot be varied for free.

    Beside `embed_admission_allowed` rather than folded into it, on the same
    reasoning as messages against admissions: what somebody may *say* and what
    they may *store* have nothing to do with each other, and one number for both
    is a number chosen for whichever matters less.
    """
    limit = Limit(attempts=settings.RATE_LIMIT_EMBED_UPLOAD_PER_MINUTE)
    by_address = await consume(
        surface="embed_upload", caller=f"ip:{caller_ip(connection)}", limit=limit
    )
    if not by_address.allowed:
        return by_address
    return await consume(
        surface="embed_upload", caller=f"key:{public_key}:visitor:{visitor}", limit=limit
    )


async def embed_dictation_allowed(connection: HTTPConnection) -> Decision:
    """Whether this address may send another dictation to a page or widget now.

    **Every dictation is a paid call** to the organization's speech-to-text
    provider, and it is not part of any model budget - so the counters here and
    in `embed_dictation_link_allowed` are the whole of what bounds a stranger's
    spend on it. The address is counted before the key is looked up, because it
    is the one a stranger cannot vary for free.

    The link's own ceiling is spent only once the visitor is admitted
    (`embed_dictation_link_allowed`): spent before, anybody holding a `jwt`
    widget's public key could exhaust its minute for every signed-in visitor
    without a valid token (Codex on #2204).
    """
    return await consume_floored(
        surface="embed_dictation",
        caller=f"ip:{caller_ip(connection)}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_DICTATION_PER_MINUTE),
    )


async def embed_dictation_link_allowed(*, public_key: str) -> Decision:
    """Whether an admitted visitor's dictation fits the link's minute.

    The ceiling no visitor can vary: whatever addresses a script rotates
    through, one page or widget accepts at most
    `RATE_LIMIT_EMBED_DICTATION_PER_LINK_PER_MINUTE` recordings a minute from
    everybody together, and that number times the organization's longest
    dictation is the worst a leaked link can cost - `docs/channels.md` works it
    through. A `jwt` widget's visitor is counted on their own first
    (`embed_dictation_visitor_allowed`), so one of them takes at most
    `RATE_LIMIT_EMBED_DICTATION_PER_MINUTE` of it.
    """
    return await consume_floored(
        surface="embed_dictation",
        caller=f"key:{public_key}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_DICTATION_PER_LINK_PER_MINUTE),
    )


async def embed_dictation_visitor_allowed(*, public_key: str, visitor: str) -> Decision:
    """Whether this verified `jwt` visitor may send another dictation now.

    Keyed on the token's subject, which the customer's backend signed and a
    visitor cannot mint - unlike a hosted page's continuity key, which is why a
    page has no counter of this kind.
    """
    return await consume_floored(
        surface="embed_dictation",
        caller=f"key:{public_key}:visitor:{visitor}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_DICTATION_PER_MINUTE),
    )


async def embed_voice_allowed(connection: HTTPConnection) -> Decision:
    """Whether this address may start another voice call on a page or widget now (#54).

    **Every call is a paid realtime session**, so this is the
    `embed_dictation_allowed` shape with counters of its own: the address before
    the key is looked up, and the link's ceiling (`embed_voice_link_allowed`) only
    once the visitor is admitted, so nobody without a valid `jwt` token can spend
    it for the visitors who have one.
    """
    return await consume_floored(
        surface="embed_voice",
        caller=f"ip:{caller_ip(connection)}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_VOICE_PER_MINUTE),
    )


async def embed_voice_link_allowed(*, public_key: str) -> Decision:
    """Whether an admitted visitor's call fits the link's minute (#54).

    Whatever addresses a script rotates through, one page or widget starts at
    most `RATE_LIMIT_EMBED_VOICE_PER_LINK_PER_MINUTE` calls a minute, and that
    number times the agent's longest call - inside the agent's and the
    organization's budgets - is the worst a leaked link can cost.
    """
    return await consume_floored(
        surface="embed_voice",
        caller=f"key:{public_key}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_VOICE_PER_LINK_PER_MINUTE),
    )


async def embed_voice_visitor_allowed(*, public_key: str, visitor: str) -> Decision:
    """Whether this verified `jwt` visitor may start another voice call now (#54).

    Keyed on the token's subject, which the customer's backend signed and a
    visitor cannot mint - so one signed-in visitor takes at most
    `RATE_LIMIT_EMBED_VOICE_PER_MINUTE` of the link's starts, wherever they
    connect from. Their open calls are bounded with everybody's by
    `VOICE_MAX_CALLS_PER_EMBED`.
    """
    return await consume_floored(
        surface="embed_voice",
        caller=f"key:{public_key}:visitor:{visitor}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_VOICE_PER_MINUTE),
    )


async def map_tiles_allowed(connection: HTTPConnection) -> Decision:
    """Whether this address may fetch another map tile through the deployment right now.

    Per address: the tile route is cookieless and token-free - every page, saved
    or shared, loads it - so the network address is the one thing to count.
    """
    return await consume(
        surface="map_tiles",
        caller=f"ip:{caller_ip(connection)}",
        limit=Limit(attempts=settings.RATE_LIMIT_MAP_TILES_PER_MINUTE),
    )


async def embed_script_allowed(connection: HTTPConnection) -> Decision:
    """Whether this address may fetch a widget's script right now.

    **Its own counter rather than admission's, and that is the point of it.** The
    script, the config and the socket handshake used to share one key, so a number
    an operator sets to twenty admissions a minute bought about seven page loads: a
    cold browser spends all three, and a warm one two. A limit wrong by a factor of
    three is this module's own failure mode one layer up - it reads as the number
    that was configured.

    The script is the one to separate rather than the socket, for two reasons: it is
    cacheable, so it is the cheapest of the three to be generous with, and being
    refused it breaks the widget outright rather than delaying a message.
    """
    return await consume(
        surface="embed_script",
        caller=f"ip:{caller_ip(connection)}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_PER_MINUTE),
    )


async def embed_admission_allowed(connection: HTTPConnection) -> Decision:
    """Whether this address may ask to be admitted to a widget right now.

    Admission, not messages: what a visitor may *say* once admitted is the
    embed's own `rate_limit_per_minute`, counted per visitor inside the socket.
    This is the ceiling on the step before that, which anybody can attempt
    without a valid key at all.

    The widget's `/config` and the socket handshake share this counter, because
    together they are one admission: a browser that fetched a config and did not
    open a socket did not get in. The *script* has its own - see
    `embed_script_allowed`.

    Counted before the key is looked up, which is why it lives here rather than
    inside the admission service: doing the database read first would make an
    unbounded probe for live keys free.
    """
    return await consume(
        surface="embed_admission",
        caller=f"ip:{caller_ip(connection)}",
        limit=Limit(attempts=settings.RATE_LIMIT_EMBED_PER_MINUTE),
    )


async def key_attempt_refused(
    connection: HTTPConnection, token: str, *, count: bool = True
) -> tuple[Decision, str] | None:
    """Why a key is turned away before it is looked up, or `None` to look it up.

    Both limits come before the lookup, so neither a key over its allowance nor
    a flood of made-up ones costs a database query - on a request, a socket
    handshake and the MCP endpoint alike. A key is counted by a digest of the
    whole token, readable without the database - not by its prefix, which
    listings and audit entries show, so knowing it would let anybody spend a real
    key's allowance with made-up tokens. Made-up keys are counted per address
    once refused (:func:`count_refused_key`), and an address over the line is
    turned away here.

    `count=False` checks the key's allowance without spending it: the MCP
    endpoint's tool calls each reach the API with the same key, which counts
    them there, and charging the outer request too halved the allowance.
    """
    address = f"ip:{caller_ip(connection)}"
    if await exhausted(surface="api_key_refused", caller=address, limit=auth_limit()):
        return (
            Decision(allowed=False, retry_after_seconds=60),
            "Too many requests with invalid API keys. Wait and try again.",
        )
    caller = f"key:{hashlib.sha256(token.encode()).hexdigest()}"
    if not count:
        if await exhausted(surface="api_key", caller=caller, limit=api_key_limit()):
            return (
                Decision(allowed=False, retry_after_seconds=60),
                "Too many requests with this API key. Wait and try again.",
            )
        return None
    decision = await consume(surface="api_key", caller=caller, limit=api_key_limit())
    if not decision.allowed:
        return decision, "Too many requests with this API key. Wait and try again."
    return None


async def count_refused_key(connection: HTTPConnection) -> None:
    """Count a key that failed its lookup against the address that presented it."""
    await consume(
        surface="api_key_refused",
        caller=f"ip:{caller_ip(connection)}",
        limit=auth_limit(),
    )


async def enforce_conversation_share(
    *, organization_id: UUID, actor_id: UUID, recipient_id: UUID
) -> None:
    """Bound direct-share delivery across conversations and notification channels.

    IDs of newly created conversations cannot reset any quota. Count valid share
    attempts before persisting the share or enqueueing its notification; all four
    counters retain a local floor if Redis is unavailable.
    """
    org = f"org:{organization_id}"
    # A refused pair must not spend the allowance shared with other members.
    for scope, caller, attempts in (
        ("pair", f"{org}:actor:{actor_id}:recipient:{recipient_id}", 5),
        ("actor", f"{org}:actor:{actor_id}", 20),
        ("recipient", f"{org}:recipient:{recipient_id}", 20),
        ("organization", org, 100),
    ):
        decision = await consume_with_local_floor(
            surface=f"conversation_share_{scope}", caller=caller, limit=Limit(attempts=attempts)
        )
        if not decision.allowed:
            raise RateLimitError(
                message="Too many conversation shares. Wait and try again.",
                details={"retry_after_seconds": decision.retry_after_seconds},
            )
