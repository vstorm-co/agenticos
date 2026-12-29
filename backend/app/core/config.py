"""Application configuration using Pydantic BaseSettings."""
# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals

import ipaddress
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    SecretStr,
    Field,
    computed_field,
    field_validator,
    model_validator,
    ValidationInfo,
)
from publicsuffixlist import PublicSuffixList
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.currency import CurrencyCode, CurrencySettings
from app.core.matrix_ids import canonical_matrix_server, server_name
from app.core.map_tiles import MapTiles, resolve as resolve_map_tiles
from app.core.sanitize import (
    PrivateAllowlist,
    PrivateAllowlistEntryError,
    parse_private_allowlist,
    wire_spelling,
)

SmtpTlsMode = Literal["auto", "implicit", "starttls"]
"""How an encrypted SMTP connection is opened: chosen by the port, or forced."""

PRODUCT_NAME = "AgenticOS"
"""The product's own name where the backend shows one, until an operator renames the deployment.

Resolved through `DeploymentSettingsService.app_name_or`, which prefers the name set
under Admin -> Settings -> Identity.
"""


def _reaches_host(listed: PrivateAllowlist, host: str, *, suffix_reaches: bool) -> bool:
    """Whether a parsed entry names *host*: exactly, by suffix, or by a network holding it."""
    host = host.removeprefix("[").removesuffix("]").lower().removesuffix(".")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if suffix_reaches and listed.admits_name(host):
            return True
        return host in listed.names or wire_spelling(host) in listed.names
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return any(address in network for network in listed.networks)


@cache
def _public_suffixes() -> PublicSuffixList:
    return PublicSuffixList()


def _registrable_domain(host: str) -> str:
    """The domain a cookie for `host` could be set on: `example.com` for `a.example.com`.

    An address, or a name that is itself a public suffix, is only itself.
    """
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return _public_suffixes().privatesuffix(host) or host
    return host


def _site_host(url: str) -> str:
    """The host of *url* as a browser sends it: lower case, IDNA-encoded, no final dot.

    `pages.bücher.de` and `pages.xn--bcher-kva.de` are one site to a browser, and
    so to the comparison of sites below.
    """
    return wire_spelling((urlsplit(url).hostname or "").removesuffix("."))


def find_env_file() -> Path | None:
    """Find .env file in current or parent directories."""
    current = Path.cwd()
    for path in [current, current.parent]:
        env_file = path / ".env"
        if env_file.exists():
            return env_file
    return None


