# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals
"""FastAPI application entry point."""

import asyncio
import contextlib
import logging
from uuid import UUID
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import Any, TypedDict

from fastapi import FastAPI, Response
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app import __version__
from app.schemas.channel_bot import AccessPolicy
from starlette.routing import Route

from app.services import (
    browse_plans,
    change_feed,
    chat_room,
    device_hub,
    live_browse,
    live_turn,
    meeting_presence,
    org_presence,
    platform_mcp,
    table_viewers,
)
from app.services.change_feed import ChangeFeedMiddleware
from app.services.mcp_identity import JWKS_CACHE_SECONDS, JWKS_PATH, McpIdentityKeys
from app.services.sandbox_preview.proxy import SandboxPreviewProxy
from app.api.deps import DBSession
from app.api.exception_handlers import register_exception_handlers
from app.api.router import api_router
from app.agents.capabilities import load_builtins
from app.agents.capabilities.knowledge import reset_retrieval_service
from app.agents.model_resolver import preload_model_modules
from app.core.config import settings
from app.core.exceptions import BadRequestError, ConfigurationError
from app.db.session import claim_pooled_engines, close_db, get_db_context
from app.core.logfire_setup import instrument_app, setup_logfire
from app.core.logfire_setup import instrument_asyncpg
from app.core.logfire_setup import instrument_redis
from app.core.logfire_setup import instrument_httpx
from app.core.logfire_setup import instrument_pydantic_ai
from app.core.logging import setup_logging
from app.core.body_limit import BodySizeLimitMiddleware
from app.core import background
from app.core import maintenance
from app.core.maintenance import MaintenanceModeMiddleware
from app.core.middleware import RequestIDMiddleware, SecurityHeadersMiddleware
from app.core.watchdog import EventLoopWatchdog
from app.clients.redis import RedisClient
from app.services.rag.embeddings import EmbeddingService
from app.services.rag.vectorstore import process_vector_store
from app.services.rag.vectorstore import BaseVectorStore
from app.repositories import channel_bot as channel_bot_repo
from app.repositories.channel_bot import get_active_polling_bot_ids, get_active_polling_bots
from app.services.channel_bot import unseal_bot_token, unseal_slack_app_token
from app.services.channels import (
    loaded_adapter,
    prepare_adapter,
    register_adapter,
    register_lazy_adapter,
)
from app.services import rate_limit
from app.services import trigger_dedupe
from app.services.channels import dedupe as channel_dedupe
from app.services.channels import connection_state as channel_connection_state
from app.services.channels import membership as channel_membership
from app.services.channels import email_state, sms_prompts
from app.services.channels import stream_lease
from app.services.channels.telegram_lazy import build_telegram_adapter
from app.services.channels.feishu import FeishuAdapter
from app.services.channels.feishu_inbound import receive_socket
from app.services.channels.supervisor import allow_intake, begin_shutdown, open_inbound_stream
from app.services.voice import LIVE_CALLS, VoiceCallReaper

logger = logging.getLogger(__name__)

# Starlette's list plus what the byte-serving routes answer with. PDFs and OOXML
# files are already compressed, and gzipping a download drops its `Content-Length`
# and with it the browser's progress bar.
UNCOMPRESSED_CONTENT_TYPES = (
    *DEFAULT_EXCLUDED_CONTENT_TYPES,
    "application/octet-stream",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
)


class LifespanState(TypedDict, total=False):
    """Lifespan state - resources available via request.state."""

    redis: RedisClient
    embedding_service: EmbeddingService
    vector_store: BaseVectorStore


_UNSEALABLE_TOKEN = (
    "The bot's token cannot be unsealed on this deployment ({}). It was sealed under a vault "
    "key this deployment does not hold; enter the token again to seal it under the current one."
)


async def _polling_bot_ids(*platforms: str) -> list[str]:
    async with get_db_context() as _db:
        return [str(bot_id) for bot_id in await get_active_polling_bot_ids(_db, *platforms)]


async def _prepare_telegram() -> None:
    """Load the Telegram SDK now if any bot will need it, and leave it out otherwise.

    aiogram is about 125 MB in every worker. A deployment that has a Telegram bot pays
    for it here, before the watchdog starts; one that registers its first bot later
    loads it then, off the event loop (`prepare_adapter`).
    """
    register_lazy_adapter("telegram", build_telegram_adapter)
    async with get_db_context() as _db:
        in_use = await channel_bot_repo.any_active(_db, "telegram")
    if in_use:
        await prepare_adapter("telegram")


async def _start_channel_polling(*platforms: str, bot_ids: Sequence[str] | None = None) -> None:
    """Open a stream for every active polling bot on these platforms.

    `bot_ids` is the keeper's list of which bots should have a stream, read from
    the database once a minute rather than on every pass; without it the ids are
    read now. Only a bot claimed here is read in full - token included.

    The catch-up pass, and only that. A bot registered *while* the process is
    running has its stream opened by `ChannelBotService`, through the same
    `open_inbound_stream` - which is why the sequence lives there rather than
    here. Two copies of "tell the adapter the server address, then connect"
    is one copy that will be missing a step.

    A bot whose token the vault cannot unseal - a rotated `VAULT_MASTER_KEY`, a
    key version this deployment does not hold, a database started under another
    installation's key - is logged, recorded `down` with the reason an operator
    can act on, and skipped rather than raised: one unreadable credential must
    not keep the whole API from starting, which is what it did on a machine
    where the quickstart had reused a development stack's database.
    """
    ids = await _polling_bot_ids(*platforms) if bot_ids is None else bot_ids
    leases = stream_lease.leases()
    # Only a bot nobody serves: every worker runs this, at startup and on each
    # pass of `_keep_channel_streams`, and a bot gets one stream per deployment -
    # Telegram allows one `getUpdates` per bot (#2168).
    claimed = [bot_id for bot_id in ids if bot_id not in leases.held and await leases.claim(bot_id)]
    if not claimed:
        return
    # Read once the leases are held: a pause or an edit committed after the ids
    # were read withdrew or took its lease before this claim, and the row as it
    # is now is the one to open with.
    async with get_db_context() as _db:
        rows = await get_active_polling_bots(
            _db, *platforms, ids=[UUID(bot_id) for bot_id in claimed]
        )
    current = {str(_bot.id): _bot for _bot in rows}
    started = 0
    for bot_id in claimed:
        _bot = current.get(bot_id)
        if _bot is None:
            await leases.release_one(bot_id)
            continue
        try:
            token = unseal_bot_token(_bot)
            app_token = unseal_slack_app_token(_bot)
        except (BadRequestError, ConfigurationError) as exc:
            logger.exception(
                "%s: bot %s skipped - its token cannot be unsealed",
                _bot.platform.capitalize(),
                _bot.id,
            )
            await channel_connection_state.record_down(
                _bot.id, _UNSEALABLE_TOKEN.format(exc.message)
            )
            # Kept, with no stream: the next pass would otherwise claim it again
            # and log the same refusal every few seconds. Entering the token
            # again takes the lease and opens the stream.
            leases.hold(bot_id, _bot.platform)
            continue
        leases.hold(bot_id, _bot.platform)
        await open_inbound_stream(
            bot_id=bot_id,
            platform=_bot.platform,
            token=token,
            api_base_url=_bot.api_base_url,
            app_token=app_token,
            approved_guild_ids=(
                tuple(AccessPolicy.model_validate(_bot.access_policy).discord_guild_ids)
                if _bot.platform == "discord"
                else ()
            ),
            take_over=False,
        )
        started += 1
    if started:
        logger.info(
            "%s: polling started for %d of %d bot(s)", "/".join(platforms), started, len(ids)
        )


# Teams and WhatsApp are push-only: Meta and the Bot Connector post to the bot's endpoint.
_POLLING_PLATFORMS = ("telegram", "mattermost", "slack", "discord", "matrix", "feishu")

_DISCOVER_BOTS_EVERY_SECONDS = 60.0
"""How often the keeper re-reads which bots should stream. Leases are checked on
every pass; a bot whose stream the request that registered it failed to open
waits at most this long."""