class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(
        env_file=find_env_file(),
        env_ignore_empty=True,
        extra="ignore",
    )

    # Personal provider accounts and native conversation runtimes. Each person
    # answers for their own account's terms; these switches let an operator
    # withhold a runtime or attest plan-usage eligibility.
    GITHUB_COPILOT_OAUTH_CLIENT_ID: str = Field(default="", max_length=128)

    SUBSCRIPTION_GATEWAY_URL: str | None = None
    """The bundled subscription gateway (`subscription-gateway` in compose); unset turns
    subscription accounts off."""

    SUBSCRIPTION_GATEWAY_TOKEN: str = ""
    """Shared with the gateway container; it accepts nothing without it."""

    @model_validator(mode="after")
    def subscription_gateway_token(self) -> Settings:
        if self.SUBSCRIPTION_GATEWAY_URL and len(self.SUBSCRIPTION_GATEWAY_TOKEN) < 32:
            raise ValueError(
                "SUBSCRIPTION_GATEWAY_URL is set, so SUBSCRIPTION_GATEWAY_TOKEN must be "
                "at least 32 characters - the same value the gateway container runs with"
            )
        return self

    CLAUDE_NATIVE_CONVERSATION_ENABLED: bool = True
    """Disable to withhold Claude Agent; each person answers for their own account's terms."""

    EXTERNAL_NATIVE_CONVERSATION_ENABLED: bool = True
    """Disable to withhold registered Desktop ACP agents as conversation runtimes."""

    CODEX_NATIVE_CONVERSATION_ENABLED: bool = True
    """Disable to withhold Codex; each person answers for their own account's terms."""

    OPENAI_CHATGPT_PLAN_USAGE_ENABLED: bool = False
    OPENAI_CHATGPT_HOST_ID: UUID | None = None
    """Operator attestation that this deployment is eligible for official ChatGPT plan usage."""

    @model_validator(mode="after")
    def chatgpt_plan_host(self) -> Settings:
        if self.OPENAI_CHATGPT_PLAN_USAGE_ENABLED and self.OPENAI_CHATGPT_HOST_ID is None:
            raise ValueError(
                "OPENAI_CHATGPT_HOST_ID must be a stable installation UUID when official ChatGPT plan usage is enabled"
            )
        return self

    PROJECT_NAME: str = "AgenticOS"
    API_V1_STR: str = "/api/v1"
    UPDATE_AGENT_SOCKET: Path | None = None
    UPDATE_PIPELINE_URL: str | None = None
    # Set by the desktop app on the stack it runs: that stack updates from its menu.
    UPDATE_MANAGED_BY: Literal["desktop"] | None = None

    @field_validator("UPDATE_PIPELINE_URL")
    @classmethod
    def update_pipeline_link(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from urllib.parse import urlsplit

        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.fragment
            or url.query
        ):
            raise ValueError("Update pipeline must be an HTTPS link without credentials")
        return value

    # Missing from an older .env deliberately means enabled. No UI override.
    DIAGNOSTICS_ENABLED: bool = True
    DIAGNOSTICS_COLLECTOR_URL: str = "https://analytics-agenticos.testapp.ovh"
    DIAGNOSTICS_PUBLIC_URL: str = "https://analytics-agenticos.testapp.ovh"

    @field_validator("DIAGNOSTICS_COLLECTOR_URL", "DIAGNOSTICS_PUBLIC_URL")
    @classmethod
    def diagnostics_origin(cls, value: str) -> str:
        from urllib.parse import urlsplit

        url = urlsplit(value)
        if url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
            raise ValueError("Diagnostics URL must be an origin without credentials or a path")
        if not url.hostname or (
            url.scheme != "https"
            and not (
                url.scheme == "http"
                and url.hostname in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
            )
        ):
            raise ValueError("Diagnostics requires HTTPS except for local development")
        return value.rstrip("/")

    DEBUG: bool = False
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    DB_ECHO: bool = (
        False  # Set DB_ECHO=true to log SQL queries (latency + log-noise drain by default)
    )
    ENVIRONMENT: Literal["development", "local", "staging", "production"] = "local"
    TIMEZONE: str = "UTC"  # IANA timezone (e.g. "UTC", "Europe/Warsaw", "America/New_York")
    MODELS_CACHE_DIR: Path = Path("./models_cache")
    MEDIA_DIR: Path = Path("./media")
    # Keep the initial allowance aligned across upload surfaces. Deployments
    # can still tune chat independently of documents and project files.
    MAX_UPLOAD_SIZE_MB: int = Field(default=100, gt=0)
    CHAT_MAX_UPLOAD_SIZE_MB: int = Field(default=100, gt=0)
    # An App task keeps its own copies of its input files, the snapshot each result
    # was made from, for as long as the task exists (#3712). An operator who wants
    # abandoned tasks cleaned sets this many idle days, after which the copies go;
    # answers, history and delivered files stay. 0, the default, keeps them.
    APP_TASK_SCRATCH_DAYS: int = Field(default=0, ge=0)

    # Processing bounds for the extra chat attachment formats (FA-013). Each has a
    # concrete default and `gt=0` so a misconfigured `0`/negative is refused at
    # startup rather than producing an unbounded conversion or a zero-page cap.
    #
    # DOC (and other legacy office) conversion runs a managed `soffice` subprocess
    # (`app/core/office_convert.py`); these bound it. The timeout is far below
    # RAG's 600s because an interactive upload cannot wait that long, the
    # concurrency semaphore caps how many LibreOffice processes run at once (the
    # subprocess bypasses the `run_blocking` admission gate), the grace is the
    # TERM->KILL window, and the output cap is checked before the converted file is
    # read back.
    #
    # Three of the four now bound *every* LibreOffice conversion rather than only
    # chat's: the two managers were collapsed into one (#1767), and the semaphore
    # and the kill grace belong to the manager. The `CHAT_` prefix is kept because
    # renaming a setting silently stops an operator's env file applying; only
    # `CHAT_CONVERT_TIMEOUT_SECONDS` and `CHAT_CONVERT_OUTPUT_MAX_BYTES` are still
    # read by the chat caller alone.
    CHAT_CONVERT_TIMEOUT_SECONDS: int = Field(default=60, gt=0)
    CHAT_CONVERT_MAX_CONCURRENCY: int = Field(default=2, gt=0)
    CHAT_CONVERT_KILL_GRACE_SECONDS: float = Field(default=5, gt=0)
    CHAT_CONVERT_OUTPUT_MAX_BYTES: int = Field(default=20 * 1024 * 1024, gt=0)

    # TIFF is converted to PNG at the point it is shown to the model; a multi-page
    # scan can be many pages, so the page count is capped and each image is bounded
    # by pixel count before decode (an explicit per-image check, never a mutation of
    # the process-global `Image.MAX_IMAGE_PIXELS` the shared file pool would race).
    CHAT_TIFF_MAX_INLINE_PAGES: int = Field(default=10, gt=0)
    CHAT_IMAGE_MAX_PIXELS: int = Field(default=40_000_000, gt=0)

    # ZIP-backed office formats (ODF, PPTX) are validated through `safe_unzip`
    # before a third-party parser opens them, so a small upload cannot decompress
    # to an unbounded amount of memory. Member sizes are measured by reading each
    # member, never trusting the forgeable central-directory `file_size`.
    CHAT_ARCHIVE_MEMBER_MAX_BYTES: int = Field(default=100 * 1024 * 1024, gt=0)
    CHAT_ARCHIVE_TOTAL_MAX_BYTES: int = Field(default=100 * 1024 * 1024, gt=0)
    CHAT_ARCHIVE_MAX_MEMBERS: int = Field(default=2000, gt=0)

    # A `.zip` or `.tar.gz` attached to an agent with a workspace is unpacked into
    # it, and a workspace folder is downloaded as a `.zip`; both directions share
    # these bounds (#2479). Entries count files and folders. The ratio is the most
    # an unpacked archive's contents may be over its compressed size - past it the
    # archive is read as a decompression bomb and refused.
    WORKSPACE_ARCHIVE_MAX_ENTRIES: int = Field(default=5000, gt=0)
    WORKSPACE_ARCHIVE_MAX_BYTES: int = Field(default=200 * 1024 * 1024, gt=0)
    WORKSPACE_ARCHIVE_MAX_RATIO: int = Field(default=100, gt=0)
    # One file in an attached archive: the most an unpack holds in memory at
    # once, since it writes one member at a time.
    WORKSPACE_ARCHIVE_MAX_MEMBER_BYTES: int = Field(default=100 * 1024 * 1024, gt=0)

    # The layered text budget. Stored extracted text is capped so a ZIP/OLE
    # expansion cannot bloat the row; the per-file and per-turn prompt caps bound
    # what the no-workspace paste path puts in front of the model, the aggregate
    # one across every attachment in a single turn.
    CHAT_PARSED_TEXT_MAX_CHARS: int = Field(default=1_000_000, gt=0)
    CHAT_PROMPT_TEXT_MAX_CHARS: int = Field(default=200_000, gt=0)
    CHAT_TURN_TEXT_MAX_CHARS: int = Field(default=500_000, gt=0)
    # How many bytes of inline image one turn may carry, across every attachment.
    # `SANDBOX_INLINE_IMAGE_MAX_BYTES` bounds one image and
    # `CHAT_TIFF_MAX_INLINE_PAGES` one TIFF, which multiply to fifty megabytes
    # from a single file - and nothing bounded several files together, so a turn
    # could hold hundreds of megabytes before the provider request was encoded.
    # The chat takes no per-turn file count, and even a public embed takes three
    # (#1591 review).
    CHAT_TURN_INLINE_MAX_BYTES: int = Field(default=20 * 1024 * 1024, gt=0)

    # The last safety net on the history a turn replays to its model: past either
    # bound the oldest messages are dropped with a note saying so. Compaction and
    # the history shelf keep a conversation well under both, so in normal use
    # neither is reached; a deployment with long working sessions on a large
    # window can raise them.
    MODEL_HISTORY_MESSAGES: int = Field(default=200, ge=20)
    MODEL_HISTORY_MAX_BYTES: int = Field(default=2 * 1024 * 1024, ge=256 * 1024)

    # A chat attachment read by a document parser connection (#3986) is read in the
    # background; a turn whose agent needs its text waits up to this long for it,
    # then goes on and tells the model the file is still being read. Short, because
    # the turn holds its transaction while it waits, and the console does not send
    # a message until its files are read: a wait here is an API client that did not
    # poll, or an agent that reads differently from the organization. The page and
    # time limits bound one read the way a collection's `max_pages` and
    # `parse_timeout_seconds` bound a parse.
    CHAT_ATTACHMENT_READ_WAIT_SECONDS: int = Field(default=120, ge=0, le=900)
    CHAT_ATTACHMENT_READ_MAX_PAGES: int = Field(default=300, ge=1, le=10000)
    CHAT_ATTACHMENT_READ_TIMEOUT_SECONDS: int = Field(default=1800, ge=10, le=3600)
    # How many attachments one person may send to a parser connection per minute.
    # A read is queued at upload, before any run admits it, and a vision model's
    # read is up to `CHAT_ATTACHMENT_READ_MAX_PAGES` paid calls: this bounds what
    # one member's uploads queue and spend. One past it is not queued; it fails
    # with the reason, and the person's next message about it is the retry.
    CHAT_ATTACHMENT_READS_PER_MINUTE: int = Field(default=20, gt=0)
    # The same for a whole organization: a hosted page's visitors upload as its
    # publisher from many addresses, so a per-person bound alone does not cap what
    # an organization's connection is sent.
    CHAT_ATTACHMENT_ORG_READS_PER_MINUTE: int = Field(default=60, gt=0)
    # Extensions a chat accepts beyond the built-in formats, comma-separated and
    # without dots (`bin,parquet`). They are stored as files and nothing reads
    # them: an agent with a workspace gets them under `uploads/`, and one without
    # is told it cannot open them.
    CHAT_EXTRA_UPLOAD_EXTENSIONS: str = ""

    # A published artifact is one self-contained page, and these bound it. The
    # size is per version: a report with its charts and a library inlined fits
    # in a few megabytes, and a page past this one is an export, which belongs in
    # the workspace. The version count is per artifact - a report republished
    # every hour would otherwise grow storage for ever between retention sweeps.
    ARTIFACT_MAX_BYTES: int = Field(default=5 * 1024 * 1024, gt=0)
    ARTIFACT_MAX_VERSIONS: int = Field(default=20, ge=1)
    # How long a signed content address stays valid. The console and the public
    # page ask for a fresh one every time they draw the frame, so this is only
    # the window in which an address copied out of a frame still opens - and the
    # window in which access revoked a moment ago still reaches a page that was
    # already open.
    ARTIFACT_VIEW_TTL_SECONDS: int = Field(default=300, gt=0, le=3600)
    # The case revisions one organization's datasets may store together: every case
    # added and every edit is one, kept for the versions that hold it. A version
    # stores only what it changed, and removing a case stores nothing, so only an
    # add or an edit past the limit is refused. The name predates that.
    DATASET_MAX_VERSION_ROWS_PER_ORG: int = Field(default=5_000_000, gt=0)
    # The largest file a dataset import reads, whole, before parsing a row. Ten
    # thousand cases of ordinary length fit with room to spare.
    DATASET_IMPORT_MAX_BYTES: int = Field(default=100 * 1024 * 1024, gt=0)
    # The rows one import may hold; parsing stops at the first row past it. A dataset's
    # own ceiling of 10,000 cases still applies to what an import adds.
    DATASET_IMPORT_MAX_ROWS: int = Field(default=10_000, gt=0)
    # Where artifact content is served from. Unset, it is the API's own public
    # address, and isolation rests on the `sandbox` policy every content
    # response carries, which gives the page an opaque origin. Set to a host on
    # a separate registrable domain that routes to this API, it also puts the
    # page on another site, which a security review may ask for.
    ARTIFACT_ORIGIN: str | None = None
    # Where a sandbox dev server is shown (#3184). Unset, agents cannot open
    # previews. Each preview is served at `<id>.<host>` of this address, so it needs
    # wildcard DNS and a wildcard certificate routed to this API, on a registrable
    # domain separate from the console's: a preview runs code the agent wrote, with
    # its own cookies and storage, and must not share a site with the console.
    SANDBOX_PREVIEW_BASE_URL: str | None = None
    # How long one preview stays open after the agent opens it. Preview traffic does
    # not extend it; the agent opens it again to get another hour.
    SANDBOX_PREVIEW_TTL_SECONDS: int = Field(default=3600, ge=60, le=86_400)

    @field_validator("SANDBOX_PREVIEW_BASE_URL")
    @classmethod
    def sandbox_preview_origin(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        url = urlsplit(value.strip())
        host = url.hostname or ""
        local = host == "localhost" or host.endswith(".localhost")
        if (
            url.scheme not in ({"http", "https"} if local else {"https"})
            or not url.hostname
            or url.username
            or url.password
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "SANDBOX_PREVIEW_BASE_URL must be an origin such as https://preview.example.net "
                "(http only for a *.localhost host), with no path, query or credentials"
            )
        # A browser omits a default port from `Host`, so the stored origin does too.
        default_port = 443 if url.scheme == "https" else 80
        port = "" if url.port in (None, default_port) else f":{url.port}"
        return f"{url.scheme}://{host}{port}"

    @model_validator(mode="after")
    def validate_sandbox_preview_site(self) -> Settings:
        """A preview host on the console's, the API's or the artifacts' registrable domain is refused.

        A preview's code could otherwise set a cookie for that whole domain, such
        as a session cookie the console then sends as its own. Siblings count:
        `preview.example.com` beside `console.example.com` shares `example.com`.
        The public suffix list says where a registrable domain begins, so
        `a.example.co.uk` and `b.example.co.uk` share one and `foo.github.io` and
        `bar.github.io` do not.
        """
        if self.SANDBOX_PREVIEW_BASE_URL is None:
            return self
        preview = _site_host(self.SANDBOX_PREVIEW_BASE_URL)
        # Published pages are their own site for the same reason: a preview must
        # not set a cookie a page reads, nor a page one a preview reads.
        for site_url in (self.FRONTEND_URL, self.PUBLIC_BASE_URL, self.ARTIFACT_ORIGIN or ""):
            other = _site_host(site_url)
            if not other:
                continue
            if other in {"localhost", "127.0.0.1"} and preview.endswith(".localhost"):
                continue
            if (
                other == preview
                or other.endswith(f".{preview}")
                or preview.endswith(f".{other}")
                or _registrable_domain(other) == _registrable_domain(preview)
            ):
                raise ValueError(
                    "SANDBOX_PREVIEW_BASE_URL must be on a registrable domain of its own, "
                    "not the console's, the API's or ARTIFACT_ORIGIN's: preview.example.net beside "
                    "console.example.com, not preview.example.com"
                )
        return self

    # How many page queries one page version may bind. Each binding is a query
    # run as the page's owner every time the page is shown or refreshed, so the
    # cap bounds what one open page costs the database, not what a page may say.
    ARTIFACT_DATA_MAX_BINDINGS: int = Field(default=5, ge=1)
    # How many records one binding serves a page, and the most its own `limit`
    # may ask for. Past it the binding is served truncated, with `limit:
    # "records"`; the query's filters and limit are how a page asks for fewer.
    ARTIFACT_DATA_MAX_RECORDS: int = Field(default=1000, ge=1)
    # How much data one page load is served, in bytes of the shaped payload as
    # sent, across every binding of the page. Shared max-min fairly: a small
    # binding is served whole, and the rest is split evenly among the others.
    ARTIFACT_DATA_MAX_BYTES: int = Field(default=4 * 1024 * 1024, ge=1024)
    # The longest any one query of a page load may run, in milliseconds - per
    # query, not per binding. Each query is given the smaller of this and the
    # time left on the page's deadline, and Postgres stops it there.
    ARTIFACT_DATA_STATEMENT_TIMEOUT_MS: int = Field(default=2000, ge=1)
    # The deadline of one page load, in seconds. It is checked before every query
    # and between bindings, and never enforced by cancelling a query: a binding
    # not reached in time is served `unavailable` with the reason `timeout`.
    ARTIFACT_DATA_READ_TIMEOUT_SECONDS: int = Field(default=5, gt=0)
    # How many page loads one API process serves at once. Each holds a database
    # connection for up to the page's deadline, so this stays well below
    # `DB_POOL_SIZE + DB_MAX_OVERFLOW`; a load past it is refused with a 429 at
    # once rather than waiting for a connection. Per process, not per deployment.
    ARTIFACT_DATA_MAX_CONCURRENT_LOADS: int = Field(default=4, ge=1)
    # The Chromium DevTools endpoint `preview_artifact` renders a page in, as
    # `http://artifact-render:9222` - an operator's setting, never an agent's, so it
    # is checked on its own and not against `BROWSER_CDP_ALLOWED_HOSTS` (what
    # authors may drive); `browser_choice` refuses its host. Unset, the tool answers
    # with its text report and no screenshot. Run it as its own browser on a
    # network with no egress (the compose `artifact-render` profile), not the one
    # browsing agents drive: every byte a render needs comes from this API.
    ARTIFACT_RENDER_CDP_URL: str | None = None

    # Public pages and unlinked channel senders have no member account.
    EMBED_MAX_UPLOAD_SIZE_MB: int = Field(default=5, gt=0)
    # Visitors can abandon a file without sending a message. Bound that pool per page.
    EMBED_MAX_PENDING_UPLOAD_MB: int = Field(default=100, gt=0)
    # Individual processing engines can impose lower limits.
    ML_MAX_UPLOAD_SIZE_MB: int = Field(default=100, gt=0)
    # The most of one Docling result a worker reads when pictures are described:
    # they come base64-encoded in the body, twice, and the whole body is parsed in
    # memory (several times its size). A 40-page document with 30 pictures is about
    # 90 MB. Past this the document is refused with this setting named.
    DOCLING_MAX_RESULT_MB: int = Field(default=256, ge=1)
    # How many documents this worker parses at once for the ML services. The
    # rate limit counts starts and cannot see what is still running, so without
    # this a minute's allowance of OCR calls is that many recognitions in flight,
    # each of them minutes of CPU. Over it, a caller is refused with a
    # `Retry-After` rather than queued: a caller told to come back can, and one
    # parked behind four minutes of other people's scans has already given up.
    ML_MAX_CONCURRENT_PARSES: int = 4
    STORAGE_SOFT_LIMIT_BYTES: int = 5 * 1024 * 1024 * 1024

    # Size of the dedicated thread pool that runs blocking file work - parsing an
    # upload (pymupdf/openpyxl/docx) and reading or writing its bytes. Kept off
    # `asyncio`'s shared default executor, which the same loop also uses for
    # `bcrypt` password hashing and pinned-host DNS: a burst of uploads must not
    # occupy every worker there and leave sign-in and outbound requests queued
    # behind them (#1108). Tunable per deployment; the bound is what contains the
    # blast radius of a parse storm to this pool. `gt=0` so a misconfigured `0`
    # or negative is refused at startup rather than raising `ValueError` from
    # `ThreadPoolExecutor` on the first file operation.
    FILE_IO_MAX_WORKERS: int = Field(default=8, gt=0)

    # The monthly spend ceiling a brand-new organization starts with, in USD. A
    # new org one runaway agent away from a surprise bill is the posture this
    # avoids: a budget is only enforced if it exists, so a sensible default is
    # the safer first-run stance. `None` restores the older opt-in behaviour -
    # no ceiling until somebody sets one - and is how a deployment that would
    # rather choose its own turns the default off. Existing orgs are untouched;
    # this applies at creation only. Enforced exactly like a hand-set cap, so it
    # must be positive - `0` is an org whose agents can never answer, which the
    # `ck_organization_budget_positive` constraint already refuses.
    DEFAULT_ORG_MONTHLY_BUDGET_USD: Decimal | None = Decimal("100")

    STAV_NOK_PER_USD: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)

    DEFAULT_ORG_CURRENCY: CurrencyCode = "USD"
    CURRENCY_RATES: dict[str, Decimal] = Field(default_factory=lambda: {"USD": Decimal(1)})

    @model_validator(mode="after")
    def validate_currency_defaults(self) -> Settings:
        CurrencySettings(default_currency=self.DEFAULT_ORG_CURRENCY, rates=self.CURRENCY_RATES)
        return self

    @field_validator("DEFAULT_ORG_MONTHLY_BUDGET_USD")
    @classmethod
    def validate_default_org_budget(cls, v: Decimal | None) -> Decimal | None:
        """A default cap of zero or below would refuse every org's first run."""
        if v is not None and v <= 0:
            raise ValueError("DEFAULT_ORG_MONTHLY_BUDGET_USD must be positive, or unset for no cap")
        return v

    # Seconds the event loop may stop turning before the worker kills itself so
    # its supervisor replaces it; `0` or below switches the check off, which is
    # what a breakpoint needs. `cli/reload_supervisor.py` reads the same
    # variable from the environment for the judgement it makes from outside the
    # worker - one number, so switching the check off switches off both.
    # `app/core/watchdog.py` has the whole reasoning.
    EVENT_LOOP_WEDGED_AFTER: float = 15.0

    LOGFIRE_TOKEN: str | None = None
    LOGFIRE_CONSOLE: bool = False
    LOGFIRE_SERVICE_NAME: str = "agenticos"
    LOGFIRE_ENVIRONMENT: str = "development"
    # Where a stored trace id can be *read*. `LOGFIRE_TOKEN` is a write
    # credential and carries neither slug, so a deployment that traces
    # successfully still cannot build a URL into what it sent. Both unset is the
    # ordinary case and means no link is offered - the trace id is still
    # recorded, because it is useful to anybody with Logfire access.
    LOGFIRE_ORGANIZATION: str | None = None
    LOGFIRE_PROJECT: str | None = None
    # The Logfire deployment those slugs belong to. `logfire-us` and `logfire-eu`
    # are different hosts, and a link built for the wrong one 404s rather than
    # redirecting.
    LOGFIRE_BASE_URL: str = "https://logfire-us.pydantic.dev"

    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_DB: str = "agenticos"
    # Encrypt the connection to Postgres. Empty leaves it plaintext, which is fine
    # for both stores on one compose network and is the first thing a reviewer asks
    # about for a managed Postgres or one on another host (HIPAA 164.312(e), SOC 2
    # CC6.7). `require` encrypts; `verify-ca`/`verify-full` also check the server's
    # certificate against the CA file `PGSSLROOTCERT` names - asyncpg and libpq
    # both read that variable, and neither consults the OS trust store (#1418).
    POSTGRES_SSLMODE: str = ""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL(self) -> str:
        """Build async PostgreSQL connection URL."""
        url = (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )
        # asyncpg's parameter is `ssl`, not libpq's `sslmode`.
        return f"{url}?ssl={self.POSTGRES_SSLMODE}" if self.POSTGRES_SSLMODE else url

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL_SYNC(self) -> str:
        """Build sync PostgreSQL connection URL (for Alembic).

        The driver is named because SQLAlchemy 2.1 resolves a bare `postgresql://`
        to psycopg 3, which this project does not install.
        """
        url = (
            f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )
        # psycopg2 speaks libpq, whose parameter is `sslmode`.
        return f"{url}?sslmode={self.POSTGRES_SSLMODE}" if self.POSTGRES_SSLMODE else url

    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    # How long a caller waits for a free connection. Five seconds, not thirty:
    # under a burst a request that waited thirty was lost anyway, and the queue
    # of waiters held every connection long after the burst had passed - the
    # load suite's recovery phase failed 65-78% at 30 s and 5-20% at 5 s (#2219).
    # The handler answers the timeout `503` with `Retry-After`.
    DB_POOL_TIMEOUT: int = 5

    SECRET_KEY: str = "change-me-in-production-use-openssl-rand-hex-32"

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str, info: ValidationInfo) -> str:
        """Validate SECRET_KEY is secure in production."""
        if len(v) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters long")
        env = info.data.get("ENVIRONMENT", "local") if info.data else "local"
        if v == "change-me-in-production-use-openssl-rand-hex-32" and env == "production":
            raise ValueError(
                "SECRET_KEY must be changed in production! "
                "Generate a secure key with: openssl rand -hex 32"
            )
        return v

    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    # The longest a session lives from its sign-in, however often it refreshes;
    # the device then signs in again.
    SESSION_MAX_LIFETIME_DAYS: int = Field(default=30, ge=1)
    # How long after a rotation the refresh token it spent may still refresh
    # once, instead of reading as a replay that ends the session. A browser whose
    # refresh response never arrived - a VPN reconnecting, a laptop lid closing
    # mid-request - holds exactly that token, and so do two tabs refreshing at
    # once. Past the window the spent token is treated as stolen (#1519). 0 turns
    # the window off.
    REFRESH_REUSE_GRACE_SECONDS: int = Field(default=60, ge=0, le=600)
    # How long a parked tool call waits before the sweep denies it by timeout.
    # Three days spans a weekend, which is the gap an approval most often falls
    # into: the one that arrives on Friday afternoon is the one nobody decides,
    # and expiring it on Saturday would be expiring it for being asked at the
    # wrong hour. Long enough that a decision is never taken away from someone
    # who was going to make it; short enough that the queue has a ceiling.
    APPROVAL_EXPIRY_HOURS: int = 72
    # How long an agent's unanswered `ask_user` question keeps its run parked
    # before the run is ended with the question expired (#2064).
    QUESTION_EXPIRY_HOURS: int = 24
    # How long a chat turn goes on after the person who asked it has left - a
    # closed tab, a quit app, a dropped connection - before it is stopped (#2108).
    # The answer lands in the conversation and they are notified, so this bounds
    # spend on an answer that may never be read rather than gating the feature.
    # Long enough for a research or browsing task; a run still has its budget.
    # At most two hours, the `RUNNING_HORIZON` past which the conversation list
    # stops calling a run at work: a longer turn would go on unseen, and someone
    # reopening the thread could ask again over an answer still being written.
    CHAT_DETACHED_TURN_MINUTES: float = Field(default=60.0, gt=0, le=120)
    # How often the process executing a run stamps it alive, and how long a
    # `running` run may go without a sign of life before the sweep decides its
    # process died. The row is committed before the model is called (#12), so a
    # process killed mid-run leaves it `running` with nothing left to finish it
    # - "Working" in the chat, in Activity for ever, and blocking any trigger
    # whose resume it was. The beat makes a short ceiling safe however long a
    # model takes; eight missed beats is a dead process, not a busy one. It
    # does not have to be exact either: a live run the sweep flips anyway is
    # flipped back by its own terminal write, which lands later and wins.
    # Zero or below switches the sweep off.
    RUN_HEARTBEAT_SECONDS: float = Field(default=15.0, gt=0)
    STALE_RUN_REAPED_AFTER_SECONDS: float = 120.0
    # An eval case is an ordinary run on live traffic's caps and providers, so how
    # many run at once is bounded per run and per organization across its runs.
    EVAL_RUN_CONCURRENCY: int = 3
    EVAL_ORG_CONCURRENCY: int = 6
    # Reruns of a case that flipped against its baseline; zero confirms nothing.
    EVAL_RERUNS: int = 2
    # How old a matching baseline arm may be and still be reused - providers drift,
    # so an old one would compare against a different provider.
    EVAL_BASELINE_CACHE_HOURS: float = 24.0
    # A p-value of the test on confirmed flips at or above this is noise, not a verdict.
    EVAL_SIGNIFICANCE: float = 0.05
    # A relative change in cost, tokens or latency within this is "unchanged".
    EVAL_EFFICIENCY_TOLERANCE: float = 0.05
    # With no history on a model, a case is priced as this many tokens at the
    # model's own price; one with no known price falls back to a flat guess.
    EVAL_FALLBACK_INPUT_TOKENS: int = 2000
    EVAL_FALLBACK_OUTPUT_TOKENS: int = 400
    # An answer from an agent with tools takes this many requests more than one: each
    # tool call is answered in another request.
    EVAL_FALLBACK_TOOL_ROUNDS: int = Field(default=2, ge=0)
    EVAL_FALLBACK_CASE_COST_USD: Decimal = Decimal("0.05")
    EVAL_ESTIMATE_SAMPLE: int = 50
    # A running eval run whose worker has not said it is alive, nor started or
    # finished a case, for this long lost its worker. The worker says so every
    # `EVAL_HEARTBEAT_SECONDS` while it works.
    EVAL_ABANDONED_AFTER_MINUTES: float = 10.0
    EVAL_HEARTBEAT_SECONDS: float = 60.0
    # A suite set to run when a skill, context file or knowledge base changes waits this long
    # after the first change, so a burst of them is one run on the end state.
    EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS: int = 600
    ALGORITHM: str = "HS256"
    OAUTH_BRIDGE_ACCESS_KEY: SecretStr = SecretStr("")
    """Console-issued deployment key; server-only and never returned to the browser."""
    OAUTH_BRIDGE_URL: str = ""
    """Trusted HTTPS OAuth broker origin; empty keeps account consent fully local."""

    @field_validator("OAUTH_BRIDGE_URL")
    @classmethod
    def validate_oauth_bridge_url(cls, value: str) -> str:
        if not value:
            return value
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or url.path not in {"", "/"}
        ):
            raise ValueError("OAUTH_BRIDGE_URL must be an HTTPS origin")
        if any(ord(char) <= 32 or char == "\\" for char in value):
            raise ValueError("OAUTH_BRIDGE_URL must not contain whitespace or backslashes")
        _ = url.port
        return value.rstrip("/")

    FRONTEND_URL: str = "http://localhost:3000"
    PUBLIC_BASE_URL: str = "http://localhost:8000"

    # How long a phone number stays linked to an account before it has to be linked again.
    # A number is a claim of identity that outlives the person's hold on it - reassigned,
    # ported, taken over - so an SMS link lapses (#2082). 0 keeps links for ever.
    SMS_LINK_MAX_AGE_DAYS: int = 90

    # The scheme the desktop shell registers for the sign-in return (#1532).
    #
    # Google's authorization endpoint refuses an embedded user-agent, and the
    # handoff it asks for is the system browser with the result deep-linked back
    # to the app. A setting rather than a query parameter, because the callback
    # builds a redirect out of it: a scheme a caller could choose would be an open
    # redirect into whatever URL handler that machine has registered.
    DESKTOP_DEEP_LINK_SCHEME: str = "agenticos"

    AUTH_PASSWORD_SIGN_IN_FORCE_ENABLED: bool = False
    """Operator recovery override; restart API replicas after changing it."""

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/v1/oauth/google/callback"

    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: SecretStr = SecretStr("")
    GITHUB_REDIRECT_URI: str = "http://localhost:8000/api/v1/oauth/github/callback"

    # A generic OpenID Connect provider - Entra ID, Okta, Keycloak, anything that
    # publishes a discovery document. A company deploying this on its own
    # infrastructure runs an identity provider and will not mint local passwords
    # for its staff; without this, its MFA and its offboarding are solved twice
    # (#1419). Configured by discovery alone: the issuer is the only URL, and the
    # authorization, token and JWKS endpoints come from
    # `<issuer>/.well-known/openid-configuration` rather than from three more
    # settings a deployment can get subtly wrong.
    OIDC_ISSUER: str = ""
    OIDC_CLIENT_ID: str = ""
    OIDC_CLIENT_SECRET: str = ""
    OIDC_REDIRECT_URI: str = "http://localhost:8000/api/v1/oauth/oidc/callback"
    # Beyond `openid email profile` a deployment may need its provider's own
    # scope to get the claims back - Entra ID's `User.Read`, a Keycloak client
    # scope. Space-separated, as the OAuth parameter itself is.
    OIDC_SCOPES: str = "openid email profile"
    # Space-separated, provider-specific contexts that mean MFA was completed.
    OIDC_REQUIRED_ACR_VALUES: str = ""

    @model_validator(mode="after")
    def validate_oidc_authentication_context(self) -> Settings:
        if self.OIDC_REQUIRED_ACR_VALUES.split() and (
            not self.OIDC_ISSUER
            or not self.OIDC_CLIENT_ID
            or "openid" not in self.OIDC_SCOPES.split()
        ):
            raise ValueError(
                "OIDC_REQUIRED_ACR_VALUES requires an OIDC client and the openid scope"
            )
        return self

    # A provider's own name for "this address is confirmed", beyond the two
    # recognised already (`email_verified`, and Entra ID's `xms_edov`). Empty
    # unless a deployment's provider names it something else again.
    OIDC_VERIFIED_CLAIM: str = ""
    # The claim carrying the groups a person is in - `groups` for Entra ID,
    # Okta and a Keycloak group-membership mapper. Empty means OIDC sign-ins do
    # not touch memberships at all; set, each sign-in reconciles the person's
    # directory-managed memberships against the organizations' directory group
    # mappings (#1773). A claim that is configured but absent from a token is
    # read as "in no groups", because that is what the providers that omit an
    # empty list mean by it.
    OIDC_GROUPS_CLAIM: str = ""
    # Matrix homeservers whose accounts are made only by this deployment's OIDC
    # sign-in (#3736): the Matrix Authentication Service with passwords and
    # registration off, the localpart imported from `preferred_username` as sent,
    # with `action: require`. A JSON object from each server name to the
    # homeserver's client URL, `{"example.org": "https://matrix.example.org"}`. A sender
    # `@alice:example.org` reaching a bot whose homeserver URL is that one is
    # linked to the member who signed in here as `alice`; a bot pointed anywhere
    # else is not believed about who sends from `example.org`. A username belongs
    # to the first account presenting it here, so set this only for a provider
    # that never reuses a username or lets people change their own. The
    # homeserver's administrators can then act as any member with a recorded
    # username and no second factor. Accounts on that
    # server the provider did not make - a `mas-cli` bot, an appservice user, a
    # bridge's puppets - are trusted by localpart too, so no provider username
    # may equal one of them. Empty, the default, links nobody this way and does
    # not record usernames.
    MATRIX_OIDC_HOMESERVERS: dict[str, str] = {}

    @field_validator("MATRIX_OIDC_HOMESERVERS")
    @classmethod
    def validate_matrix_oidc_homeservers(cls, v: dict[str, str]) -> dict[str, str]:
        """Server names case-folded and URLs canonical; refuse a name or URL the vouch cannot use.

        Read with the same rules the vouch applies (`app.core.matrix_ids`): a
        name written as a URL or a user id, or a URL with credentials, a query
        or a fragment, would otherwise start fine and match nobody, silently.
        """
        homeservers: dict[str, str] = {}
        for name, url in v.items():
            folded = server_name(name.strip())
            if folded is None:
                raise ValueError(
                    f"MATRIX_OIDC_HOMESERVERS names {name!r}, which is not a Matrix server "
                    "name - a host name and an optional port, as in `example.org`"
                )
            try:
                homeservers[folded] = canonical_matrix_server(url.strip())
            except ValueError as exc:
                raise ValueError(
                    f"MATRIX_OIDC_HOMESERVERS maps {name!r} to {url!r}, which is not the "
                    f"homeserver's client URL: {exc}"
                ) from None
        return homeservers

    @model_validator(mode="after")
    def validate_matrix_oidc_issuer(self) -> Settings:
        if self.MATRIX_OIDC_HOMESERVERS and not self.OIDC_ISSUER:
            raise ValueError(
                "MATRIX_OIDC_HOMESERVERS needs OIDC_ISSUER - usernames come from its sign-in"
            )
        return self

    # Signing in with a directory account - Active Directory, OpenLDAP, FreeIPA -
    # by binding as it (#1773). Empty `LDAP_URL` switches it off and the sign-in
    # route answers 404, as an unconfigured OIDC issuer does. `ldaps://` is TLS
    # from the first byte; `ldap://` must either upgrade with StartTLS or be
    # allowed in plaintext explicitly, because a bind sends the password.
    LDAP_URL: str = ""
    LDAP_START_TLS: bool = False
    LDAP_ALLOW_PLAINTEXT: bool = False
    # A PEM bundle to verify the directory's certificate against, for a directory
    # signed by a company CA. Empty uses the system trust store.
    LDAP_CA_CERT_FILE: str = ""
    # The service account a sign-in searches with before binding as the person.
    # Both empty searches anonymously, which some directories allow and Active
    # Directory does not.
    LDAP_BIND_DN: str = ""
    LDAP_BIND_PASSWORD: str = ""
    LDAP_USER_BASE_DN: str = ""
    # `{username}` is what the person typed, escaped for a filter. The default
    # finds an account by any of the four names people sign in with.
    LDAP_USER_FILTER: str = (
        "(&(objectClass=person)(|(uid={username})(sAMAccountName={username})"
        "(userPrincipalName={username})(mail={username})))"
    )
    LDAP_EMAIL_ATTRIBUTE: str = "mail"
    LDAP_NAME_ATTRIBUTE: str = "displayName"
    # The account's stable identifier - `entryUUID` on OpenLDAP and FreeIPA,
    # `objectGUID` on Active Directory. The account is keyed on it rather than on
    # the address, for the reason OIDC is keyed on `sub`.
    LDAP_ID_ATTRIBUTE: str = "entryUUID"
    LDAP_GROUP_ATTRIBUTE: str = "memberOf"
    # For a directory without `memberOf`: search here for groups instead, with a
    # filter taking `{dn}` and `{username}`. Active Directory's nested groups are
    # `(member:1.2.840.113556.1.4.1941:={dn})`.
    LDAP_GROUP_BASE_DN: str = ""
    LDAP_GROUP_FILTER: str = "(member={dn})"
    # Whole seconds: `ldap3` packs the read timeout into a `timeval` with
    # `struct.pack('LL', ...)` on Linux and macOS, where a float fails every
    # connection with "required argument is not an integer".
    LDAP_TIMEOUT_SECONDS: int = Field(default=10, gt=0)

    # Integrated Windows sign-in: a browser on a domain-joined machine hands over
    # its Kerberos ticket through SPNEGO and nobody types a password (#1773). It
    # resolves the principal through the directory above, so it needs `LDAP_URL`,
    # and the `kerberos` extra for `gssapi`.
    KERBEROS_ENABLED: bool = False
    # The keytab holding this service's key. Empty uses the default keytab
    # (`KRB5_KTNAME`, else `/etc/krb5.keytab`).
    KERBEROS_KEYTAB: str = ""
    # `HTTP/agenticos.corp.example.com@CORP.EXAMPLE.COM`. Empty accepts a ticket
    # for any principal the keytab holds.
    KERBEROS_SERVICE_PRINCIPAL: str = ""
    # `{principal}` is the full `user@REALM`, `{username}` the part before `@`.
    LDAP_KERBEROS_FILTER: str = "(userPrincipalName={principal})"

    @model_validator(mode="after")
    def validate_directory_sign_in(self) -> Settings:
        """A directory configuration that would send a password in the clear, or find nobody, is refused.

        Checked at startup rather than at the first sign-in: a typo here would
        otherwise surface as every person in the company being told their
        password is wrong.
        """
        if self.KERBEROS_ENABLED and not self.LDAP_URL:
            raise ValueError(
                "KERBEROS_ENABLED needs LDAP_URL - a ticket names a principal, and the "
                "directory is what turns it into an address and a set of groups"
            )
        if self.LDAP_URL and self.OIDC_GROUPS_CLAIM:
            # Each reports groups in its own identifiers - a DN from LDAP, an
            # object id or a path from OIDC - and the sync reconciles a person's
            # directory memberships against whichever signed them in, so
            # alternating sign-in methods would remove and recreate their access.
            raise ValueError(
                "Set LDAP_URL or OIDC_GROUPS_CLAIM, not both - two sources of directory "
                "groups would undo each other's memberships at every sign-in"
            )
        if not self.LDAP_URL:
            return self
        if not self.LDAP_URL.startswith(("ldap://", "ldaps://")):
            raise ValueError("LDAP_URL must start with ldaps:// or ldap://")
        if self.LDAP_URL.startswith("ldaps://") and self.LDAP_START_TLS:
            raise ValueError(
                "LDAP_START_TLS is for ldap:// - an ldaps:// connection is already TLS"
            )
        if (
            self.LDAP_URL.startswith("ldap://")
            and not self.LDAP_START_TLS
            and not self.LDAP_ALLOW_PLAINTEXT
        ):
            raise ValueError(
                "An ldap:// URL sends every sign-in's password in the clear. Use ldaps://, "
                "set LDAP_START_TLS=true, or set LDAP_ALLOW_PLAINTEXT=true to accept that"
            )
        if not self.LDAP_USER_BASE_DN:
            raise ValueError("LDAP_USER_BASE_DN is required when LDAP_URL is set")
        if "{username}" not in self.LDAP_USER_FILTER:
            raise ValueError("LDAP_USER_FILTER must contain {username}")
        if bool(self.LDAP_BIND_DN) != bool(self.LDAP_BIND_PASSWORD):
            raise ValueError("Set LDAP_BIND_DN and LDAP_BIND_PASSWORD together, or neither")
        if (
            self.LDAP_GROUP_BASE_DN
            and "{dn}" not in self.LDAP_GROUP_FILTER
            and ("{username}" not in self.LDAP_GROUP_FILTER)
        ):
            raise ValueError("LDAP_GROUP_FILTER must contain {dn} or {username}")
        if self.KERBEROS_ENABLED and not (
            "{principal}" in self.LDAP_KERBEROS_FILTER or "{username}" in self.LDAP_KERBEROS_FILTER
        ):
            raise ValueError("LDAP_KERBEROS_FILTER must contain {principal} or {username}")
        return self

    VAULT_MASTER_KEY: str = ""
    # Every master key the vault may unwrap with, by version - the staged form
    # for rotation: `{"1": "<old>", "2": "<new>"}` makes 2 the current version
    # while rows sealed under 1 stay readable until `agenticos cmd vault-rotate`
    # has re-wrapped them. When set it is the whole truth; the single
    # `VAULT_MASTER_KEY` above is shorthand for version 1.
    VAULT_MASTER_KEYS: dict[int, str] = {}

    @model_validator(mode="after")
    def validate_vault_master_keys(self) -> Settings:
        """A deployment holding real credentials must say which key seals them.

        An unset master key falls back to `SECRET_KEY`, whose default is a
        string published in this repository - acceptable on a laptop, and a
        vault sealed under a public key everywhere else. Staging is a
        first-class deployment here, so the refusal covers it too, not only
        production (#8).
        """
        if self.VAULT_MASTER_KEY and self.VAULT_MASTER_KEYS:
            raise ValueError(
                "Set either VAULT_MASTER_KEY or VAULT_MASTER_KEYS, not both - two sources "
                "for the current master key make it ambiguous which one seals new secrets"
            )
        for version, key in self.VAULT_MASTER_KEYS.items():
            if version < 1:
                raise ValueError("VAULT_MASTER_KEYS versions must be positive integers")
            if not key:
                raise ValueError(f"VAULT_MASTER_KEYS[{version}] must not be empty")
        if self.ENVIRONMENT not in ("local", "development") and not (
            self.VAULT_MASTER_KEY or self.VAULT_MASTER_KEYS
        ):
            raise ValueError(
                "VAULT_MASTER_KEY must be set outside local/development - without it the "
                "vault falls back to SECRET_KEY. Generate one with: openssl rand -hex 32"
            )
        return self

    API_KEY: str = "change-me-in-production"
    API_KEY_HEADER: str = "X-API-Key"

    @field_validator("API_KEY")
    @classmethod
    def validate_api_key(cls, v: str, info: ValidationInfo) -> str:
        """Validate API_KEY is set in production."""
        env = info.data.get("ENVIRONMENT", "local") if info.data else "local"
        if v == "change-me-in-production" and env == "production":
            raise ValueError(
                "API_KEY must be changed in production! "
                "Generate a secure key with: openssl rand -hex 32"
            )
        return v

    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str | None = None
    REDIS_DB: int = 0
    # Encrypt the connection to Redis. redis-py reads TLS off the URL scheme, so
    # this switches `redis://` for `rediss://`, and the URL also demands a valid
    # chain and a matching hostname - stated rather than left to redis-py's
    # defaults, which have flipped between releases. The CA is whatever bundle
    # OpenSSL trusts, so a private one is named with `SSL_CERT_FILE` (#1418).
    REDIS_SSL: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def REDIS_URL(self) -> str:
        """Build Redis connection URL."""
        scheme = "rediss" if self.REDIS_SSL else "redis"
        verify = "?ssl_cert_reqs=required&ssl_check_hostname=true" if self.REDIS_SSL else ""
        if self.REDIS_PASSWORD:
            return (
                f"{scheme}://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}"
                f"/{self.REDIS_DB}{verify}"
            )
        return f"{scheme}://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}{verify}"

    # What one caller may ask the public run API for, per minute. Keyed on the
    # caller rather than on their address: the endpoint is authenticated, and an
    # office behind one NAT is not one caller.
    RATE_LIMIT_RUN_PER_MINUTE: int = 30
    # How often one caller may ask for a personal-data export, per hour rather
    # than per minute. It is the one route that assembles everything about a
    # person into a single document, which is the shape of a data breach when
    # the caller is not who they claim to be - and nobody legitimately needs it
    # twice in a day. Low enough that a stolen session cannot quietly walk the
    # deployment's people, high enough that a person retrying a failed download
    # is not locked out (#1421).
    RATE_LIMIT_EXPORT_PER_HOUR: int = 5
    # How much conversation text one personal-data export may carry, in
    # characters. The document is assembled and serialized whole, and a message
    # has no length ceiling of its own, so without this the caller decides how
    # much memory a worker spends and five concurrent exports of a thread
    # somebody has been filling take the container with them. Roughly 16 MB of
    # text, which is far more than any real transcript and far less than the
    # 2560 MB the shipped container has (#1421).
    PERSONAL_DATA_EXPORT_MAX_CHARS: int = 16_000_000
    # How often one address may ask to be admitted to a widget or a hosted page,
    # per minute. Admission only - what a visitor may say once admitted is the
    # embed's own `rate_limit_per_minute`, counted per visitor.
    RATE_LIMIT_EMBED_PER_MINUTE: int = 20
    # How many files one visitor may upload to one page, per minute. Counted per
    # address first and then per (page, visitor), in the shared Redis, because
    # this is the first thing on this surface that *stores* something: a limit on
    # how fast a stranger may write bytes to the deployment's disk. Address first
    # because the continuity key is minted by the browser, so counting only that
    # bounds nothing - a script varies it per file.
    RATE_LIMIT_EMBED_UPLOAD_PER_MINUTE: int = 5
    # How often one hosted page may be configured, per minute. Per page and not
    # per address, because that config is fetched server-side by the frontend: on
    # that one route every visitor arrives as the same caller, so an address
    # counts nobody. Wide, because it bounds a page rather than rationing
    # visitors - what rations spend is the socket, counted per address.
    RATE_LIMIT_HOSTED_PAGE_PER_MINUTE: int = 240
    # How many submissions one workflow's public form takes in a minute. Counted
    # per form, for the hosted page's reason: the console's server forwards them,
    # so every visitor arrives as the same caller. Each one is a run, so this is
    # what bounds a stranger's spend on the form's publisher.
    RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE: int = 20
    # How many deliveries one workflow webhook (or GitHub trigger) may start runs
    # from in a minute, counted per exposure once the signature has verified and
    # the delivery would start one: a sender holding the secret starts a run per
    # delivery, each one spending the workflow's budget. Anybody else, and the
    # deliveries a trigger skips, spend nothing of it.
    RATE_LIMIT_WORKFLOW_WEBHOOK_PER_MINUTE: int = Field(default=60, gt=0)
    # How many requests one address may send the webhook doors in a minute,
    # whatever they carry, counted before anything is read. Wide: senders such as
    # GitHub deliver for many hooks from a few addresses.
    RATE_LIMIT_WORKFLOW_WEBHOOK_IP_PER_MINUTE: int = Field(default=600, gt=0)
    # Shared fixed-hour allowances for external workflow email, counted by
    # unique recipient before submission, across runs, workers and organizations.
    WORKFLOW_EMAIL_MAX_PER_PRINCIPAL_PER_HOUR: int = Field(default=100, gt=0)
    WORKFLOW_EMAIL_MAX_PER_ORG_PER_HOUR: int = Field(default=500, gt=0)
    WORKFLOW_EMAIL_MAX_PER_DEPLOYMENT_PER_HOUR: int = Field(default=1000, gt=0)
    # How many auth attempts one caller gets per minute - login, register, token
    # refresh, and the reset/magic-link request and verify routes. Counted per IP
    # and, where the body carries one, per submitted address, both in the shared
    # Redis: the IP bounds the unauthenticated DoS bcrypt makes possible, the
    # address bounds a brute force against one account. Low, because a person
    # signing in does it a handful of times and a script does it thousands.
    RATE_LIMIT_AUTH_PER_MINUTE: int = 10
    # How many ML service calls one caller gets per minute. These are the
    # heaviest synchronous endpoints on the API - an OCR pass is CPU-bound
    # seconds on a thread, a transcription is a call to somebody else's engine -
    # so the ceiling is about what one integration can do to a worker, not about
    # what a stranger can reach: this surface is authenticated.
    RATE_LIMIT_ML_PER_MINUTE: int = 30
    # How many table writes one member may make per minute, counted per member
    # and organization in the shared Redis: a record create, update, upsert or
    # delete, and a table create, rename, archive or schema change. Every one of
    # them stores a snapshot in history, and a receipt when an idempotency key
    # rides along, so a member editing one cell back and forth is the way a
    # tenant grows a shared database with tiny requests (#1823). Wide enough
    # for an import script or a person editing by hand, narrow enough that a
    # loop is refused after a minute rather than after a night.
    RATE_LIMIT_TABLE_WRITES_PER_MINUTE: int = Field(default=300, gt=0)
    # How many times one member may load a live page's data per minute, counted
    # per member and organization. Every load runs each binding's view as a
    # query, so this bounds what an open page with auto-refresh, or a loop
    # calling the route, costs the database. Kept per process while the shared
    # Redis cannot count.
    RATE_LIMIT_ARTIFACT_DATA_PER_MINUTE: int = Field(default=30, gt=0)
    # How many times a public page's data may be read from the tables per minute,
    # counted per page across every visitor. Only a read that missed the short
    # in-process cache counts, so a busy page is bounded by this, not by its audience.
    RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE: int = Field(default=60, gt=0)
    # The most bytes of records one process keeps for public pages' short in-process
    # cache; the oldest reads go first, and a read over it is never kept.
    ARTIFACT_PUBLIC_DATA_CACHE_BYTES: int = Field(default=32 * 1024 * 1024, ge=1024)
    # How many requests to share a page or to open one a member may file per hour,
    # counted per member and organization. Each one notifies the page's owner, so
    # this bounds what one person can make arrive in somebody's inbox.
    RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR: int = Field(default=10, gt=0)
    # How many runs one member may start from one page's actions per minute, counted
    # per member, organization and page. A page's script is untrusted; the console asks
    # the person before each run, and this bounds a frame that asks in a loop.
    RATE_LIMIT_ARTIFACT_ACTIONS_PER_MINUTE: int = Field(default=10, gt=0)
    # Count retained rooms and human post storage even after archiving.
    # Only deleting the room releases its charge.
    ROOMS_MAX_PER_MEMBER: int = Field(default=50, ge=1)
    ROOMS_MAX_PER_ORGANIZATION: int = Field(default=500, ge=1)
    ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION: int = Field(default=1_073_741_824, ge=1)
    # Voice calls in rooms go from browser to browser. Behind different networks the
    # browsers need a STUN server to learn their own address and, where that is not
    # enough, a TURN relay. Empty by default: a public STUN server would learn the
    # address of everybody who joins a call. The secret is coturn's
    # `static-auth-secret`; browsers get a password made from it for one day at most.
    ROOM_CALL_STUN_URLS: list[str] = []
    ROOM_CALL_TURN_URLS: list[str] = []
    ROOM_CALL_TURN_SECRET: str = ""
    # Virtual Tables quotas, per organization. Every one is a ceiling on what one
    # tenant may store in the shared PostgreSQL, and a write over one is refused
    # with QUOTA_EXCEEDED and audited without its content (#1823). Tables count
    # archived ones, because a table is never deleted and its rows stay.
    TABLES_MAX_PER_ORGANIZATION: int = Field(default=200, gt=0)
    TABLES_MAX_RECORDS_PER_TABLE: int = Field(default=100_000, gt=0)
    # The serialized size of one record's values, in bytes. It bounds a create's
    # and a delete's history snapshot and a receipt's copy, since each holds one
    # record at most.
    TABLES_MAX_RECORD_BYTES: int = Field(default=1_000_000, ge=1)
    # Aggregate PostgreSQL JSONB payload storage: records, history, receipts and outbox.
    TABLES_MAX_STORAGE_BYTES_PER_ORGANIZATION: int = Field(default=1_073_741_824, ge=1)
    # The largest CSV file a table imports in the background. Its parts are kept in
    # file storage only until the import ends, or a day for an upload left unfinished.
    TABLES_MAX_IMPORT_BYTES: int = Field(default=100 * 1024 * 1024, ge=1)
    # What one organization's imports may hold in file storage at once: each unfinished
    # import reserves its whole file, an ended one what it received until it is removed.
    TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION: int = Field(default=10_737_418_240, ge=1)
    # How long an idempotency receipt answers a retry. After it, the same key is
    # a new write. Also the bound on how long a receipt's full copy of a record
    # is kept.
    TABLES_RECEIPT_TTL_HOURS: int = Field(default=24, gt=0)
    # How long a dispatched outbox row is kept. Undispatched rows are events the
    # table-trigger consumer has not judged yet, and wait for the setting below.
    TABLES_OUTBOX_RETENTION_DAYS: int = Field(default=3, gt=0)
    # How long an *undispatched* outbox row is kept before it is dropped anyway.
    # The table-trigger heartbeat (#1785) marks every row it judges, so a row
    # this old means the worker has not run for that long. This is a dead-letter
    # cutoff, not a claim the event was delivered: past it, the row is gone and
    # no trigger will ever start for that record. Long, so a worker brought back
    # after an outage has a generous window to catch up on its backlog first.
    TABLES_OUTBOX_UNDISPATCHED_RETENTION_DAYS: int = Field(default=30, gt=0)
    # How long a record's history is kept, counted from the change, for a deleted
    # record as much as a live one.
    TABLES_HISTORY_RETENTION_DAYS: int = Field(default=365, gt=0)
    # How many quota-refusal audit entries this process writes at once. Moving that
    # write off the request's own connection pool (so a burst of refusals cannot
    # drain it) left it otherwise unbounded, opening one live connection per
    # refusal; this caps it the way CHAT_CONVERT_MAX_CONCURRENCY and
    # ML_MAX_CONCURRENT_PARSES cap their own pools of concurrent work.
    TABLES_MAX_CONCURRENT_QUOTA_AUDITS: int = Field(default=4, gt=0)
    # How many requests one organization API key may make per minute, across
    # every public route. A key is a program, not a person, so the bound is on
    # what one integration can do to the deployment; a run or an ML call is
    # additionally counted against its own, smaller limit.
    RATE_LIMIT_API_KEY_PER_MINUTE: int = 600
    # Composer dictations per person per minute (#1797). Its own bucket so a person
    # dictating does not spend an integration's ML quota, or the other way round.
    RATE_LIMIT_DICTATION_PER_MINUTE: int = 10
    # Voice previews per person per minute (#54): the Builder's ▶ beside a voice.
    # Each uncached one is a short paid session on the organization's realtime
    # provider, outside every model budget.
    RATE_LIMIT_VOICE_PREVIEW_PER_MINUTE: int = 6
    # Dictations a visitor may send from a hosted page or a widget, per minute
    # (#1797). Counted per address first, then - for a `jwt` widget - per visitor
    # by the token's subject. Each one is a paid call to the organization's
    # speech-to-text provider, outside every model budget.
    RATE_LIMIT_EMBED_DICTATION_PER_MINUTE: int = 6
    # Dictations one hosted page or widget accepts from everybody together, per
    # minute. The ceiling on what a leaked or public link costs: this many
    # recordings a minute, each at most the organization's longest dictation.
    RATE_LIMIT_EMBED_DICTATION_PER_LINK_PER_MINUTE: int = 10
    # Voice calls one address may start on a hosted page or a widget, per minute
    # (#54). Each is a paid realtime session, so it is counted before the key is
    # looked up, the way dictation is.
    RATE_LIMIT_EMBED_VOICE_PER_MINUTE: int = 3
    # Voice calls one hosted page or widget accepts from everybody together, per
    # minute. The ceiling on what a leaked link costs: this many calls a minute,
    # each at most the organization's longest call, within its monthly minutes.
    RATE_LIMIT_EMBED_VOICE_PER_LINK_PER_MINUTE: int = 6
    # Whether `X-Forwarded-For` names the caller. Off by default because the
    # header is set by whoever is calling, so trusting it unconditionally is a
    # per-IP limit anybody bypasses by varying one string. On costs the mirror
    # image: behind a proxy every visitor arrives as the proxy and shares one
    # bucket. Turn it on when a proxy is the only thing that can reach this
    # deployment - see `docs/configuration.md`.
    # Map tiles one address may fetch through this deployment in a minute (#2302).
    # A map is a few dozen tiles and panning adds more; the bound is what keeps
    # the deployment from being anybody's free proxy to its tile server.
    RATE_LIMIT_MAP_TILES_PER_MINUTE: int = 600
    RATE_LIMIT_TRUST_FORWARDED_FOR: bool = False
    # Concurrent voice calls one person may hold (#54). One by default: a second
    # tab's call is almost always a mistake, and each is billed.
    VOICE_MAX_CALLS_PER_USER: int = 1
    # Concurrent voice calls one hosted page or widget may hold, from everybody
    # together (#54). Visitors have no account to count against, so this is what
    # stops a leaked link from spending the organization's monthly minutes - and
    # with them every member's calls - in parallel.
    VOICE_MAX_CALLS_PER_EMBED: int = 3

    # The background workers (`python -m app.worker`, #2219). Each process serves
    # the pools in `WORKER_POOLS`; a deployment that wants ingestion on its own
    # container runs two workers, one with `agent,eval,system,workflow` and one
    # with `ingest`.
    WORKER_POOLS: str = "agent,eval,ingest,system,workflow"
    # Agent runs at once per worker process. They wait on models rather than
    # compute, so this is bounded by the database pool and the providers' rate
    # limits more than by CPU.
    WORKER_AGENT_CONCURRENCY: int = Field(default=10, ge=1)
    # Eval runs at once per worker process. Each holds its slot for the whole run,
    # hours over a large dataset, while its cases are bounded separately by
    # `EVAL_RUN_CONCURRENCY` and `EVAL_ORG_CONCURRENCY`.
    WORKER_EVAL_CONCURRENCY: int = Field(default=4, ge=1)
    # Workflow nodes at once per worker process. Most wait on a network call, a
    # sandbox or a timer, but one holding a file takes up to `WORKFLOW_RUN_MAX_FILE_BYTES`
    # of memory, so size the worker for this many of them.
    WORKER_WORKFLOW_CONCURRENCY: int = Field(default=5, ge=1)
    # Sweeps, cleanups and reports at once per worker process.
    WORKER_SYSTEM_CONCURRENCY: int = Field(default=4, ge=1)
    # Child processes of the ingest pool: one parse each at a time. Each holds an
    # imported application (about 450 MB) plus what its parse needs.
    WORKER_INGEST_CHILDREN: int = Field(default=2, ge=1)
    # The memory one ingest child may hold, with whatever it started, before the
    # watchdog stops it and the job is written down as over the limit. Below the
    # container's own limit, so the watchdog - which says why - acts before the
    # kernel does.
    WORKER_INGEST_MEMORY_MB: int = Field(default=1536, ge=256)
    # Jobs an ingest child runs before it is replaced, so a parser that leaks a
    # little per document is bounded by the recycling.
    WORKER_INGEST_MAX_JOBS: int = Field(default=100, ge=1)
    # Seconds without a job after which an ingest child is stopped, giving its
    # memory back; the next file then waits for a new one to import the
    # application. 0 keeps the children running.
    WORKER_INGEST_IDLE_SECONDS: int = Field(default=0, ge=0)
    # How long a claimed job is held without a heartbeat. A worker that dies
    # gives its jobs back this long after it stopped, at the latest.
    WORKER_LEASE_SECONDS: int = Field(default=60, ge=10)
    # Worker deaths in a row, across a kind's jobs, that pause the kind and tell
    # the deployment's owners. A single job's own attempts already stop it from
    # looping; this stops a kind from killing workers job after job.
    WORKER_BREAKER_DEATHS: int = Field(default=5, ge=2)
    # The file the container's health check reads: touched after every heartbeat
    # that reached the database. The compose probes read the same variable.
    WORKER_HEALTH_FILE: str = "/tmp/agenticos-worker-alive"  # noqa: S108 - per-container
    # Finished jobs kept for the panel; older ones are deleted daily.
    BACKGROUND_JOB_RETENTION_DAYS: int = Field(default=14, ge=1)

    # Nothing about embeddings or parsing is a setting. The model, the provider
    # and the vault key that pays are recorded on the collection; where a local
    # embedding or OCR server answers is a `service_connections` row an organization
    # (or the deployment's administrator) registers in the product; a LlamaParse
    # key is a vault entry the collection's ingestion configuration names. Each
    # of these was an environment variable once, and each was one address or one
    # key for every tenant, visible to none of them.

    # Where sandboxes run is deliberately *not* a setting. It is a row per
    # organization in `sandbox_connections`, with its token in the vault: a
    # deployment can hold more than one host, a token that authorises running
    # commands belongs where every other credential lives, and neither of those
    # is expressible in an environment variable. See
    # `app/db/models/sandbox_connection.py`.
    #
    # The token `make sandbox-token` generated, read here for exactly one purpose:
    # offering it to the vault. The service it belongs to was started with it from
    # this same file, so asking an operator to find and paste a value this process
    # can already see is friction with nothing behind it. It is never used to reach
    # a host - `resolve` unseals the vault entry a connection names, and that stays
    # the only path - so a deployment that leaves this unset loses a convenience and
    # nothing else.
    SANDBOXD_TOKEN: str = ""

    # How much of an agent's `state` workspace the platform will store, per
    # workspace. It lives in a JSONB column, so this is a real ceiling on a real
    # row rather than a policy: past it, writes are refused with a message the
    # model reads. A run holds the whole document in memory, so the ceiling is
    # also what one open workspace may cost the API process.
    # A 100 MiB binary file needs about 134 MiB after base64 encoding.
    SANDBOX_STATE_MAX_BYTES: int = 160 * 1024 * 1024
    # Above this, an attached image is written to the workspace and *not* also
    # sent inline. Below it the model gets both: it should see the picture, and
    # it should be able to run something over the file. The ceiling is where
    # paying for the bytes twice stops being worth it.
    SANDBOX_INLINE_IMAGE_MAX_BYTES: int = 5 * 1024 * 1024
    # Off: a check adds 20-400 ms to every model request (docs/projects.md#what-a-check-costs).
    PROJECT_STALE_FILE_NOTICES: bool = False

    # A hard ceiling on one workflow graph. `analyze_graph` (app.workflows.graph.validate)
    # retains an ancestor set per node - up to O(n^2) total memberships for a linear
    # chain of n nodes (the dominator sets it replaced took ~330 MiB of traced
    # allocation at 4,000 nodes in an isolated benchmark) - and the console routes that accept a graph are explicitly
    # unmetered (SECURITY.md's hardening checklist), so an unbounded graph is a
    # resource-exhaustion vector rather than only a slow request. Checked before a
    # draft is even persisted, not only at publish.
    WORKFLOW_GRAPH_MAX_NODES: int = Field(default=500, gt=0)
    WORKFLOW_GRAPH_MAX_EDGES: int = Field(default=2000, gt=0)
    WORKFLOW_GRAPH_MAX_BINDINGS: int = Field(default=2000, gt=0)
    # The largest payload a run may be started with, as compact JSON. It is stored
    # on the run's row and read at every `core.input` dispatch, and the surfaces
    # that supply it are open to API keys and webhooks (#1792), so an unbounded one
    # is a row anyone who may start a run can grow without limit.
    WORKFLOW_RUN_MAX_INPUT_BYTES: int = Field(default=262_144, gt=0)
    # What the files workflow steps write may add up to: per run, and per
    # organization across every run that still holds its files. `http.download`
    # bounds one file only, and a run keeps its files for as long as the run is
    # kept, so without a total a loop of downloads fills the storage. A step that
    # would pass either ceiling fails with `FILE_QUOTA_EXCEEDED` and stores nothing.
    WORKFLOW_RUN_MAX_FILE_BYTES: int = Field(default=1_073_741_824, gt=0)
    WORKFLOW_ORG_MAX_FILE_BYTES: int = Field(default=21_474_836_480, gt=0)
    # How long a webhook delivery whose graph answers it (`webhook.respond`) holds
    # its request open for that answer. Past it the sender gets the `202` a
    # delivery without one gets, and the run goes on; a proxy in front with a
    # shorter read timeout cuts the wait first.
    WORKFLOW_WEBHOOK_RESPONSE_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0, le=300)

    # How long a `workflow-dispatch-node` claim holds a `DispatchOutbox` row
    # before `workflow-reconcile` treats it as abandoned and reclaims it. Long
    # enough that an ordinary node call is never reclaimed out from under
    # itself; short enough that a worker that dies mid-call is noticed within
    # one reconcile tick rather than stalling the run indefinitely.
    WORKFLOW_DISPATCH_LEASE_SECONDS: float = Field(default=120.0, gt=0)
    # The retry schedule of a node whose `policy` sets none - a node's own
    # `policy.retry` replaces all three. The ceiling counts failed and
    # interrupted attempts only - an attempt that waits (an approval, a backoff
    # the node asked for) does not use it up - and the backoff doubles from the
    # base per such attempt, capped at the max.
    WORKFLOW_RETRY_CEILING: int = Field(default=3, gt=0)
    WORKFLOW_RETRY_BACKOFF_BASE_SECONDS: float = Field(default=5.0, gt=0)
    WORKFLOW_RETRY_BACKOFF_MAX_SECONDS: float = Field(default=300.0, gt=0)

    # Inline attempt, run and webhook payloads share one encoded byte budget.
    WORKFLOW_NODE_MAX_OUTPUT_BYTES: int = Field(default=10_485_760, gt=0)
    WORKFLOW_RUN_MAX_INLINE_RESULT_BYTES: int = Field(default=67_108_864, gt=0)
    WORKFLOW_ORG_MAX_INLINE_RESULT_BYTES: int = Field(default=1_073_741_824, gt=0)

    # What one `control.foreach` may iterate. The list is frozen into the
    # loop's first attempt before any iteration starts, so it is bounded in
    # count and in stored size - a longer list is refused, never truncated.
    # Nesting is bounded at publish, and every node run a run creates, loop
    # iterations included, counts against the per-run ceiling.
    WORKFLOW_FOREACH_MAX_ITEMS: int = Field(default=1000, gt=0)
    WORKFLOW_FOREACH_MAX_MANIFEST_BYTES: int = Field(default=1_048_576, gt=0)
    # Latest yielded/error payloads are measured in SQL before Python loads them.
    WORKFLOW_FOREACH_MAX_OUTPUT_BYTES: int = Field(default=10_485_760, gt=0)
    WORKFLOW_FOREACH_MAX_DEPTH: int = Field(default=3, gt=0)
    WORKFLOW_RUN_MAX_NODE_RUNS: int = Field(default=10_000, gt=0)

    # A ceiling on how much workflow node work one organization, and one caller
    # (across every organization they run in), may have queued or running on the
    # shared runner at once. Each start reserves its graph's node count against
    # these, and a start that would push past its ceiling is refused (429) until
    # running work drains. This is what the per-minute run limit cannot do on its
    # own: a limiter that charges one token per start lets an authenticated caller
    # start many wide graphs below the rate limit and grow a persistent backlog on
    # the runner shared with ingestion, triggers, approvals and notifications,
    # starving other tenants (#1907).
    #
    # Left unset, each derives from `WORKFLOW_GRAPH_MAX_NODES` - a multiple of it
    # (see the validator) - so raising the graph cap raises these with it rather
    # than leaving a fixed default below a single largest run and refusing every
    # start. The defaults below are those multiples at the default 500-node cap.
    WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG: int = Field(default=5000, gt=0)
    WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_PRINCIPAL: int = Field(default=2000, gt=0)

    @model_validator(mode="after")
    def validate_workflow_admission_quota(self) -> Settings:
        """Keep each admission ceiling at least one graph's worth of nodes.

        A ceiling below `WORKFLOW_GRAPH_MAX_NODES` turns the quota into a
        workflow-wide outage the moment nothing else is running, since each start
        reserves the whole graph in the worst case. So a ceiling left at its
        default is derived from the graph cap - a multiple of it, reproducing the
        5000/2000 defaults at the default 500-node cap - which keeps a deployment
        that only raised the graph cap starting up instead of failing on a fixed
        default that is now too low. An *explicit* ceiling below the graph cap is
        a real misconfiguration and is refused at startup rather than at the first
        refused run.
        """
        multiples = {
            "WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_ORG": 10,
            "WORKFLOW_MAX_ACTIVE_NODE_RUNS_PER_PRINCIPAL": 4,
        }
        for name, multiple in multiples.items():
            if name in self.model_fields_set:
                if getattr(self, name) < self.WORKFLOW_GRAPH_MAX_NODES:
                    raise ValueError(
                        f"{name} must be at least WORKFLOW_GRAPH_MAX_NODES "
                        f"({self.WORKFLOW_GRAPH_MAX_NODES}), or a single largest-possible run "
                        "could never be admitted"
                    )
            else:
                object.__setattr__(
                    self, name, max(getattr(self, name), multiple * self.WORKFLOW_GRAPH_MAX_NODES)
                )
        return self

    GOOGLE_DRIVE_CREDENTIALS_FILE: str = "credentials/google-drive-sa.json"
    # Where uploaded files live: chat attachments, avatars, branding images and
    # the original of every knowledge-base document. `local` is the default and
    # writes under `MEDIA_DIR`, which is honest for a single host with an
    # encrypted volume and stops being enough at the second API replica or the
    # first client who wants their own KMS key (#1423).
    #
    # This is a deployment-time choice, not a per-organization one, and it does
    # not migrate what the other backend already holds.
    FILE_STORAGE_BACKEND: Literal["local", "s3"] = "local"
    FILE_STORAGE_S3_BUCKET: str = ""
    # Empty for AWS; the address of the service for MinIO or another
    # S3-compatible store.
    FILE_STORAGE_S3_ENDPOINT: str | None = None
    FILE_STORAGE_S3_REGION: str = "us-east-1"
    # Left empty, boto3's own credential chain answers - an instance profile, an
    # IRSA role, `~/.aws/credentials` - which is what a deployment on AWS should
    # be using rather than a key pair in an environment file.
    FILE_STORAGE_S3_ACCESS_KEY: str = ""
    FILE_STORAGE_S3_SECRET_KEY: str = ""
    # MinIO and most compatible stores address a bucket by path rather than by
    # subdomain, and a virtual-host request to one fails DNS rather than S3.
    FILE_STORAGE_S3_PATH_STYLE: bool = False
    # Every key this deployment writes sits under this prefix, so one bucket can
    # hold more than one deployment without their keys meeting.
    FILE_STORAGE_S3_PREFIX: str = ""
    # Server-side encryption asked of the store on every write. `sse-s3` is the
    # bucket's own key, `sse-kms` the key named below - the one a client brings.
    # `none` exists because MinIO refuses SSE-S3 without a KES server behind it,
    # so a compatible store with no KMS has somewhere to be; `doctor` reports it
    # as unconfigured rather than healthy.
    FILE_STORAGE_S3_ENCRYPTION: Literal["sse-s3", "sse-kms", "none"] = "sse-s3"
    # Required when the mode is `sse-kms`, and refused empty there. An unnamed
    # `aws:kms` is not the bucket's default key: S3 reads it as its own
    # AWS-managed `aws/s3`, so a deployment that asked for a client-held key and
    # named none would encrypt under a key nobody chose and be told nothing.
    FILE_STORAGE_S3_KMS_KEY_ID: str | None = None
    # Images, speech and video agents generate (#2310). A generated video can be
    # hundreds of megabytes, so what an organization keeps is bounded twice: by
    # bytes, checked before each paid generation call, and by age, enforced by the
    # daily `sweep-generated-media` job. Deleting a conversation removes what was
    # generated in it either way. 0 turns either bound off.
    GENERATED_MEDIA_QUOTA_MB: int = Field(default=5120, ge=0)
    GENERATED_MEDIA_RETENTION_DAYS: int = Field(default=90, ge=0)
    S3_RAG_ENDPOINT: str | None = None
    S3_RAG_ACCESS_KEY: str = ""
    S3_RAG_SECRET_KEY: str = ""
    S3_RAG_BUCKET: str = "agenticos-rag"
    S3_RAG_REGION: str = "us-east-1"
    # Cosine similarity, so what counts as close depends on the embedding model.
    # Searches keep their similarity, so a change reclassifies the ones already made.
    KNOWLEDGE_GAP_MIN_SIMILARITY: float = Field(default=0.30, ge=0.0, le=1.0)
    # Cosine to a topic's centroid. Questions on one subject score about 0.5-0.7 on
    # OpenAI's text-embedding-3 models, so a bar near 0.8 asks for the same sentence.
    KNOWLEDGE_GAP_TOPIC_SIMILARITY: float = Field(default=0.55, gt=0.0, le=1.0)

    EMAIL_PROVIDER: str = "smtp"
    EMAIL_FROM: str = "noreply@agenticos.com"
    EMAIL_FROM_NAME: str = "agenticos"
    EMAIL_REPLY_TO: str | None = None
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_TLS: bool = True
    # `auto` lets the port choose: 465 opens TLS from the first byte, anything
    # else upgrades with STARTTLS. A server speaking implicit TLS on a port other
    # than 465 (8465, 2465) needs `implicit` spelled out, or the provider offers a
    # plaintext handshake to a TLS socket and every send fails.
    SMTP_TLS_MODE: SmtpTlsMode = "auto"
    LOG_PROVIDER_WRITE_TO_DISK: bool = False

    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:8080",
    ]
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: list[str] = ["*"]
    CORS_ALLOW_HEADERS: list[str] = ["*"]

    # Hosts a browsing agent may drive a Chromium at. `cdp_url` lives in an agent
    # spec, which anyone holding `edit` on that agent writes - so it is
    # tenant-controlled, and an unbounded one is a request this deployment makes
    # to any address the author names. The SSRF guard is the wrong control for it:
    # it admits only *public* addresses, which refuses the isolated browser
    # service on the deployment's own network that `docs/reference/capabilities.md`
    # tells an operator to run, and accepts a CDP debugger exposed to the
    # internet, which is worse. So the operator names the hosts instead, exactly
    # like any spec-supplied address. Empty refuses browser automation outright.
    BROWSER_CDP_ALLOWED_HOSTS: list[str] = []
    BROWSER_SANDBOX_ENABLED: bool = False
    CONVERSATION_ENVIRONMENT_MAX_IDLE_SECONDS: int = Field(default=900, ge=60, le=86400)
    CONVERSATION_ENVIRONMENTS_PER_USER: int = Field(default=4, ge=1, le=100)

    # Hosts a virtual terminal (`mirage`) may mount by an address its author typed:
    # an SSH server, a Postgres or MongoDB DSN, an IMAP server, a self-hosted
    # Nextcloud or Dify. The address is in an agent's spec, which whoever holds
    # `edit` on the agent writes, so for the reason `BROWSER_CDP_ALLOWED_HOSTS` is
    # an allowlist the SSRF guard is the wrong control here: it refuses the
    # company's own database, which is the point of mounting one, and admits any
    # public host, which is the address an author could otherwise exfiltrate a
    # bound secret to. Exact host names. Empty allows no typed address at all;
    # SaaS backends (Drive, GitHub, Notion...) reach their fixed APIs regardless.
    MIRAGE_ALLOWED_HOSTS: list[str] = []

    # Exact Odoo hosts approved by the operator to receive database API keys.
    ODOO_ALLOWED_HOSTS: list[str] = []

    # The browser a person signs in to a site with from Settings (#2129). An
    # agent's browser is named in its spec; signing in from Settings involves no
    # agent, so the deployment names the one it runs - the compose `browser`
    # service, `http://browser:9222`. Its host has to be in
    # `BROWSER_CDP_ALLOWED_HOSTS` like any agent's. Empty hides the option.
    BROWSER_SIGN_IN_CDP_URL: str = ""

    # The browser a visual is drawn to a picture with (#2171), where no frame can
    # run it: a chat app's reply and a dashboard thumbnail of a page. The compose
    # `browser` service, `http://browser:9222`, whose host has to be in
    # `BROWSER_CDP_ALLOWED_HOSTS`. The drawing reaches nothing from there - every
    # request it makes is answered by the deployment or refused. Empty sends a
    # drawing's title instead of its picture.
    VISUAL_RENDER_CDP_URL: str = ""

    # The tile server a drawing's map is drawn on (#2302): a preset -
    # `openstreetmap`, `usgs-topo` - or a https URL template with {z}, {x} and
    # {y}, which then needs VISUAL_MAP_TILES_ATTRIBUTION. Every visual and
    # published page may then load images from that server's tile path, and
    # nothing else remote. Empty draws a map as a plain outline. See
    # `app/core/map_tiles.py`.
    VISUAL_MAP_TILES: str = ""
    VISUAL_MAP_TILES_ATTRIBUTION: str = ""

    def map_tiles(self) -> MapTiles | None:
        """The tile server a drawing's map uses, or `None` when the deployment names none."""
        return resolve_map_tiles(self.VISUAL_MAP_TILES, self.VISUAL_MAP_TILES_ATTRIBUTION)

    @model_validator(mode="after")
    def validate_map_tiles(self) -> Settings:
        """A tile setting that cannot be served is refused at startup, not at the first map."""
        self.map_tiles()
        return self

    @model_validator(mode="after")
    def validate_run_heartbeat(self) -> Settings:
        """A stale-run ceiling a live run's own heartbeat cannot beat is refused at startup.

        A run's first beat lands one interval after it starts, so a ceiling no
        longer than a few intervals ends live runs mid-call - and a routine can
        then start another on top of the one still answering (Codex on #2324).
        Three intervals is the least that survives one missed beat.
        """
        ceiling = self.STALE_RUN_REAPED_AFTER_SECONDS
        if 0 < ceiling < 3 * self.RUN_HEARTBEAT_SECONDS:
            raise ValueError(
                "STALE_RUN_REAPED_AFTER_SECONDS must be at least three "
                "RUN_HEARTBEAT_SECONDS, or zero to switch the sweep off"
            )
        return self

    # The proxy the deployment's own browser reaches every site through - the
    # compose `browser-egress` service, `http://browser-egress:3128`, which refuses
    # anything inside the deployment's network and connects to the address it
    # checked. Used by every browse that has no proxy of the organization's own
    # and is not on a hosted browser; empty sends the browser straight out.
    BROWSER_EGRESS_PROXY: str = ""

    # Hosts a computer-use agent may drive a desktop at - a `computerd` daemon on
    # a Linux container or a Mac. `daemon_url` is in the agent spec, like
    # `cdp_url`, and a run sends the daemon's token to whatever it names, so the
    # operator lists the hosts; checked at publish and when a run opens the
    # daemon. The token is the organization's, in its vault. Empty refuses the
    # daemon backend.
    COMPUTER_DAEMON_ALLOWED_HOSTS: list[str] = []

    # Hosts an MCP connection's own URL may name although they resolve inside the
    # deployment's network, such as a compose service. A listed host may
    # answer a private address in `app.agents.mcp.validate_mcp_url` for a
    # connection's own URL (loopback, link-local and metadata answers stay
    # refused, and a listed name that does not resolve yet can be saved), and the
    # OAuth flow of such a connection may reach the listed hosts
    # (`app.core.sanitize.allowlist_for`). Read by MCP only, with the same forms
    # as `OUTBOUND_PRIVATE_ALLOWLIST`: a host, a `.suffix`, an address or a CIDR
    # range, case-folded. Empty refuses all.
    MCP_ALLOWED_HOSTS: list[str] = []
    MCP_SERVER_POLICY_FILE: str | None = None

    @field_validator("MCP_ALLOWED_HOSTS")
    @classmethod
    def validate_mcp_allowed_hosts(cls, v: list[str]) -> list[str]:
        """Refuse an entry the allowlist parser refuses, naming the setting.

        The same parser as `OUTBOUND_PRIVATE_ALLOWLIST`: a cloud metadata,
        link-local or loopback address is refused however it is spelled, a
        trailing dot is folded and an IPv4 address is read the way the resolver
        reads it, so `2852039166` is `169.254.169.254`.
        """
        try:
            parse_private_allowlist(v)
        except PrivateAllowlistEntryError as exc:
            raise ValueError(f"MCP_ALLOWED_HOSTS lists {exc.entry!r}, {exc.reason}") from exc
        return v

    # Hosts and networks on the deployment's own network that outbound requests
    # may reach although they resolve to private addresses: an exact host
    # (`wiki`), a suffix (`.corp.example`, not the apex), an IP address or a CIDR
    # range (`10.1.2.0/24`). Read by workflow HTTP steps, the git, web, S3 and A2A
    # clients and MCP connections, each only for a request chain that starts at a
    # listed host. Loopback, link-local, multicast and metadata addresses stay
    # refused whatever is listed. Every member of every organization can reach
    # every port on an admitted host, so list only what all of them may reach.
    # Empty refuses all.
    OUTBOUND_PRIVATE_ALLOWLIST: list[str] = []

    @field_validator("OUTBOUND_PRIVATE_ALLOWLIST")
    @classmethod
    def validate_outbound_private_allowlist(cls, v: list[str]) -> list[str]:
        """Refuse an entry that is malformed or reaches loopback, link-local or metadata."""
        try:
            parse_private_allowlist(v)
        except PrivateAllowlistEntryError as exc:
            raise ValueError(
                f"OUTBOUND_PRIVATE_ALLOWLIST lists {exc.entry!r}, {exc.reason}"
            ) from exc
        return v

    @model_validator(mode="after")
    def validate_private_allowlist_spares_the_stores(self) -> Settings:
        """Refuse an entry that reaches the database, Redis or the API itself.

        Names and literals only: a validator does no DNS, so a range covering
        their resolved addresses is `doctor`'s to report. A suffix over the API's
        own name is allowed, since that name normally resolves publicly.
        """
        api_host = urlsplit(self.PUBLIC_BASE_URL).hostname
        stores = (
            (self.POSTGRES_HOST, "database", "POSTGRES_HOST", True),
            (self.REDIS_HOST, "Redis", "REDIS_HOST", True),
            (api_host, "API", "PUBLIC_BASE_URL", False),
        )
        for setting, entries in (
            ("OUTBOUND_PRIVATE_ALLOWLIST", self.OUTBOUND_PRIVATE_ALLOWLIST),
            ("MCP_ALLOWED_HOSTS", self.MCP_ALLOWED_HOSTS),
        ):
            for entry in entries:
                listed = parse_private_allowlist([entry])
                for host, what, name, suffix_reaches in stores:
                    if host and _reaches_host(listed, host, suffix_reaches=suffix_reaches):
                        raise ValueError(
                            f"{setting} lists {entry!r}, which reaches this deployment's "
                            f"{what} ({name}). Remove it."
                        )
        return self

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors_origins(cls, v: list[str], info: ValidationInfo) -> list[str]:
        """Warn if CORS_ORIGINS is too permissive in production."""
        env = info.data.get("ENVIRONMENT", "local") if info.data else "local"
        if "*" in v and env == "production":
            raise ValueError(
                "CORS_ORIGINS cannot contain '*' in production! Specify explicit allowed origins."
            )
        return v

    @computed_field  # type: ignore[prop-decorator]
    @property
    def rag(self) -> RAGSettings:
        """The RAG settings with nothing of the deployment's in them.

        There is no deployment-level half any more: the embedding model, the
        provider and the key are the collection's, and so are the parser and
        the addresses it reaches. Everything about *how a document is read*
        arrives via :func:`app.services.ingestion_config.rag_settings_for`, which
        builds this same object from the collection's stored configuration; this
        one is what a caller with no collection in hand - the warmup, a `rag-*`
        command - gets, and it embeds nothing.
        """
        return RAGSettings()


# Rebuild Settings to resolve RAGSettings forward reference
from app.services.rag.config import RAGSettings

Settings.model_rebuild()


settings = Settings()