async def _keep_channel_streams() -> None:
    """Renew this worker's stream leases, and claim the bots nobody serves.

    Runs for the life of the lifespan. A bot whose holder stopped or died is
    picked up here, by whichever worker passes first; a stream whose lease went
    to another worker is closed here. One failed pass is logged and the next one
    tries again: this loop going away would leave every bot it held to lapse.
    """
    loop = asyncio.get_running_loop()
    ids: list[str] = []
    read_at: float | None = None
    while True:
        await asyncio.sleep(stream_lease.RENEW_EVERY_SECONDS)
        try:
            await stream_lease.leases().renew()
            # Which bots should stream changes when somebody edits one, and that
            # request's worker opens or withdraws the stream itself; the leases,
            # checked on every pass, are what changes when a holder dies.
            if read_at is None or loop.time() - read_at >= _DISCOVER_BOTS_EVERY_SECONDS:
                ids = await _polling_bot_ids(*_POLLING_PLATFORMS)
                read_at = loop.time()
            await _start_channel_polling(*_POLLING_PLATFORMS, bot_ids=ids)
        except Exception:
            logger.exception("Could not renew this worker's channel streams")


async def _reap_voice_calls() -> None:
    """Hang up the calls a previous life of this worker left on the provider's bill (#54)."""
    await VoiceCallReaper(get_db_context).reap()


async def _shutdown_voice_then_drain() -> None:
    """Hang up this worker's calls, then drain background work (#54).

    Calls first: a call's `finally` hangs up the provider and records its cost,
    and both need the database and the event loop this shutdown is about to
    take away. In practice uvicorn closes every WebSocket before lifespan
    shutdown runs, so each call's shielded teardown has usually hung up already;
    this covers a call still draining and a server that cancels rather than
    closes. The reaper is the net if the process dies before either runs.
    """
    ended = await LIVE_CALLS.end_all(timeout=10.0)
    if ended:
        logger.info("Ended %d voice call(s) for shutdown", ended)
    await background.drain()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[LifespanState]:
    """Application lifespan - startup and shutdown events.

    Resources yielded here are available via request.state in route handlers.
    See: https://asgi.readthedocs.io/en/latest/specs/lifespan.html#lifespan-state
    """
    state: LifespanState = {}
    # Before anything opens a session: this loop serves every request and
    # disposes the pools at shutdown, so it is the one loop allowed to use them.
    # Without the claim `get_db_context` builds an engine per call, which is
    # correct but pays a connect per request (#1079).
    claim_pooled_engines()
    watchdog = EventLoopWatchdog(wedged_after=settings.EVENT_LOOP_WEDGED_AFTER)
    # Again, now that the server has configured its own loggers: uvicorn's access
    # log has a handler of its own, and in some launch modes it is created after
    # `create_app` ran the first call.
    setup_logging()
    setup_logfire()
    from app.services.currency import CurrencyService

    async with get_db_context() as currency_db:
        await CurrencyService(currency_db).inherited_quotes()
    # Capability modules register themselves on import; nothing the Builder can
    # offer exists until this has run.
    load_builtins()
    preload_model_modules()
    instrument_asyncpg()
    instrument_redis()
    instrument_httpx()
    instrument_pydantic_ai()
    redis_client = RedisClient()
    await redis_client.connect()
    state["redis"] = redis_client
    # The channel router runs outside any request - webhook background tasks
    # and the polling loops alike - so the dedupe claim cannot reach Redis
    # through request.state; it is handed the shared client here instead.
    channel_dedupe.configure(redis_client)
    # And the rate limits, for the same reason: the widget's socket is admitted
    # outside any request the limiter could read `request.state` from, and a
    # count kept in this process would be off by the worker count (#39).
    rate_limit.configure(redis_client)
    # And the membership check behind the participant model, which the
    # conversation service consults from inside a request but caches in the
    # Redis every worker shares (#641).
    channel_membership.configure(redis_client)
    # And whether each polling bot's inbound connection is actually up, which
    # only the supervisor holding that socket knows and which the channels
    # listing has to read from another worker entirely (#1351).
    channel_connection_state.configure(redis_client)
    # And which worker holds each polling bot's stream, so a deployment runs one
    # per bot however many workers it has (#2168).
    stream_lease.configure(redis_client)
    # And an event trigger's delivery dedupe, so a provider's redelivery of one
    # webhook does not fire a second run - the fire runs in a dispatched flow,
    # outside any request the claim could read `request.state` from.
    trigger_dedupe.configure(redis_client)
    # And the maintenance gate, which runs above the dependency graph on every
    # request and so has no `request.state` to read either.
    maintenance.configure(redis_client)
    # And the change feed (#2061): its middleware publishes above the dependency
    # graph, and its sockets outlive the request that opened them.
    change_feed.configure(redis_client)
    # And the device hub (#2305): a computer's socket outlives any request, and a
    # call to it is routed to whichever host holds that socket.
    device_hub.configure(redis_client)
    # And browses' live views (#2128): published from a tool call, read by sockets
    # that outlive any request.
    live_browse.configure(redis_client)
    # And chat turns still being written, for a person who comes back to one.
    live_turn.configure(redis_client)
    chat_room.configure(redis_client)
    # And who has the console open at all, kept by the live-update socket (#3902).
    org_presence.configure(redis_client)
    meeting_presence.configure(redis_client)
    table_viewers.configure(redis_client)
    # And a person's replayable browse steps, kept between their runs.
    browse_plans.configure(redis_client)
    try:
        embedder = EmbeddingService(settings=settings.rag)
        embedder.warmup()
        state["embedding_service"] = embedder
        state["vector_store"] = process_vector_store(settings.rag, embedder)
    except Exception as e:
        logger.error("Embedding service warmup failed: %s. RAG will not be available.", e)

    # Imported here rather than at module top so that importing `app.main` does
    # not pull in the channel SDKs (aiogram, the Slack client) - ~1.2s of import
    # that the API and the test suite pay for on every process start and never
    # use. The adapters are only ever needed from this point on: registered at
    # startup, and stopped after the yield below (#520).
    from app.services.channels import matrix as channel_matrix
    from app.services.channels.discord import DiscordAdapter
    from app.services.channels.matrix import MatrixAdapter
    from app.services.channels.mattermost import MattermostAdapter
    from app.services.channels.slack import SlackAdapter
    from app.services.channels.email import EmailAdapter
    from app.services.channels.google_chat import GoogleChatAdapter
    from app.services.channels.imessage import ImessageAdapter
    from app.services.channels.sms import SmsAdapter
    from app.services.channels import teams as channel_teams
    from app.services.channels.teams import TeamsAdapter
    from app.services.channels.whatsapp import WhatsAppAdapter

    # A previous lifespan in this process (a test, a reload) may have declined
    # intake on its way down; this one is serving, so permit it again (#1119).
    allow_intake()

    try:
        await _prepare_telegram()
        await _start_channel_polling("telegram")
    except (OSError, ValueError, RuntimeError) as _exc:
        logger.error("Telegram: failed to start polling: %s", _exc)

    _mattermost_adapter = MattermostAdapter()
    register_adapter(_mattermost_adapter)
    try:
        await _start_channel_polling("mattermost")
    except (OSError, ValueError, RuntimeError) as _mm_exc:
        logger.error("Mattermost: failed to start the event stream: %s", _mm_exc)

    # Teams posts to the bot's endpoint and holds no connection to open (#1985);
    # the files it waits on consent for live in the Redis every worker shares.
    channel_teams.configure(redis_client)
    _teams_adapter = TeamsAdapter()
    register_adapter(_teams_adapter)

    # Google Chat posts every event to the app's endpoint; nothing to open.
    _google_chat_adapter = GoogleChatAdapter()
    register_adapter(_google_chat_adapter)

    _feishu_adapter = FeishuAdapter(receive=receive_socket)
    register_adapter(_feishu_adapter)
    try:
        await _start_channel_polling("feishu")
    except OSError, ValueError, RuntimeError:
        logger.exception("Feishu / Lark: failed to start event streams")

    # SMS arrives only by webhook and holds no connection to open (#2082).
    sms_prompts.configure(redis_client)
    email_state.configure(redis_client)
    _sms_adapter = SmsAdapter()
    register_adapter(_sms_adapter)

    # E-mail arrives through a relay's webhook and leaves through the e-mail provider (#2082).
    _email_adapter = EmailAdapter()
    register_adapter(_email_adapter)

    _imessage_adapter = ImessageAdapter()
    register_adapter(_imessage_adapter)
    # WhatsApp likewise: Meta posts to the bot's endpoint and nothing is polled (#2076).
    _whatsapp_adapter = WhatsAppAdapter()
    register_adapter(_whatsapp_adapter)

    _slack_adapter = SlackAdapter()
    register_adapter(_slack_adapter)
    try:
        await _start_channel_polling("slack")
    except (OSError, ValueError, RuntimeError) as _slack_exc:
        logger.error("Slack: failed to start Socket Mode: %s", _slack_exc)

    _discord_adapter = DiscordAdapter()
    register_adapter(_discord_adapter)
    try:
        await _start_channel_polling("discord")
    except (OSError, ValueError, RuntimeError) as _discord_exc:
        logger.error("Discord: failed to open the Gateway: %s", _discord_exc)

    # The sync position each Matrix bot has read up to lives in the shared Redis,
    # so whichever worker takes over the stream resumes from it (#2081).
    channel_matrix.configure(redis_client)
    _matrix_adapter = MatrixAdapter()
    register_adapter(_matrix_adapter)
    try:
        await _start_channel_polling("matrix")
    except (OSError, ValueError, RuntimeError) as _matrix_exc:
        logger.error("Matrix: failed to start the sync: %s", _matrix_exc)

    keeping_streams = asyncio.create_task(_keep_channel_streams(), name="keep_channel_streams")

    # Started once startup is done and stopped only at the very end, so it
    # covers serving and shutdown: a worker whose event loop stops turning is
    # invisible to every other recovery path this deployment has, and it kills
    # its own process, which each stack's supervisor - or Docker's restart
    # policy on the dev stack - already replaces. Startup is deliberately not
    # watched; app/core/watchdog.py says why.
    # A worker that restarted after a crash reaps first: its own calls died with it (#54).
    background.spawn(_reap_voice_calls(), name="voice-call-reap-on-start")
    watchdog.start()
    async with platform_mcp.serve_platform_mcp(app, app.state):
        yield state
    # Decline new intake before anything else: a bot activated moments ago left a
    # deferred `open_inbound_stream` that `drain()` below awaits, and without this
    # its `start_polling` would reopen a stream after the stop loops - after intake
    # was meant to be closed (#1119).
    begin_shutdown()
    keeping_streams.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await keeping_streams
    # The channel consumers stop first, and the engine goes after them (in
    # `close_db` below). Serving is already drained by the time this runs, but a
    # polling task is work this process owns: an inbound Telegram or Slack
    # message can start a run, and a run can search, so disposing the engine
    # while one is still turning races a search in flight.
    _telegram_adapter = loaded_adapter("telegram")
    if _telegram_adapter is not None:
        from app.services.channels.telegram import TelegramAdapter

        assert isinstance(_telegram_adapter, TelegramAdapter)
        for _bid in list(_telegram_adapter._polling_tasks.keys()):
            await _telegram_adapter.stop_polling(_bid)
    for _sbid in list(_slack_adapter._socket_tasks.keys()):
        await _slack_adapter.stop_polling(_sbid)
    for _mbid in list(_mattermost_adapter._socket_tasks.keys()):
        await _mattermost_adapter.stop_polling(_mbid)
    for _dbid in list(_discord_adapter._socket_tasks.keys()):
        await _discord_adapter.stop_polling(_dbid)
    for _fbid in list(_feishu_adapter._socket_tasks):
        await _feishu_adapter.stop_polling(_fbid)
    for _xbid in list(_matrix_adapter._sync_tasks.keys()):
        await _matrix_adapter.stop_polling(_xbid)
    # Intake has stopped and serving is already drained, so what is left is
    # in-flight fire-and-forget work - an ingestion or a sync a request or a
    # channel message handed off. It reads the stores and the session below, so
    # it has to finish (or be cancelled) before they are disposed, or a document
    # is left stuck in `processing` forever (#417 is the same row, from the other
    # end).
    await _shutdown_voice_then_drain()
    # Given back now rather than left to run out, so another worker takes these
    # bots over on its next pass instead of half a minute later. After the drain,
    # so a deferred open still taking its lease is given back too.
    await stream_lease.leases().release()
    # Close each adapter's reused HTTP client now that no polling task or drained
    # background turn can still be mid-request on it (#952).
    if _telegram_adapter is not None:
        await _telegram_adapter.aclose()
    for _adapter in (
        _mattermost_adapter,
        _slack_adapter,
        _teams_adapter,
        _google_chat_adapter,
        _feishu_adapter,
        _sms_adapter,
        _email_adapter,
        _imessage_adapter,
        _discord_adapter,
        _matrix_adapter,
        _whatsapp_adapter,
    ):
        await _adapter.aclose()
    # The shared outbound clients web search and the model-catalog listings reuse,
    # closed the same way now that nothing can still be mid-request on them (#1263).
    from app.agents.capabilities.web_research._search import close_http_client
    from app.services.model_catalog import close_listing_client
    from app.services.sandbox_preview.remote import close_relay_client
    from app.services.sandbox_workspace import close_sandboxd_client

    await close_http_client()
    await close_listing_client()
    await close_sandboxd_client()
    await close_relay_client()
    # The knowledge capability caches a store of its own, built on the first
    # search and reachable from no request; a shutdown followed by more work -
    # a test, a reload - must not search through it once `close_db` has run.
    reset_retrieval_service()
    channel_dedupe.configure(None)
    channel_matrix.configure(None)
    rate_limit.configure(None)
    channel_membership.configure(None)
    channel_connection_state.configure(None)
    stream_lease.configure(None)
    trigger_dedupe.configure(None)
    maintenance.configure(None)
    change_feed.configure(None)
    device_hub.configure(None)
    live_browse.configure(None)
    live_turn.configure(None)
    chat_room.configure(None)
    org_presence.configure(None)
    meeting_presence.configure(None)
    table_viewers.configure(None)
    browse_plans.configure(None)
    if "redis" in state:
        await state["redis"].close()

    await close_db()
    watchdog.stop()


SHOW_DOCS_ENVIRONMENTS = ("local", "staging", "development")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    show_docs = settings.ENVIRONMENT in SHOW_DOCS_ENVIRONMENTS
    openapi_url = f"{settings.API_V1_STR}/openapi.json" if show_docs else None
    docs_url = "/docs" if show_docs else None
    redoc_url = "/redoc" if show_docs else None

    openapi_tags = [
        {
            "name": "health",
            "description": "Health check endpoints for monitoring and Kubernetes probes",
        },
        {
            "name": "auth",
            "description": "Authentication endpoints - login, register, token refresh",
        },
        {
            "name": "users",
            "description": "User management endpoints",
        },
        {
            "name": "oauth",
            "description": "OAuth2 social login endpoints (Google, etc.)",
        },
        {
            "name": "sessions",
            "description": "Session management - view and manage active login sessions",
        },
        {
            "name": "conversations",
            "description": "AI conversation persistence - manage chat history",
        },
        {
            "name": "agent",
            "description": "AI agent WebSocket endpoint for real-time chat",
        },
        {
            "name": "rag",
            "description": "Retrieval Augmented Generation endpoints",
        },
    ]

    setup_logging()

    app = FastAPI(
        title=settings.PROJECT_NAME,
        summary="FastAPI application with Logfire observability",
        description="""
OS for your agents.

## Features
- **Authentication**: JWT-based authentication with refresh tokens
- **API Key**: Header-based API key authentication
- **Database**: Async database operations
- **Redis**: Caching and session storage
- **Rate Limiting**: Request rate limiting per client
- **AI Agent**: PydanticAI-powered conversational assistant
- **Observability**: Logfire integration for tracing and monitoring
- **RAG**: Retrieval Augmented Generation over pgvector

## Documentation

- [Swagger UI](/docs) - Interactive API documentation
- [ReDoc](/redoc) - Alternative documentation view
        """.strip(),
        # `app.__version__`, which reads the installed distribution. The number
        # in `/docs` and `/openapi.json` is the one a client integrates against,
        # and it used to be a literal that disagreed with `pyproject.toml`.
        version=__version__,
        openapi_url=openapi_url,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_tags=openapi_tags,
        contact={
            "name": "DEENUU1",
            "email": "kacper.wlodarczyk@vstorm.co",
        },
        license_info={
            "name": "MIT",
            "identifier": "MIT",
        },
        lifespan=lifespan,
    )
    # setup_logfire() is also called from the lifespan for the runtime app, but
    # we call it here too so that import-time test clients (which never run
    # lifespan) silence the "configure first" warning. setup_logfire() is
    # idempotent via a module-level guard in logfire_setup.py.
    setup_logfire()
    instrument_app(app)

    # Innermost, so it sees a response as the route produced it. The
    # `BaseHTTPMiddleware` layers above re-emit every body as a stream, and
    # Starlette skips `minimum_size` for a stream. Level 5 rather than 9: on JSON
    # the last levels buy a few percent for several times the CPU, and the load
    # test already found a deployment CPU-bound (`docs/load-testing.md`).
    app.add_middleware(
        GZipMiddleware,
        minimum_size=1024,
        compresslevel=5,
        exclude_content_types=UNCOMPRESSED_CONTENT_TYPES,
    )

    # Directly above GZip: pure ASGI, so it re-streams nothing, and it reads a
    # created row's id from a compressed answer by decoding it.
    app.add_middleware(ChangeFeedMiddleware)

    # Outermost of the three, because it exists to answer before anything reads the
    # body - a middleware under CORS or the session would run after the request had
    # already been received.
    app.add_middleware(BodySizeLimitMiddleware)

    # Under the body limit and above everything else: a refused request should
    # still be refused for being too large first, and a window that is open has
    # to close the routes rather than the layers around them.
    app.add_middleware(MaintenanceModeMiddleware)

    app.add_middleware(RequestIDMiddleware)

    register_exception_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
        allow_methods=settings.CORS_ALLOW_METHODS,
        allow_headers=settings.CORS_ALLOW_HEADERS,
    )

    app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

    # Added last, so it is the outermost middleware and wraps CORS: a preflight
    # OPTIONS is answered by CORSMiddleware without calling inward, so a security
    # layer beneath it would never see that response and the preflight would go
    # out bare. The set uses `setdefault`, so a per-response override still wins -
    # `files.py` opts its one framed endpoint down to SAMEORIGIN this way. The doc
    # pages are excluded by their real mounted paths (the schema lives under the
    # API prefix, not at `/openapi.json`), so the CSP cannot break Swagger/ReDoc
    # loading their CDN assets. A genuinely unhandled exception is the one 500
    # this cannot reach - ServerErrorMiddleware sits outside every app middleware
    # - so its handler stamps the headers itself (#18).
    app.add_middleware(
        SecurityHeadersMiddleware,
        exclude_paths={path for path in (docs_url, redoc_url, openapi_url) if path},
    )
    # Outside even the security headers: a sandbox preview host (#3184) is not
    # the console. It takes no console cookie or CORS, and the console's
    # `frame-ancestors 'none'` would forbid the frame it exists to be shown in.
    # Every other host passes straight through.
    app.add_middleware(SandboxPreviewProxy)

    @app.get(JWKS_PATH, response_model=dict[str, list[dict[str, str]]])
    async def mcp_identity_jwks(db: DBSession, response: Response) -> Any:
        """Publish the deployment's current, staged and overlapping MCP identity keys."""
        keys = await McpIdentityKeys(db).public_keys()
        response.headers["Cache-Control"] = f"public, max-age={JWKS_CACHE_SECONDS if keys else 0}"
        return {"keys": keys}

    app.include_router(api_router, prefix=settings.API_V1_STR)

    # The platform's own MCP server (#2058), served beside the API rather than
    # under its prefix: an MCP client is pointed at `<host>/mcp`, and the OAuth
    # metadata path it discovers is fixed by the spec.
    for path in platform_mcp.ROUTE_PATHS:
        app.router.routes.append(Route(path, endpoint=platform_mcp.forward))

    return app


app = create_app()
