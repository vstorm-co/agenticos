"""Artifacts - pages agents publish, who may open them, and how they are served.

Four callers, four entry points:

- **A run** publishes and reads back through :func:`publish` and
  :func:`read_source`, module-level functions that open their own short-lived
  session, the way the memory store and conversation search are reached: a tool
  must not hold the run's session across a model call.
- **A member** manages and opens artifacts through :class:`ArtifactService`,
  with every per-row decision taken by the authz engine.
- **A browser frame** loads the bytes through :meth:`ArtifactService.content`,
  which authenticates nothing but a signed, short-lived token. The access
  decision was taken when the token was minted - by a grant in
  :meth:`ArtifactService.view`, or by the public link in
  :meth:`ArtifactService.public_view` - so the content route can live on an
  origin no cookie reaches, and every response it gives carries a `sandbox`
  policy that puts the page in an opaque origin of its own.
- **Another site** frames a public page through :meth:`ArtifactService.embed`,
  a small document of this deployment's own that frames the page in turn, and is
  allowed to be framed only by the origins the artifact names.
"""

import asyncio
import hashlib
import json
import logging
import re
import secrets
import unicodedata
import weakref
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from markdown_it import MarkdownIt
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.agents.spec import AgentSpec
from app.core.audit import record_audit
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AccessRequestableError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    DatabaseError,
    NotFoundError,
    RateLimitError,
)
from app.core.field_errors import refused_field
from app.core.permissions import Perm, Scope
from app.core.security import (
    create_artifact_view_token,
    get_password_hash,
    password_digest,
    public_key_digest,
    read_uuid_claim,
    verify_password,
    verify_special_token,
)
from app.db.locks import LOCK_NOT_AVAILABLE, LockScope, hold_subject
from app.db.models.artifact import (
    SERVED_STATES,
    Artifact,
    ArtifactMediaType,
    ArtifactVersion,
    ConsentState,
)
from app.db.models.artifact_share_request import (
    ShareRequestKind,
    ShareRequestStatus,
    VoidReason,
)
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.session import get_db_context
from app.db.updates import writable
from app.repositories import (
    agent_environment_repo,
    agent_repo,
    agent_run_repo,
    artifact_repo,
    artifact_share_request_repo,
    custom_role_repo,
    group_repo,
    member_repo,
    organization_repo,
    resource_grant_repo,
    user_repo,
    virtual_table_repo,
)
from app.repositories import app_task as app_task_repo
from app.schemas.app_task import AppTaskRead, AutomaticAppTaskCreate, ProjectFiling
from app.schemas.artifact import (
    ActionDisclosure,
    ActionRequest,
    AnyBindingData,
    AnyBindingRequest,
    ArtifactAction,
    ArtifactActionRun,
    ArtifactActionRunCreate,
    ArtifactActionRunStarted,
    ArtifactAgent,
    ArtifactAgentList,
    ArtifactAutoConsentUpdate,
    ArtifactBinding,
    ArtifactBindingRead,
    ArtifactConsentCreate,
    ArtifactConsentRead,
    ArtifactData,
    ArtifactDetail,
    ArtifactDisclosure,
    ArtifactForm,
    ArtifactList,
    ArtifactOwnerUpdate,
    ArtifactPublicLinkRead,
    ArtifactPublicLinkUpdate,
    ArtifactRead,
    ArtifactThumbnailRead,
    ArtifactUpdate,
    ArtifactVersionList,
    ArtifactVersionRead,
    ArtifactView,
    BindingDisclosure,
    PublicArtifactRead,
    PublicExecution,
    PublicFormSubmission,
    StoredBinding,
    WorkflowLogBinding,
    WorkflowLogBindingRead,
    WorkflowLogDisclosure,
    WorkflowLogParts,
    stored_binding,
)
from app.schemas.workflow_exposure import WorkflowFormSubmission, WorkflowFormSubmitted
from app.services import app_agent_actions, artifact_actions, artifact_files, public_app, rate_limit
from app.services.access import ARTIFACT
from app.services.app_task import AppTaskService
from app.services.artifact_bindings import (
    KEPT,
    BindingRows,
    Refused,
    Unavailable,
    check_bindings,
    describe,
    disclose,
    fingerprint,
    page_data,
    page_source,
    reresolve,
    shape_for,
    unavailable,
    unavailable_log,
)
from app.services.artifact_consent import (
    AUTO_CONSENT_TEXTS,
    AUTO_CONSENT_WORDING,
    PAGE_ROLES,
    Served,
    VersionConsent,
    as_themselves,
    consent_for,
    consent_holds,
    grown,
    may_confirm,
    may_grant_edit_data,
    owner_membership_id,
    served,
    served_many,
    shown_state,
    visible_versions,
)
from app.services.artifact_documents import DocumentRenderer
from app.services.artifact_log_bindings import (
    Gone,
    LogRead,
    availability,
    disclose_log,
    parts_of,
    public_link_problem,
    read_log,
    workflow_of,
)
from app.services.artifact_ownership import (
    change_owner,
    may_change_owner,
    require_may_change_owner,
)
from app.services.artifact_public_data import (
    ArtifactPublicDataService,
    PublicDataVoid,
    PublicReads,
    public_data_holds,
    public_version,
    void_public_data,
)
from app.services.artifact_requests import (
    file_audience_request,
    name_of,
    on_new_version,
    settle_version_request,
    void_all,
    widens,
)
from app.services.authz import (
    Action,
    ArtifactTarget,
    AuthorizationService,
    Empty,
    Principal,
    PrincipalService,
    SeeAll,
)
from app.services.authz.list_reach import action_for, shareable_list_reach
from app.services.authz.policies import can_create_run_artifact
from app.services.file_storage import delete_files_best_effort, get_file_storage
from app.services.member_directory import visible_member_emails
from app.services.notifications import NotificationService
from app.services.project import ProjectService, project_path
from app.services.resource_usage import groups_sharing, shared_with_group
from app.services.sharing import ShareChange
from app.services.virtual_tables import ReadDeadline, TableSource, VirtualTableService
from app.services.virtual_tables.exceptions import DeadlineReached, InvalidQueryError

logger = logging.getLogger(__name__)


async def _authorized(db: AsyncSession, ctx: Principal, artifact: Artifact, perm: Perm) -> bool:
    """Whether `ctx` may exercise `perm` on `artifact` (engine row check)."""
    action = action_for(ARTIFACT.key, perm)
    if action is None:
        raise ValueError(f"No authz action mapped for artifact {perm}")
    principal = ctx
    decision = await AuthorizationService(db).authorize(
        principal, action, ArtifactTarget(artifact_id=artifact.id, row=artifact)
    )
    return decision.allowed


async def _accessible_ids(
    db: AsyncSession, ctx: Principal, artifacts: Sequence[Artifact], perm: Perm
) -> set[UUID]:
    """Which of `artifacts` `ctx` may exercise `perm` on (engine batch check)."""
    action = action_for(ARTIFACT.key, perm)
    if action is None:
        raise ValueError(f"No authz action mapped for artifact {perm}")
    principal = ctx
    return await AuthorizationService(db).accessible_ids(principal, action, artifacts)


_DELETE_LOCK_SECONDS = 2.0
"""Bound source-lock contention before returning a retryable 409, with no writes."""


NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
"""What a name may be. The same rule as the column's CHECK, stated once for the tool."""

LIVE_PAGE = "This page reads live data; only a run acting for a member can republish it."
"""The one refusal a run with no member behind it gets for changing a bound page.

One text whatever it sent, so such a run cannot tell from the refusal whether a
binding it guessed at resolves to the stored one.
"""

_MARKDOWN_BINDINGS = (
    "Bindings need an HTML page; a Markdown page runs no scripts. A republish keeps the "
    "current version's bindings unless it passes others: pass `bindings: {}` to drop them."
)

_MARKDOWN_ACTIONS = (
    "Actions need an HTML page; a Markdown page runs no scripts. A republish keeps the "
    "current version's actions unless it passes others: pass `actions: []` to drop them."
)

_IN_FLIGHT = "Your previous data load is still running. Try again in a moment."
_OWNER_GONE = "The page's owner is no longer an active member, so its data can't be shared."
_AS_THEMSELVES = "This is not allowed while impersonating another account."
NOT_AVAILABLE_YET = "This page isn't available yet: its owner hasn't confirmed the data it shares."
_BUSY = "Too many pages are loading data right now. Try again in a moment."
_STATEMENT_TIMEOUT = "57014"
"""Postgres's `query_canceled`: a statement stopped by its `statement_timeout`."""

# One gate per event loop on how many page loads this process serves at once, for
# `core/blocking.py`'s reason: an `asyncio.Semaphore` binds to the loop that made
# it, and a finished loop's gate is collected with it. Each load holds a database
# connection for up to the page's deadline, so a load past the gate is refused at
# once rather than queued behind it.
_load_gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _load_gate() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    gate = _load_gates.get(loop)
    if gate is None:
        gate = asyncio.Semaphore(settings.ARTIFACT_DATA_MAX_CONCURRENT_LOADS)
        _load_gates[loop] = gate
    return gate


_PUBLIC_KEY_BYTES = 24
"""192 bits, the hosted page's rule: the key is the whole of what guards the link."""

_EXTENSIONS: dict[ArtifactMediaType, str] = {
    ArtifactMediaType.HTML: "html",
    ArtifactMediaType.MARKDOWN: "md",
}

_MARKDOWN = MarkdownIt(
    "commonmark", {"html": False, "linkify": False}, renderer_cls=DocumentRenderer
).enable("table")
"""Raw HTML in a Markdown artifact is escaped rather than passed through.

The only application-specific fence is a Visual snapshot in its own sandboxed frame.
Its script has no access to the Markdown DOM or to the console.
"""

FOLLOW_UP_MAX_CHARS = 2000
"""The longest follow-up a page may ask to send - a few selected values and a line
about them, not a document. The console holds the same limit."""

_PLATFORM_SCRIPT = """<script data-agenticos="platform">(function () {
  "use strict";
  var MAP = __MAP__;
  var host = { followUp: false };
  function post(message) {
    try { parent.postMessage(message, "*"); }
    catch (error) { /* no parent to ask - the page was opened on its own */ }
  }
  function send(href) { post({ type: "agenticos:open-link", href: String(href) }); }
  function external(raw) {
    try {
      var url = new URL(raw, location.href);
      return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
    } catch (error) { return null; }
  }
  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0) return;
    var link = event.target && event.target.closest ? event.target.closest("a[href]") : null;
    if (!link || (link.getAttribute("href") || "").charAt(0) === "#") return;
    var href = external(link.href);
    if (href === null) return;
    event.preventDefault();
    send(href);
  });
  window.open = function (raw) {
    var href = raw ? external(String(raw)) : null;
    if (href !== null) send(href);
    return null;
  };
  function followUp(text) {
    var message = String(text == null ? "" : text).trim();
    if (!host.followUp || message === "" || message.length > __FOLLOW_UP_MAX__) return false;
    post({ type: "agenticos:follow-up", text: message });
    return true;
  }
  window.agenticos = Object.freeze({
    map: MAP,
    followUp: followUp,
    canFollowUp: function () { return host.followUp; }
  });
  window.addEventListener("message", function (event) {
    var data = event.data;
    if (event.source !== parent || !data || data.type !== "agenticos:host") return;
    host.followUp = data.followUp === true;
    document.documentElement.toggleAttribute("data-agenticos-follow-up", host.followUp);
    window.dispatchEvent(new Event("agenticos:host"));
  });
  post({ type: "agenticos:hello" });
})();</script>"""


def base_platform_script() -> str:
    """What every served page gets before its own markup: links, follow-ups and the map.

    **A link click becomes a request.** The page has no `allow-popups`, so a link
    to another site cannot open, and a navigation inside the frame is refused by
    the console's `frame-src`. This turns the click into a message to the
    frame's parent, which shows the address and opens it only when a person
    agrees (#1969). The page could send the same message itself - its script
    runs - so the message is a request and never a permission: the person
    reading the address is what stands between a prompt-injected page and an
    address that carries what it shows. `*` as the target because an opaque
    origin cannot name its parent's; the message carries nothing but the address.

    **`agenticos.followUp(text)` asks to continue the conversation (#2302)** - a
    "plan this stop" button in a drawing. Only a parent that answered the page's
    `agenticos:hello` with `followUp: true` takes one - the chat; anywhere else
    the call does nothing and returns `false`, so a visual saved as an app keeps
    working. Like a link, it is a request: the console shows the text and sends
    it only when the person clicks Send there, so a page cannot speak for them.

    **`agenticos.map`** is the deployment's map tiles (`VISUAL_MAP_TILES`), served
    through its own tile path, or `null`, so a map knows whether it has a
    background to load.

    Injected when served rather than when stored, so the stored bytes stay what
    the agent wrote - what `read_artifact` returns and what the digest is taken over.
    """
    tiles = settings.map_tiles()
    config = (
        {
            # This deployment's own tile path, never the server's address: that
            # may carry the operator's key, and this script is in a public page.
            "url": f"{tile_source()}{{z}}/{{x}}/{{y}}",
            "attribution": tiles.attribution,
            "attributionUrl": tiles.attribution_url,
            "maxZoom": tiles.max_zoom,
        }
        if tiles is not None
        else None
    )
    return _PLATFORM_SCRIPT.replace("__MAP__", json.dumps(config).replace("</", "<\\/")).replace(
        "__FOLLOW_UP_MAX__", str(FOLLOW_UP_MAX_CHARS)
    )


_FILE_BLOCKS = (
    Path(__file__).resolve().parent.parent / "core" / "catalog" / "artifact_files.js"
).read_text("utf-8")

_DATA_BRIDGE = (
    (Path(__file__).resolve().parent.parent / "core" / "catalog" / "artifact_data_bridge.js")
    .read_text("utf-8")
    .strip()
)
"""The page side of a bound page's data, one function expression, read once at import.

Kept as a file of its own so `frontend/src/lib/artifact-data-bridge.test.ts` can run
it in jsdom; it is not in :data:`ARTIFACT_LIBRARY`, so it is never served by name.
"""

_VISITOR_BRIDGE = (
    Path(__file__).resolve().parent.parent / "core" / "catalog" / "public_app.js"
).read_text("utf-8")

_SCRIPT_ESCAPES = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}
"""What JSON leaves raw that an inline script cannot hold.

`<` and `>` could close the script or open a comment, `&` is escaped with them so
no character reference survives, and the two separators end a line in older
script parsers. Each becomes the JSON escape of itself, so the value reads back
unchanged.
"""


def _script_json(value: object) -> str:
    text = json.dumps(value)
    for raw, escaped in _SCRIPT_ESCAPES.items():
        text = text.replace(raw, escaped)
    return text


_EDITOR_ONLY = {"reason", "changed"}
"""What a binding says to the editor's strip and never to the page, as the console's `forPage` drops it."""


def platform_script(
    *,
    nonce: str | None = None,
    live: bool = False,
    names: Sequence[str] = (),
    initial: Mapping[str, AnyBindingData] | None = None,
    actions: bool = False,
    form: bool = False,
) -> str:
    """What a served page gets before its own markup: the link bridge, then the data bridge.

    Without a `nonce` - a page with no bindings, such as a visual's frame - only
    :func:`base_platform_script`: links, follow-ups and the map.

    The data bridge defines `window.agenticos` (`data`, `onData`) and learns the
    binding names, the nonce and whether to ask for data. Normally the records
    come later, posted by the console that fetched them as the viewer. With
    `initial` - what :meth:`ArtifactService.content` read for a member served the
    page's data - they are written in here as `[name, binding]` pairs (never an
    object, whose `__proto__` key a script literal would take for a prototype), so
    the page has them on load. Nothing else from the database is written in.

    With `actions`, `agenticos.run` asks the console for a member action or the
    trusted public host for one explicitly approved visitor workflow. The server
    rechecks the grant for every run. Viewer-only links never send these requests.

    `form` is true only for a public link's or an embed's address of a version that
    declares a form: then `agenticos.submit` asks the frame's parent - the public page or
    the embed document - to send values to it. Everywhere else it rejects at once.
    """
    if nonce is None:
        return base_platform_script()
    page_config: dict[str, object] = {
        "n": nonce,
        "live": live,
        "names": list(names),
        "actions": actions,
        "form": form,
    }
    if initial is not None:
        page_config["initial"] = [
            [name, binding.model_dump(mode="json", exclude=_EDITOR_ONLY)]
            for name, binding in initial.items()
        ]
    config = _script_json(page_config)
    return (
        f'{base_platform_script()}<script data-agenticos="data">({_DATA_BRIDGE})'
        f"(window, document, {config});</script>"
    )


_MARKDOWN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --paper: #fff; --ink: #242424; --subtle: #626262;
  --rule: #dedede; --wash: #f6f6f6; --link: #195fa9; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --paper: #101010; --ink: #ededed; --subtle: #aaa;
    --rule: #303030; --wash: #1b1b1b; --link: #72b5ff; }}
}}
@media print {{
  :root {{ color-scheme: light; --paper: white; --ink: black; --subtle: #444;
    --rule: #ccc; --wash: #eee; --link: #195fa9; }}
}}
body {{ box-sizing: border-box; max-width: 50rem; margin: 0 auto; padding: clamp(18px, 7vw, 56px);
  font: 16px/1.6 system-ui, sans-serif; color: var(--ink); background: var(--paper);
  overflow-wrap: anywhere; -webkit-font-smoothing: antialiased; }}
h1, h2, h3 {{ font-family: Charter, Georgia, Cambria, serif; font-weight: 500;
  line-height: 1.2; letter-spacing: -.02em; margin: 1.55em 0 .65em; }}
h1 {{ font-size: clamp(1.75rem, 5.5vw, 2.25rem); margin-top: 0; }}
h2 {{ font-size: 1.5rem; }}
h3 {{ font-size: 1.25rem; }}
a {{ color: var(--link); text-underline-offset: .15em; }}
pre, code {{ font-family: ui-monospace, monospace; font-size: 0.9em; }}
pre {{ overflow-x: auto; padding: .75rem; border-radius: 6px; background: var(--wash); }}
table {{ width: 100%; border-collapse: collapse; font-size: .9375rem; }}
th, td {{ border: 1px solid var(--rule); padding: .45rem .65rem; vertical-align: top; }}
th {{ text-align: start; font-weight: 500; color: var(--subtle); background: var(--wash); }}
img {{ max-width: 100%; }}
</style></head><body>
{body}
</body></html>
"""

# What may come before the first real content of a document: a byte-order mark,
# whitespace, comments and the doctype. Always matches, possibly empty, and only
# at the start - so nothing inside a comment, a script or the body can move it.
_DOCUMENT_LEAD = re.compile(
    rb"\A(?:\xef\xbb\xbf)?(?:\s+|<!--.*?-->)*(?:<!doctype\b[^>]*>)?", re.IGNORECASE | re.DOTALL
)

_LIBRARY_ROOT = Path(__file__).resolve().parent.parent / "core" / "catalog" / "artifact_lib"

ARTIFACT_LIBRARY: dict[str, str] = {
    "chart-4.5.1.umd.min.js": "text/javascript; charset=utf-8",
    "d3-7.9.0.min.js": "text/javascript; charset=utf-8",
    "lucide-1.46.0.min.js": "text/javascript; charset=utf-8",
    "agenticos-1.css": "text/css; charset=utf-8",
    "agenticos-2.css": "text/css; charset=utf-8",
    "agenticos-2.js": "text/javascript; charset=utf-8",
    "agenticos-3.css": "text/css; charset=utf-8",
    "agenticos-3.js": "text/javascript; charset=utf-8",
    "mermaid-12.1.0.min.js": "text/javascript; charset=utf-8",
    "idiomorph-0.8.0.min.js": "text/javascript; charset=utf-8",
    # three.js is an ES module that imports its core by a relative path, so the
    # set keeps the package's own layout under a versioned directory, and a page
    # maps `three` to it with an import map.
    "three-0.186.0/three.module.js": "text/javascript; charset=utf-8",
    "three-0.186.0/three.core.js": "text/javascript; charset=utf-8",
    "three-0.186.0/addons/controls/OrbitControls.js": "text/javascript; charset=utf-8",
    # Leaflet and the map kit draw an itinerary on the deployment's tile server
    # (`VISUAL_MAP_TILES`), or as an outline of its stops where there is none.
    "leaflet-1.9.4/leaflet.js": "text/javascript; charset=utf-8",
    "leaflet-1.9.4/leaflet.css": "text/css; charset=utf-8",
    "agenticos-map-1.js": "text/javascript; charset=utf-8",
    "agenticos-map-2.js": "text/javascript; charset=utf-8",
    # A world map from country outlines served here: no tile server, no network.
    "topojson-client-3.1.0.min.js": "text/javascript; charset=utf-8",
    "world-atlas-2.0.2-110m.js": "text/javascript; charset=utf-8",
    "agenticos-worldmap-1.js": "text/javascript; charset=utf-8",
}
"""The files a page may load, by the name it loads them as, and their media type.

Served from `lib/` beside the page's own address, so a page names them relatively
- `<script src="lib/chart-4.5.1.umd.min.js">` - and keeps working if the
deployment moves its content to another origin. Every name carries its version:
a page published against one keeps getting exactly that one. See
`app/core/catalog/artifact_lib/README.md`.
"""

FRAME_ONLY_LIBRARY = frozenset({"idiomorph-0.8.0.min.js"})
"""Files of the set the visual frame loads for itself, not offered to a page.

The frame morphs a drawing's markup in place while it streams; a page has no use
for that, so the tool text does not name it.
"""

_library_bytes: dict[str, bytes] = {}

_EMBED_ORIGIN = re.compile(
    r"^https://(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?$"
)
_LOCAL_EMBED_ORIGIN = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d{1,5})?$")


def _content_origin() -> str:
    return (settings.ARTIFACT_ORIGIN or settings.PUBLIC_BASE_URL).rstrip("/")


def _library_source() -> str:
    """Where the library set is served, as a source expression: a path, not the origin."""
    return content_address("lib/")


def content_address(rest: str) -> str:
    """An address under the content route, on the content origin - where a frame loads from."""
    return f"{_content_origin()}{settings.API_V1_STR}/artifact-content/{rest}"


def tile_source() -> str:
    """Where a page loads map tiles: this deployment's tile path, as a source expression."""
    return f"{_content_origin()}{settings.API_V1_STR}/artifact-content/tiles/"


def content_security_policy(
    *,
    embed_origins: Sequence[str] = (),
    modals: bool = True,
    map_tiles: bool = True,
    file_path: str = "",
) -> str:
    """The policy every content response carries.

    Args:
        embed_origins: The sites allowed to frame this page through its embed, when
            its public link is on. The embed document is on the content origin
            itself, so that origin is allowed with them; with none, only the
            console may frame the page.
        modals: Whether the page may open native dialogs. Off for a third
            party's page: a `prompt()` is labelled with this deployment's content
            origin, so one asking for a password would look like it came from us.
        map_tiles: Whether the deployment's tile proxy may serve images to the page.
    """
    frame_ancestors = [settings.FRONTEND_URL.rstrip("/")]
    if embed_origins:
        frame_ancestors = [*frame_ancestors, _content_origin(), *embed_origins]
    library = _library_source()
    tiles = settings.map_tiles() if map_tiles else None
    return "; ".join(
        [
            # No `allow-same-origin`: the page gets an opaque origin, so it can read
            # no cookie, no storage and no DOM of the console that frames it, and a
            # request it makes carries nothing of whoever is looking at it. No
            # `allow-popups` either: `connect-src` does not govern navigation, so a
            # popup is a channel to an address the page chooses - one click on a
            # prompt-injected report would carry its numbers out in a URL. A link
            # asks its parent instead (`platform_script`), and a person decides.
            "sandbox allow-scripts allow-modals" if modals else "sandbox allow-scripts",
            # Self-contained by construction. `connect-src 'none'` and no remote
            # sources mean a page cannot load code from, or send what it shows to,
            # anywhere - a prompt-injected report cannot beacon the numbers it was
            # built from. The one exception is this deployment's own library set,
            # named by its path so nothing else on the origin is reachable.
            "default-src 'none'",
            f"script-src 'unsafe-inline' 'unsafe-eval' data: blob: {library}",
            f"style-src 'unsafe-inline' data: {library}",
            # A map's tiles, through this deployment's own tile path, which takes
            # three numbers and nothing else - see `app/services/tile_proxy.py`.
            "img-src data: blob:" + (f" {tile_source()}" if tiles is not None else "") + file_path,
            f"font-src data: {library}",
            "media-src data: blob:" + file_path,
            "worker-src blob:",
            "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            "frame-src 'none'",
            f"frame-ancestors {' '.join(frame_ancestors)}",
        ]
    )


def embed_security_policy(
    *, nonce: str, embed_origins: Sequence[str], interactive: bool = False, form: bool = False
) -> str:
    """Allow a same-origin request for a visitor task or a declared public form.

    Only an interactive task needs the console to frame this host directly.
    """
    if interactive:
        embed_origins = [settings.FRONTEND_URL.rstrip("/"), *embed_origins]
    frame_ancestors = " ".join(embed_origins) if embed_origins else "'none'"
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src 'nonce-{nonce}'",
            "style-src 'unsafe-inline'",
            f"frame-src {_content_origin()}",
            "img-src data:",
            "connect-src 'self'" if interactive or form else "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            f"frame-ancestors {frame_ancestors}",
        ]
    )


def normalise_embed_origins(origins: Sequence[str]) -> list[str]:
    """The origins as `frame-ancestors` will name them, or a refusal naming the bad one.

    Scheme and host only - a path in `frame-ancestors` is ignored by some browsers
    and honoured by others - and `https://`, because a page framed over plain HTTP
    can be framed by anybody on the network. `http://localhost` is the one
    exception, for trying an embed on a laptop. One leading `*.` covers a site's
    subdomains; a wildcard anywhere else is refused.

    Raises:
        BadRequestError: An origin that is not one of those shapes.
    """
    kept: list[str] = []
    for raw in origins:
        origin = raw.strip().rstrip("/").lower()
        shaped = _EMBED_ORIGIN.fullmatch(origin) or _LOCAL_EMBED_ORIGIN.fullmatch(origin)
        # The patterns take up to five digits; a port past 65535 is not one a
        # browser will navigate to, so the embed it names could never load.
        port = origin.rsplit(":", 1)[1] if shaped and origin.count(":") == 2 else None
        if not shaped or (port is not None and not 0 < int(port) <= 65535):
            raise refused_field(
                "embed_origins",
                f"{raw!r} is not a site origin. Give the scheme and host only, as "
                "`https://intranet.example.com` or `https://*.example.com`.",
            )
        if origin not in kept:
            kept.append(origin)
    return kept


def apply_replacements(source: str, replacements: Sequence[tuple[str, str]]) -> str:
    """The text with each `(old, new)` replacement applied in order.

    Each `old` must occur exactly once in the text as the replacements before it
    left it: not at all means the edit was made against a memory of the text
    rather than the text, and more than once means it does not say which place
    it means. Shared by an app's edits and a visual's revisions.

    Raises:
        ValueError: The first replacement that does not name exactly one place, in
            words the model can act on.
    """
    text = source
    for number, (old, new) in enumerate(replacements, start=1):
        found = text.count(old)
        if found == 0:
            raise ValueError(
                f"Edit {number}: its `old` text is not in the page. Copy it exactly, "
                "whitespace included."
            )
        if found > 1:
            raise ValueError(
                f"Edit {number}: its `old` text appears {found} times. Include more of the "
                "surrounding text so it names one place."
            )
        text = text.replace(old, new, 1)
    return text


def valid_name(name: str) -> bool:
    """Whether a name is one an app may have - :data:`NAME_PATTERN`."""
    return re.fullmatch(NAME_PATTERN, name) is not None


def name_from_title(title: str) -> str:
    """An app name made from a title: lower case, accents dropped, words joined by hyphens.

    `"Flight lab · How a plane turns"` is `flight-lab-how-a-plane-turns`; a title
    with nothing to keep is `visual`.
    """
    plain = unicodedata.normalize("NFKD", title.replace("ł", "l").replace("Ł", "L"))
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return slug[:64].rstrip("-") or "visual"


async def free_name(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID, run_id: UUID | None, title: str
) -> str:
    """A name for a new app of this agent, made from its title and not one it has yet.

    `-2`, `-3` and on are added until the name is free in the environment the run
    answered from, so saving a second drawing with the same title makes a second
    app rather than a new version of somebody's first. The agent's names stay
    locked until the caller's transaction ends, so two saves running together
    cannot both find the same name free (#3959 review).
    """
    await hold_subject(db, LockScope.ARTIFACT_NAMES_PER_AGENT, agent_id)
    base = name_from_title(title)
    environment_id = await _environment_of_run(
        db, run_id=run_id, organization_id=organization_id, agent_id=agent_id
    )
    number = 1
    while True:
        suffix = "" if number == 1 else f"-{number}"
        name = base[: 64 - len(suffix)].rstrip("-") + suffix
        taken = await artifact_repo.get_by_identity(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            environment_id=environment_id,
            name=name,
        )
        if taken is None:
            return name
        number += 1


def publish_problem(*, name: str, media_type: ArtifactMediaType, data: bytes) -> str | None:
    """Why this publication would be refused, in words the model can act on.

    `None` when it is acceptable. Checked by the tool before anything is written,
    so a mistake costs a retry rather than a half-made artifact.
    """
    if not valid_name(name):
        return (
            f"`name` {name!r} is not a valid app name. Use 1-64 lower-case letters, "
            "digits and hyphens, starting with a letter or digit - for example "
            "`weekly-report`. Reuse the same name to update an app you published before."
        )
    if len(data) > settings.ARTIFACT_MAX_BYTES:
        return (
            f"The page is {len(data):,} bytes, over the {settings.ARTIFACT_MAX_BYTES:,}-byte "
            "limit for one app. Trim it - smaller images, less repeated data, a "
            "library from the served set instead of an inlined copy - rather than "
            "splitting it."
        )
    if not data.strip():
        return "The page is empty. Publish the finished document."
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return f"The {_EXTENSIONS[media_type]} content is not valid UTF-8 text."
    return None


@dataclass(frozen=True)
class PublishedArtifact:
    """What a publication did, for the tool to report."""

    artifact_id: UUID
    organization_id: UUID
    version_id: UUID
    version_number: int
    name: str
    title: str
    created: bool
    """True when this publication made the artifact, not a version of an existing one."""
    unchanged: bool
    """True when the bytes and the bindings matched the current version's, so no version
    was added."""
    visibility: str
    public: bool
    bindings: dict[str, BindingDisclosure | WorkflowLogDisclosure | str] = field(
        default_factory=dict
    )
    """Each binding's page query in words, for one this publication resolved, or
    :data:`~app.services.artifact_bindings.KEPT` for one carried from the previous version."""
    actions: list[ActionDisclosure] | str = field(default_factory=list)
    """The workflows the version declares, in words; :data:`~app.services.artifact_actions.KEPT`
    for ones carried from the previous version."""
    form: str | None = None
    """The name of the workflow the version's public link submits to;
    :data:`~app.services.artifact_actions.KEPT` for one carried from the previous version,
    `None` for none."""
    consent: ConsentState = ConsentState.NOT_NEEDED
    """Where the version's data stands with the page's owner, as a person reads it."""
    audience_version: int | None = None
    """The version everyone else who opens the page is served; `None` when none yet."""
    owner_name: str | None = None
    """Who owns the page's data, for a version that waits for them."""
    notes: list[str] = field(default_factory=list)
    """What the model should know about its bindings that did not refuse them."""


@dataclass(frozen=True)
class ArtifactSource:
    """The current version of an artifact as the agent wrote it, for `read_artifact`."""

    name: str
    title: str
    version_number: int
    media_type: ArtifactMediaType
    text: str


@dataclass(frozen=True)
class ServedArtifact:
    """A rendered version, and who besides the console may frame it."""

    document: bytes
    embed_origins: list[str]
    file_path: str = ""


@dataclass(frozen=True)
class EmbedForm:
    """What the embed document needs to send its page's values to the page's form."""

    page_nonce: str
    """The nonce of the framed page's address, which its `submit` requests carry."""
    version: int
    """The version the frame shows, so the values never reach a newer version's form."""
    url: str
    """The public link's form route, on the embed document's own origin."""


@dataclass(frozen=True)
class EmbedDocument:
    """The embed page for a public link: the document, its policy, and whether it opens."""

    document: bytes
    policy: str
    available: bool


async def _load_version(version: ArtifactVersion, *, missing: str) -> bytes:
    """A version's bytes, or `NotFoundError` when storage no longer has them.

    A row and its bytes can part company - a restored database beside an older
    volume, an object store emptied by hand - and a page whose bytes are gone is a
    page that is not there, not a server error. Logged, because unlike a stale
    link it means storage and the database disagree.

    Raises:
        NotFoundError: With `missing` as its message.
    """
    try:
        return await get_file_storage().load(version.storage_path)
    except FileNotFoundError:
        logger.warning(
            "artifact_bytes_missing",
            extra={"version_id": str(version.id), "storage_path": version.storage_path},
        )
        raise NotFoundError(message=missing, details={"version_id": str(version.id)}) from None


async def version_source_text(version: ArtifactVersion) -> str:
    """Raw UTF-8 source for a version the caller has authorized for export."""
    return (await _load_version(version, missing="This App version is unavailable")).decode("utf-8")


def version_storage_path(artifact: Artifact, sha256: str, media_type: ArtifactMediaType) -> str:
    """Content-addressed under the artifact, so deleting the artifact is one prefix."""
    return f"{_prefix(artifact.organization_id, artifact.id)}{sha256}.{_EXTENSIONS[media_type]}"


def _prefix(organization_id: UUID, artifact_id: UUID) -> str:
    return f"artifacts/{organization_id}/{artifact_id}/"


async def _unlink_best_effort(paths: list[str]) -> None:
    """Remove stored versions after the rows that named them are committed.

    Best effort, logged: the rows are already gone, so a failure leaves bytes
    nothing points at, bounded by the artifact's own prefix.
    """
    storage = get_file_storage()
    for path in paths:
        try:
            await storage.delete(path)
        except Exception:
            logger.exception("Could not remove a pruned artifact version at %s", path)


async def _remove_prefix_best_effort(prefix: str) -> None:
    try:
        await get_file_storage().delete_prefix(prefix)
    except Exception:
        logger.exception("Could not remove a deleted artifact's stored versions under %s", prefix)


async def _environment_of_run(
    db: AsyncSession, *, run_id: UUID | None, organization_id: UUID, agent_id: UUID
) -> UUID | None:
    """The named environment a run answered from, or `None` for the default one.

    Read off the run row the runner stamped, so the model has no say in it and no
    surface has to pass it along. The default environment is `None` whether the run
    named it or not, so it stays one slot per name.
    """
    if run_id is None:
        return None
    run = await agent_run_repo.get_run(db, run_id, organization_id=organization_id)
    if run is None or run.environment_id is None:
        return None
    environment = await agent_environment_repo.get(
        db, run.environment_id, organization_id=organization_id
    )
    if environment is None or environment.is_default or environment.agent_id != agent_id:
        return None
    return environment.id


async def publish(
    *,
    organization_id: UUID,
    agent_id: UUID,
    owner_user_id: UUID | None,
    run_id: UUID | None,
    name: str,
    title: str | None,
    media_type: ArtifactMediaType,
    data: bytes,
    expected_version: int | None = None,
    bindings: Mapping[str, AnyBindingRequest] | None = None,
    run_person: UUID | None = None,
    impersonated: bool = False,
    table_grants: Mapping[UUID, frozenset[str]] | None = None,
    actions: Sequence[ActionRequest] | None = None,
    workflow_ids: Collection[UUID] = (),
    agent_ids: Collection[UUID] = (),
    form: UUID | str | None = None,
) -> PublishedArtifact:
    """Publish from a run, on a short-lived session of its own. See :func:`publish_with`."""
    async with get_db_context() as db:
        return await publish_with(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            owner_user_id=owner_user_id,
            run_id=run_id,
            name=name,
            title=title,
            media_type=media_type,
            data=data,
            expected_version=expected_version,
            bindings=bindings,
            run_person=run_person,
            impersonated=impersonated,
            table_grants=table_grants,
            actions=actions,
            workflow_ids=workflow_ids,
            agent_ids=agent_ids,
            form=form,
        )


async def publish_with(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    owner_user_id: UUID | None,
    run_id: UUID | None,
    name: str,
    title: str | None,
    media_type: ArtifactMediaType,
    data: bytes,
    expected_version: int | None = None,
    bindings: Mapping[str, AnyBindingRequest] | None = None,
    run_person: UUID | None = None,
    impersonated: bool = False,
    table_grants: Mapping[UUID, frozenset[str]] | None = None,
    actions: Sequence[ActionRequest] | None = None,
    workflow_ids: Collection[UUID] = (),
    agent_ids: Collection[UUID] = (),
    publisher: Principal | None = None,
    form: UUID | str | None = None,
) -> PublishedArtifact:
    """Publish a page as a new version of the agent's artifact of this name.

    The name is looked up in the environment the run answered from: a run in a
    named environment publishes a page of its own, and the default environment's
    page of the same name is never touched by it.

    Creates the artifact on the first publication, private to `owner_user_id`,
    titled with its name when no `title` is given; a republish without one keeps
    the title it had. Idempotent on the bytes and the bindings: publishing exactly the
    page and bindings the current version holds adds no version, so a schedule that
    found nothing new leaves the history as it was. A new title is taken either way, and so is the publication time -
    retention measures age from `published_at`, and a page a schedule still
    republishes every day is alive whether or not its numbers moved.

    An existing artifact is republished only for the person who owns it or for
    one holding `artifacts:edit` on it, grants included - the name is shared by
    everyone who runs the agent, and a second member's run must not replace the
    page behind somebody else's link.

    The caller has already checked :func:`publish_problem`; the size is enforced
    again here because this is the function that writes.

    A version stores the page queries it reads live data through, and they are part of
    what "unchanged" compares. They are resolved by
    :func:`~app.services.artifact_bindings.check_bindings` as the member behind the
    run, read again here, who must read every table a query reaches; a query the
    publish changes must also be readable by the page's owner, whose access every
    viewer reads it with. A page whose current version has bindings is changed only
    by a run acting for a member: a run with none behind it - a widget visitor, an
    outsider's webhook - must not swap the code that receives the owner's records, or
    what they are. It may still republish the page unchanged, which takes the new
    title and publication time.

    Args:
        expected_version: The version an edit was made against. When the current
            version is another one by the time the lock is held, nothing is
            written - the edits would silently undo whatever landed in between.
        bindings: The page queries the model asked for, replacing the current ones
            whole; `None` keeps the current version's, `{}` clears them.
        run_person: The member the run acts for (`AgentDeps.run_person`), or `None`.
            One who has since left, or been deactivated, counts as none.
        impersonated: The run started while an administrator impersonated
            `run_person` (`AgentDeps.impersonated`): its version is never consented
            to automatically on the person's behalf.
        table_grants: The agent spec's operations per table id; `None` grants none.
        actions: The workflows the page may start, replacing the current ones whole;
            `None` keeps the current version's, `[]` clears them. Each must be one of
            `workflow_ids` - what the agent's Workflows capability binds - live, by
            hand, and runnable by the run's person (see
            :func:`~app.services.artifact_actions.check_actions`). A page that has
            actions is, like one with bindings, changed only by a run acting for a
            member.
        workflow_ids: The workflows the agent's spec binds.
        agent_ids: The subagents the agent's spec names: the agents an action may run.
        publisher: The request principal saving a chat visual. Apply its credential
            scopes and grants to the actual target, including after an insert race.
        form: The workflow whose Form trigger the page's public link may submit to,
            by id or exact name; `None` keeps the current version's, `""` removes it.
            It must be one of `workflow_ids`, runnable by the run's person, and start
            from one open Form trigger (see
            :func:`~app.services.artifact_actions.check_form`). Like actions, only a
            run acting for a member declares or changes it.

    Raises:
        AuthorizationError: The member cannot create a new page through this run,
            the name belongs to an artifact the member may not edit, the page
            is archived, or the page reads live data or
            starts workflows and no member is behind the run (:data:`LIVE_PAGE`,
            :data:`~app.services.artifact_actions.LIVE_ACTIONS`). The message is
            written for the model.
        BadRequestError: A binding or an action cannot stand, or a Markdown page
            would have either. The message is written for the model.
        ConcurrentChangeError: `expected_version` is no longer the current one.
    """
    if len(data) > settings.ARTIFACT_MAX_BYTES:
        raise ValueError("artifact content over ARTIFACT_MAX_BYTES reached publish_with()")
    sha256 = hashlib.sha256(data).hexdigest()
    environment_id = await _environment_of_run(
        db, run_id=run_id, organization_id=organization_id, agent_id=agent_id
    )
    artifact, created = await _locked_artifact(
        db,
        organization_id=organization_id,
        agent_id=agent_id,
        environment_id=environment_id,
        owner_user_id=owner_user_id,
        run_person=run_person,
        publisher=publisher,
        name=name,
        title=title or name,
    )
    if not created:
        may_edit = (
            await _authorized(db, publisher, artifact, Perm.ARTIFACTS_EDIT)
            if publisher is not None
            else await _may(db, artifact, owner_user_id, Perm.ARTIFACTS_EDIT)
        )
        if not may_edit:
            raise AuthorizationError(
                message=(
                    f"An app named {name!r} already exists for this agent, and it is not "
                    "one this run may change. Publish under a different name."
                ),
                details={"name": name},
            )
    if artifact.archived_at is not None:
        raise AuthorizationError(message=_archived_page(name), details={"name": name})
    latest = await artifact_repo.latest_version(db, artifact.id)
    if expected_version is not None and (latest is None or latest.number != expected_version):
        raise ConcurrentChangeError(
            message=(
                f"The app {name!r} changed after it was read. Read it again with "
                "`read_artifact` and make the edits against what it holds now."
            ),
            details={"name": name, "version": latest.number if latest is not None else None},
        )
    principal = (
        await PrincipalService(db).for_member(organization_id=organization_id, user_id=run_person)
        if run_person is not None
        else None
    )
    person = principal
    previous = _bindings_of(latest)
    same_bytes = latest is not None and latest.sha256 == sha256 and latest.media_type == media_type
    # Before anything is checked: a run with nobody behind it hears this one text for
    # every change to a bound page, never what is wrong with the bindings it sent.
    if person is None and previous and (bindings is not None or not same_bytes):
        raise _live_page(name)
    checked_actions = await _checked_actions(
        db,
        name=name,
        requested=actions,
        latest=latest,
        person=person,
        organization_id=organization_id,
        allowed=workflow_ids,
        allowed_agents=agent_ids,
        same_bytes=same_bytes,
    )
    checked_form = await _checked_form(
        db,
        name=name,
        requested=form,
        person=person,
        has_actions=latest is not None and bool(latest.actions),
        organization_id=organization_id,
        allowed=workflow_ids,
    )
    checks = await check_bindings(
        db,
        requested=bindings,
        previous=previous,
        person=person,
        owner=await _owner(db, artifact, person) if person is not None and bindings else None,
        grants=table_grants or {},
        workflow_ids=workflow_ids,
    )
    problems = list(dict.fromkeys(c.problem for c in checks if c.problem is not None))
    if problems:
        raise BadRequestError(message=" ".join(problems), details={"name": name})
    # Every check without a problem carries its binding.
    effective = [c.binding for c in checks if c.binding is not None]
    logged = [b.name for b in effective if isinstance(b, WorkflowLogBinding)]
    if logged and artifact.public_key is not None:
        raise BadRequestError(message=public_link_problem(logged), details={"name": name})
    kept_actions = latest.actions if latest is not None else []
    kept_form = artifact_actions.form_rows(kept_actions)
    # The form shares the column: each half is kept or replaced on its own.
    canonical_actions = (
        artifact_actions.stored(checked_actions.actions)
        if actions is not None
        else [row for row in kept_actions if row not in kept_form]
    ) + (artifact_actions.stored_form(checked_form.form) if form is not None else kept_form)
    if media_type == ArtifactMediaType.MARKDOWN:
        if effective:
            raise BadRequestError(message=_MARKDOWN_BINDINGS, details={"name": name})
        if canonical_actions:
            raise BadRequestError(message=_MARKDOWN_ACTIONS, details={"name": name})
    canonical = sorted(
        (binding.model_dump(mode="json") for binding in effective), key=lambda b: b["name"]
    )
    unchanged = (
        same_bytes
        and latest is not None
        and latest.bindings == canonical
        and latest.actions == canonical_actions
    )
    echoed_actions: list[ActionDisclosure] | str = (
        checked_actions.disclosures
        if actions is not None
        else (artifact_actions.KEPT if artifact_actions.actions_of(kept_actions) else [])
    )
    echoed_form = (
        checked_form.disclosure
        if form is not None
        else (artifact_actions.KEPT if kept_form else None)
    )
    notes = [c.note for c in checks if c.note is not None]
    echo: dict[str, BindingDisclosure | WorkflowLogDisclosure | str] = {
        c.name: c.disclosure if c.disclosure is not None else KEPT for c in checks
    }

    retitle = {"title": title} if title else {}
    if unchanged and latest is not None:
        artifact = await artifact_repo.update(
            db, artifact=artifact, update_data={**retitle, "published_at": datetime.now(UTC)}
        )
        return await _published(
            db,
            artifact,
            latest,
            created=created,
            unchanged=True,
            bindings=echo,
            actions=echoed_actions,
            form=echoed_form,
            notes=notes,
        )

    path = version_storage_path(artifact, sha256, media_type)
    await get_file_storage().save_at(path, data)
    if retitle:
        artifact = await artifact_repo.update(db, artifact=artifact, update_data=retitle)
    digest = fingerprint(effective)
    version = await _append_version(
        db,
        artifact,
        latest,
        media_type=media_type.value,
        size_bytes=len(data),
        sha256=sha256,
        storage_path=path,
        run_id=run_id,
        bindings=canonical,
        actions=canonical_actions,
        consent=await consent_for(
            db, artifact, fingerprint=digest, person=person, impersonated=impersonated
        ),
        actor_user_id=owner_user_id,
    )
    await record_audit(
        db,
        actor_user_id=owner_user_id,
        organization_id=organization_id,
        action="artifact.published",
        target_type="artifact",
        target_id=str(artifact.id),
        details={
            "name": name,
            "version": version.number,
            "agent_id": str(agent_id),
            "query_fingerprint": digest,
            "actions": [a["workflow_id"] for a in canonical_actions if "workflow_id" in a],
            **_agent_actions_audited(canonical_actions),
            **_form_audited(canonical_actions),
        },
    )
    await _audit_automatic_consent(
        db, artifact, version, actor_user_id=person.user_id if person else None
    )
    return await _published(
        db,
        artifact,
        version,
        created=created,
        unchanged=False,
        bindings=echo,
        actions=echoed_actions,
        form=echoed_form,
        notes=notes,
    )


async def _checked_actions(
    db: AsyncSession,
    *,
    name: str,
    requested: Sequence[ActionRequest] | None,
    latest: ArtifactVersion | None,
    person: Principal | None,
    organization_id: UUID,
    allowed: Collection[UUID],
    allowed_agents: Collection[UUID],
    same_bytes: bool,
) -> artifact_actions.ActionsChecked:
    """The actions a publish declares, checked; the empty outcome when it keeps them.

    A run with no member behind it may neither add nor change actions, and may only
    republish unchanged a page that has some - what a page's script can start is not
    swapped by a run nobody answers for, as for bindings.
    """
    has_actions = latest is not None and bool(latest.actions)
    if person is None:
        if has_actions and (requested is not None or not same_bytes):
            raise AuthorizationError(message=artifact_actions.LIVE_ACTIONS, details={"name": name})
        if requested:
            raise AuthorizationError(message=artifact_actions.NO_PERSON, details={"name": name})
        return artifact_actions.ActionsChecked()
    if requested is None:
        return artifact_actions.ActionsChecked()
    checked = await artifact_actions.check_actions(
        db,
        organization_id=organization_id,
        requested=requested,
        person=person,
        allowed=allowed,
        allowed_agents=allowed_agents,
    )
    if checked.problems:
        raise BadRequestError(message=" ".join(checked.problems), details={"name": name})
    return checked


async def _checked_form(
    db: AsyncSession,
    *,
    name: str,
    requested: UUID | str | None,
    person: Principal | None,
    has_actions: bool,
    organization_id: UUID,
    allowed: Collection[UUID],
) -> artifact_actions.FormChecked:
    """The form a publish declares, checked; the empty outcome when it keeps or removes it.

    Only a run acting for a member declares, changes or removes one, as for actions. A
    run with nobody behind it that changes the bytes of a page with a form is already
    refused by :func:`_checked_actions`, which counts the form among the page's actions.
    """
    if requested is None or (requested == "" and not has_actions):
        return artifact_actions.FormChecked()
    if person is None:
        refusal = artifact_actions.LIVE_ACTIONS if has_actions else artifact_actions.NO_PERSON
        raise AuthorizationError(message=refusal, details={"name": name})
    if requested == "":
        return artifact_actions.FormChecked()
    checked = await artifact_actions.check_form(
        db,
        organization_id=organization_id,
        requested=requested,
        person=person,
        allowed=allowed,
    )
    if checked.problem is not None:
        raise BadRequestError(message=checked.problem, details={"name": name})
    return checked


def _binding_reads(
    version: ArtifactVersion | None,
) -> list[ArtifactBindingRead | WorkflowLogBindingRead]:
    """A version's bindings as a client reads them: field names, never column ids."""
    return [
        (
            WorkflowLogBindingRead(
                name=binding.name,
                workflow_id=binding.workflow_id,
                mode="lines" if binding.lines is not None else "per_day",
            )
            if isinstance(binding, WorkflowLogBinding)
            else ArtifactBindingRead(
                name=binding.name, table_id=binding.table_id, fields=list(binding.fields)
            )
        )
        for binding in _bindings_of(version)
    ]


async def _owner(db: AsyncSession, artifact: Artifact, person: Principal) -> Principal | None:
    """The page's owner as the member they are now: `person` when it is theirs, `None`
    when nobody active owns it."""
    if artifact.owner_user_id == person.user_id:
        return person
    if artifact.owner_user_id is None:
        return None
    return await PrincipalService(db).for_member(
        organization_id=artifact.organization_id, user_id=artifact.owner_user_id
    )


def _live_page(name: str) -> AuthorizationError:
    return AuthorizationError(message=LIVE_PAGE, details={"name": name})


def _archived_page(name: str) -> str:
    """The refusal a run gets for publishing over an archived page, written for the model.

    Said only to a run that may edit the page; any other run hears that the name is
    not its to change, before the archive is looked at.
    """
    return (
        f"The app {name!r} is archived, so it cannot be published again. Tell the "
        "person: someone who may edit it can restore it from its page in the console. "
        "Or publish under a different name."
    )


def _logs(version: ArtifactVersion) -> dict[str, WorkflowLogBinding]:
    return {b.name: b for b in _bindings_of(version) if isinstance(b, WorkflowLogBinding)}


def _nothing(bindings: Sequence[StoredBinding]) -> dict[str, AnyBindingData]:
    """Every binding served nothing and no reason, as a page nobody may read data of gets."""
    return {
        binding.name: (
            unavailable_log(binding, None)
            if isinstance(binding, WorkflowLogBinding)
            else unavailable(None)
        )
        for binding in sorted(bindings, key=lambda item: item.name)
    }


def _source(binding: StoredBinding) -> dict[str, str]:
    """What a binding reads, for a log line: its table's id, or its workflow's."""
    if isinstance(binding, WorkflowLogBinding):
        return {"workflow_id": str(binding.workflow_id)}
    return {"table_id": str(binding.table_id)}


def _bindings_of(version: ArtifactVersion | None) -> list[StoredBinding]:
    return [] if version is None else [stored_binding(b) for b in version.bindings]


async def _append_version(
    db: AsyncSession,
    artifact: Artifact,
    latest: ArtifactVersion | None,
    *,
    media_type: str,
    size_bytes: int,
    sha256: str,
    storage_path: str,
    run_id: UUID | None,
    bindings: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    consent: VersionConsent,
    actor_user_id: UUID | None,
    restored_from: int | None = None,
) -> ArtifactVersion:
    """Add the next version, mark the publication, prune past the kept window, and
    tell the page's followers.

    `consent` is who published it and the consent it starts with
    (:func:`~app.services.artifact_consent.consent_for`). `restored_from` is the
    number of the version a restore copied; a publish leaves it unset.
    """
    version = await artifact_repo.create_version(
        db,
        artifact_id=artifact.id,
        number=(latest.number + 1) if latest is not None else 1,
        media_type=media_type,
        size_bytes=size_bytes,
        sha256=sha256,
        storage_path=storage_path,
        run_id=run_id,
        bindings=bindings,
        actions=actions,
        restored_from=restored_from,
        consent=consent.columns(),
    )
    await artifact_repo.update(
        db, artifact=artifact, update_data={"published_at": datetime.now(UTC)}
    )
    await on_new_version(db, artifact, version)
    await _prune(db, artifact)
    # A version waiting for the owner's consent is not what a follower is served, so
    # they hear of it when the owner consents (`ArtifactService.confirm_data`).
    if version.consent_state in SERVED_STATES:
        await _notify_followers(db, artifact, version, actor_user_id=actor_user_id)
    return version


async def _audit_automatic_consent(
    db: AsyncSession, artifact: Artifact, version: ArtifactVersion, *, actor_user_id: UUID | None
) -> None:
    """Record a version that was consented as it was published, without anyone confirming."""
    if version.consent_state != ConsentState.CONSENTED.value:
        return
    await record_audit(
        db,
        actor_user_id=actor_user_id,
        organization_id=artifact.organization_id,
        action="artifact.data_consented",
        target_type="artifact",
        target_id=str(artifact.id),
        details={
            "version": version.number,
            "fingerprint": version.query_fingerprint,
            "automatic": True,
            "via_grant": str(version.consent_via_grant) if version.consent_via_grant else None,
        },
    )


async def _owner_name(db: AsyncSession, artifact: Artifact) -> str | None:
    """The page owner as people know them: their name, or their address without one."""
    if artifact.owner_user_id is None:
        return None
    user = await user_repo.get_by_id(db, artifact.owner_user_id)
    if user is None:
        return None
    return user.full_name or user.email


def _not_available_yet(artifact: Artifact) -> NotFoundError:
    """What a viewer is told of a page none of whose versions they may be served yet.

    A 404 with a reason of its own rather than a plain one: they may open the page,
    so it is not news to them that it exists, and the console says why it is empty.
    """
    return NotFoundError(
        message=NOT_AVAILABLE_YET,
        details={"artifact_id": artifact.id, "reason": "not_available_yet"},
    )


def room_may_see(artifact: Artifact) -> bool:
    """Whether a page may be opened for a group chat, whoever in it is speaking.

    Only an organization-wide page: everyone in the channel reads the answer, and
    a private or team page - or one shared with the speaker alone - is reachable
    only through the speaker's own role, ownership or grant. The same rule
    `list_for_agent` applies to a room's listing.
    """
    return artifact.visibility == Visibility.ORG.value


async def _open_current(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    reader_user_id: UUID | None,
    run_id: UUID | None,
    name: str,
    room: bool = False,
) -> tuple[Artifact, ArtifactVersion, bytes]:
    """This agent's artifact of this name, the version its reader is served and its bytes.

    Found by the same identity a publish uses - the agent, the run's environment,
    the name - and opened only when the run's person may open it in the console,
    and, for a `room`, only when :func:`room_may_see` it as well. An archived page
    is not opened at all. The version is the one the console would serve the
    run's person (:func:`_served_to`): the latest for its owner, its editors and
    the roles that read every table, the newest consented one for anyone else and
    for a room.

    Raises:
        NotFoundError: No such artifact, an archived one, or one this person (or
            this room) may not open - one answer for all three, as everywhere
            else an artifact is refused - no version available to them yet, or
            its bytes are gone from storage.
    """
    environment_id = await _environment_of_run(
        db, run_id=run_id, organization_id=organization_id, agent_id=agent_id
    )
    artifact = await artifact_repo.get_by_identity(
        db,
        organization_id=organization_id,
        agent_id=agent_id,
        environment_id=environment_id,
        name=name,
    )
    if (
        artifact is None
        or artifact.archived_at is not None
        or (room and not room_may_see(artifact))
        or not await _may(db, artifact, reader_user_id, Perm.ARTIFACTS_VIEW)
    ):
        raise NotFoundError(
            message=f"There is no app named {name!r} that this run may open.",
            details={"name": name},
        )
    version = (await _served_to(db, artifact, reader_user_id, room=room)).version
    if version is None:
        raise NotFoundError(
            message=(
                f"The app {name!r} isn't available to the person this run is for yet: "
                "its owner hasn't confirmed the data it shares."
            ),
            details={"name": name},
        )
    data = await _load_version(
        version, missing=f"The app {name!r} has lost its content; publish it again."
    )
    return artifact, version, data


async def _served_to(
    db: AsyncSession, artifact: Artifact, user_id: UUID | None, *, room: bool
) -> Served:
    """The version a run's reader is served, as the console would serve them.

    Read from an active membership first, as :func:`_may` is: then the owner is
    served the latest version, anyone else what the role they hold now allows. A
    reader who is no longer an active member, owner or not, and a `room` - a group
    chat everyone in it reads - are served what the page's audience is.
    """
    if room or user_id is None:
        return await served(db, None, artifact, can_edit=False)
    principal = await PrincipalService(db).for_member(
        organization_id=artifact.organization_id, user_id=user_id
    )
    reader = principal
    if reader is None:
        return await served(db, None, artifact, can_edit=False)
    if user_id == artifact.owner_user_id:
        latest = await artifact_repo.latest_version(db, artifact.id)
        return Served(version=latest, data=latest is not None, latest=True)
    can_edit = await _authorized(db, reader, artifact, Perm.ARTIFACTS_EDIT)
    return await served(db, reader, artifact, can_edit=can_edit)


async def _notify_followers(
    db: AsyncSession, artifact: Artifact, version: ArtifactVersion, *, actor_user_id: UUID | None
) -> None:
    """Tell everybody following the page that it has a new version (#1977).

    Not the person whose run or restore made it - they know. And only followers
    who can still open the page: following grants nothing, so one who lost
    access is skipped here and again when the inbox is read. An `unchanged`
    republish never reaches this, so a schedule that found nothing new is quiet.
    """
    followers = [
        user_id
        for user_id in await artifact_repo.follower_ids(db, artifact.id)
        if user_id != actor_user_id
    ]
    readers = [
        user_id for user_id in followers if await _may(db, artifact, user_id, Perm.ARTIFACTS_VIEW)
    ]
    await NotificationService(db).artifact_version_published(
        recipients=readers,
        organization_id=artifact.organization_id,
        artifact_id=artifact.id,
        title=artifact.title,
        version_number=version.number,
        actor_user_id=actor_user_id,
    )


async def read_source(
    *,
    organization_id: UUID,
    agent_id: UUID,
    reader_user_id: UUID | None,
    run_id: UUID | None,
    name: str,
    room: bool = False,
) -> ArtifactSource:
    """The current version of this agent's artifact of this name, as it was written.

    In a `room` only a page :func:`room_may_see` opens: its source - a static page's
    records among it - would otherwise be read out to everyone in the chat.

    Raises:
        NotFoundError: See :func:`_open_current`.
    """
    async with get_db_context() as db:
        artifact, version, data = await _open_current(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            reader_user_id=reader_user_id,
            run_id=run_id,
            name=name,
            room=room,
        )
    return ArtifactSource(
        name=artifact.name,
        title=artifact.title,
        version_number=version.number,
        media_type=ArtifactMediaType(version.media_type),
        text=data.decode("utf-8"),
    )


@dataclass(frozen=True)
class ArtifactPreview:
    """A page's current version as a frame is served it, and the data it would be posted."""

    name: str
    title: str
    version_number: int
    media_type: ArtifactMediaType
    source: bytes
    """The page as the agent wrote it - what the lint reads."""
    document: bytes
    """The page as served: rendered, behind the platform script for `nonce`."""
    nonce: str
    injected_lines: int
    """How many lines the platform script adds before the page's own: a line number
    the browser reports in the page is this many past the line the agent wrote."""
    binding_names: list[str]
    bindings: dict[str, AnyBindingData] | None
    """Each binding as the run's person would be served it, `{}` when no data could be
    read for them, `None` for a page with no bindings - one that never asks."""
    data_note: str | None
    """Why the bindings are `{}`, in a sentence for the model."""


_PREVIEW_IN_A_ROOM = (
    "This conversation is a group chat, so the page was drawn without its data: every "
    "binding shows as unavailable."
)
_PREVIEW_NOBODY = (
    "Nobody this run is for may read the page's data, so every binding shows as unavailable."
)
_PREVIEW_TOO_MANY = "too many data loads in the last minute"


def _unread(why: str) -> str:
    return f"The page's data was not read ({why}), so every binding shows as unavailable."


async def preview_source(
    *,
    organization_id: UUID,
    agent_id: UUID,
    reader_user_id: UUID,
    run_id: UUID | None,
    name: str,
    room: bool,
    has_person: bool,
) -> ArtifactPreview:
    """The current version of this agent's page as a viewer's frame would be served it.

    Opened as :func:`read_source` opens it. The data is what the console would
    post a viewer who is the run's person: :meth:`ArtifactService.data` asked as
    `reader_user_id`'s membership now, which reads each binding's page query as the
    page's owner, for a viewer it serves data at all, and counted against that
    member's data allowance. A run with nobody behind it (`has_person` false: an
    outsider supplied its input, so it executes as a principal nobody answers for)
    is drawn without data, as a room is. In a room only a page
    :func:`room_may_see` opens at all, and it gets no data, since a picture of the
    page's records would be read by the whole channel; nor does a reader who is no
    longer an active member, or one whose data load is refused for being busy.

    Raises:
        NotFoundError: See :func:`_open_current`.
    """
    async with get_db_context() as db:
        artifact, version, data = await _open_current(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            reader_user_id=reader_user_id,
            run_id=run_id,
            name=name,
            room=room,
        )
        bindings, note = await _preview_data(
            db, artifact, version, reader_user_id=reader_user_id, room=room, has_person=has_person
        )
    nonce = secrets.token_urlsafe(16)
    live = bool(version.bindings)
    names = [binding["name"] for binding in version.bindings]
    return ArtifactPreview(
        name=artifact.name,
        title=artifact.title,
        version_number=version.number,
        media_type=ArtifactMediaType(version.media_type),
        source=data,
        document=render(version, data, title=artifact.title, nonce=nonce, live=live),
        nonce=nonce,
        injected_lines=platform_script(nonce=nonce, live=live, names=names).count("\n"),
        binding_names=names,
        bindings=bindings,
        data_note=note,
    )


async def _preview_data(
    db: AsyncSession,
    artifact: Artifact,
    version: ArtifactVersion,
    *,
    reader_user_id: UUID,
    room: bool,
    has_person: bool,
) -> tuple[dict[str, AnyBindingData] | None, str | None]:
    """The bindings a preview posts the page, and why they are empty when they are.

    Read only for a run with a person behind it (`has_person`): the reader of a run
    an outsider supplied the input of is the principal it executes as, and the
    page's data is read as its owner, whatever that principal may open itself.
    A read counts against the member's data allowance, as a page load does.
    """
    if not version.bindings:
        return None, None
    if room:
        return {}, _PREVIEW_IN_A_ROOM
    if not has_person:
        return {}, _PREVIEW_NOBODY
    principal = await PrincipalService(db).for_member(
        organization_id=artifact.organization_id, user_id=reader_user_id
    )
    person = principal
    if person is None:
        return {}, _PREVIEW_NOBODY
    decision = await rate_limit.consume_with_local_floor(
        surface="artifact_data",
        caller=f"org:{person.organization_id}:user:{person.subject_id}",
        limit=rate_limit.artifact_data_limit(),
    )
    if not decision.allowed:
        return {}, _unread(_PREVIEW_TOO_MANY)
    try:
        read = await ArtifactService(db).data(person, artifact.id, version.id)
    except (RateLimitError, NotFoundError, DatabaseError) as refused:
        # Busy - the person's own console may be loading this page right now - or
        # pruned between opening it and reading it, or the database failed on a
        # binding. The picture is still worth drawing; it says the data was not
        # there and why.
        return {}, _unread(refused.message)
    return read.bindings, None


LIST_LIMIT = 50
"""How many pages `list_artifacts` shows, newest publication first."""


@dataclass(frozen=True)
class ListedArtifact:
    """One page in a run's listing of its agent's pages."""

    name: str
    title: str
    version_number: int
    media_type: ArtifactMediaType
    bindings: list[str]
    """The names of the current version's bindings; empty for a page with no live data."""
    visibility: str
    public: bool
    published_at: datetime
    console_path: str
    may_edit: bool
    """Whether a publish from this run may write a new version of it."""


@dataclass(frozen=True)
class ArtifactListing:
    items: list[ListedArtifact]
    total: int


async def list_for_run(
    *,
    organization_id: UUID,
    agent_id: UUID,
    reader_user_id: UUID,
    editor_user_id: UUID | None,
    run_id: UUID | None,
    room: bool,
    limit: int = LIST_LIMIT,
) -> ArtifactListing:
    """List from a run, on a short-lived session of its own. See :func:`list_for_run_with`."""
    async with get_db_context() as db:
        return await list_for_run_with(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            reader_user_id=reader_user_id,
            editor_user_id=editor_user_id,
            run_id=run_id,
            room=room,
            limit=limit,
        )


async def list_for_run_with(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    reader_user_id: UUID,
    editor_user_id: UUID | None,
    run_id: UUID | None,
    room: bool,
    limit: int = LIST_LIMIT,
) -> ArtifactListing:
    """This agent's pages in the run's environment that `reader_user_id` may open.

    The console's listing rule, read with the reader's membership now: their own
    pages, organization-wide ones and those shared with them, or all of them for a
    role that reaches every page. A reader who is no longer an active member is
    listed nothing, their own pages included, as :func:`_may` opens them none. In a `room` only
    organization-wide pages are listed - a list read into a group chat never
    holds a page the reader reaches through their role, their ownership or a
    grant made to them alone; see :func:`room_may_see`.

    `may_edit` is answered for `editor_user_id`, the identity a publish is checked
    as, which on a public surface is the publisher rather than the reader. Each page
    is listed at the version the reader is served, as :func:`_open_current` opens it;
    one with none available to them yet is left out.
    """
    environment_id = await _environment_of_run(
        db, run_id=run_id, organization_id=organization_id, agent_id=agent_id
    )
    principal = await PrincipalService(db).for_member(
        organization_id=organization_id, user_id=reader_user_id
    )
    reader = principal
    if reader is None:
        return ArtifactListing(items=[], total=0)
    q = artifact_repo.for_agent_select(
        organization_id=organization_id,
        agent_id=agent_id,
        environment_id=environment_id,
        room=room,
    )
    # Room: org-wide product filter only — skip filter_query so role/ownership/
    # personal grants never widen a group-chat listing (see room_may_see).
    if not room:
        principal = reader
        q = await AuthorizationService(db).filter_query(principal, Action.ARTIFACTS_VIEW, q)
    items, total = await artifact_repo.list_for_agent(db, q, limit=limit)
    # A room is read by everyone in it, so it is served what the audience is.
    current = await served_many(db, None if room else reader, items)
    editor_principal = (
        await PrincipalService(db).for_member(
            organization_id=organization_id, user_id=editor_user_id
        )
        if editor_user_id is not None
        else None
    )
    editor = editor_principal
    editable = (
        await _accessible_ids(db, editor, items, Perm.ARTIFACTS_EDIT)
        if editor is not None
        else set()
    )
    listed = [
        ListedArtifact(
            name=item.name,
            title=item.title,
            version_number=version.number,
            media_type=ArtifactMediaType(version.media_type),
            bindings=[binding["name"] for binding in version.bindings],
            visibility=item.visibility,
            public=item.public_key is not None,
            published_at=item.published_at,
            console_path=console_url_for(item.id, item.organization_id),
            # As `_may` decides: an active member owning the page, a run for
            # nobody over a page nobody owns, or a role or grant.
            may_edit=(
                item.owner_user_id == editor_user_id
                and (editor_user_id is None or editor is not None)
            )
            or item.id in editable,
        )
        for item in items
        if (version := current.get(item.id)) is not None
    ]
    return ArtifactListing(items=listed, total=total)


async def _locked_artifact(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    environment_id: UUID | None,
    owner_user_id: UUID | None,
    run_person: UUID | None,
    name: str,
    title: str,
    publisher: Principal | None = None,
) -> tuple[Artifact, bool]:
    """The artifact to write to, locked, and whether this call created it.

    Two first publications of one name can race; the loser's insert fails on the
    unique index inside a savepoint and it takes the winner's row instead.
    """
    existing = await artifact_repo.get_for_update(
        db,
        organization_id=organization_id,
        agent_id=agent_id,
        environment_id=environment_id,
        name=name,
    )
    if existing is not None:
        return existing, False
    if publisher is not None and not PrincipalService.holds(publisher, Perm.ARTIFACTS_CREATE):
        raise AuthorizationError(
            message="Saving a new app requires artifacts:create.",
            details={"permission": Perm.ARTIFACTS_CREATE.value},
        )
    if run_person is not None:
        member = await PrincipalService(db).for_member(
            organization_id=organization_id, user_id=run_person
        )
        if not can_create_run_artifact(member):
            raise AuthorizationError(
                message="Creating an app through this run requires artifacts:create.",
                details={"permission": Perm.ARTIFACTS_CREATE.value},
            )
    try:
        async with db.begin_nested():
            created = await artifact_repo.create(
                db,
                organization_id=organization_id,
                owner_user_id=owner_user_id,
                agent_id=agent_id,
                environment_id=environment_id,
                name=name,
                title=title,
            )
    except IntegrityError:
        winner = await artifact_repo.get_for_update(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            environment_id=environment_id,
            name=name,
        )
        if winner is None:
            raise
        return winner, False
    return created, True


@dataclass(frozen=True)
class RunShare:
    """What a run's `share_artifact` did, for the tool to report."""

    name: str
    asked: list[str]
    """What the request now asks for, in words: `org`, a person's name, a group's name."""
    already: list[str]
    """Of what was named, what the page was shared with at least that widely already."""
    unknown: list[str]
    """Names that match no member and no group of the organization."""
    ambiguous: list[str]
    """Names that match more than one member or group."""
    waiting_for: str | None
    """Who decides the request, by name; `None` with no request filed, or nobody left to."""
    filed: bool


async def request_share(
    *,
    organization_id: UUID,
    agent_id: UUID,
    run_person: UUID,
    run_id: UUID | None,
    name: str,
    visibility: Visibility | None,
    people: Sequence[str],
    room: bool = False,
) -> RunShare:
    """Ask for a page to be shared, from a run, on a short-lived session of its own. See
    :func:`request_share_with`."""
    async with get_db_context() as db:
        return await request_share_with(
            db,
            organization_id=organization_id,
            agent_id=agent_id,
            run_person=run_person,
            run_id=run_id,
            name=name,
            visibility=visibility,
            people=people,
            room=room,
        )


async def request_share_with(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    run_person: UUID,
    run_id: UUID | None,
    name: str,
    visibility: Visibility | None,
    people: Sequence[str],
    room: bool = False,
) -> RunShare:
    """File an `audience` request to share this agent's page of this name, as the run's person.

    A run never widens a page itself, not even for its owner: the request waits in the
    page's Share dialog for whoever decides it (the owner, or an Owner or Admin for a page
    without one), signed in as themselves - one mechanism for every caller. `people` are
    members' names or addresses and groups' names, each shared view-only; a name that
    matches nobody, or several, is reported and left out. What the page is shared with
    already is left out too, and with nothing left no request is filed. The public link is
    never touched.

    Raises:
        NotFoundError: No such live page that the run's person may open, or - in a `room` -
            that is not organization-wide, as everywhere a run opens a page.
        AuthorizationError: The person may open the page but not change who it is shared with.
        ConflictError: The page is archived (see :func:`file_audience_request`).
        RateLimitError: The person filed too many requests in the last hour.
    """
    environment_id = await _environment_of_run(
        db, run_id=run_id, organization_id=organization_id, agent_id=agent_id
    )
    artifact = await artifact_repo.get_by_identity(
        db,
        organization_id=organization_id,
        agent_id=agent_id,
        environment_id=environment_id,
        name=name,
    )
    principal = await PrincipalService(db).for_member(
        organization_id=organization_id, user_id=run_person
    )
    ctx = principal
    if (
        artifact is None
        or ctx is None
        or artifact.archived_at is not None
        or (room and not room_may_see(artifact))
        or not await _may(db, artifact, run_person, Perm.ARTIFACTS_VIEW)
    ):
        raise NotFoundError(
            message=f"There is no app named {name!r} that this run may open.",
            details={"name": name},
        )
    if not await _may(db, artifact, run_person, Perm.ARTIFACTS_EDIT):
        raise AuthorizationError(
            message=f"This run's person may open {name!r} but not change who it is shared with.",
            details={"name": name},
        )
    changes: list[ShareChange] = []
    labels: list[str] = []
    unknown: list[str] = []
    ambiguous: list[str] = []
    if visibility is not None:
        changes.append(ShareChange(visibility=visibility))
        labels.append(visibility.value)
    for term in dict.fromkeys(text.strip() for text in people if text.strip()):
        found = [
            (change, label)
            for change, label in await _subjects_named(db, organization_id, term)
            if change.subject_user_id not in (artifact.owner_user_id, run_person)
        ]
        if not found:
            unknown.append(term)
        elif len(found) > 1:
            ambiguous.append(term)
        else:
            change, label = found[0]
            changes.append(change)
            labels.append(label)
    widening = [
        (change, label)
        for change, label in zip(changes, labels, strict=True)
        if await widens(db, artifact, change)
    ]
    already = [
        label
        for change, label in zip(changes, labels, strict=True)
        if (change, label) not in widening
    ]
    if not widening:
        return RunShare(
            name=artifact.name,
            asked=[],
            already=already,
            unknown=unknown,
            ambiguous=ambiguous,
            waiting_for=None,
            filed=False,
        )
    await file_audience_request(
        db,
        ctx,
        artifact,
        [change for change, _ in widening],
        via_run={"run_id": str(run_id) if run_id is not None else None, "agent_id": str(agent_id)},
    )
    return RunShare(
        name=artifact.name,
        asked=[label for _, label in widening],
        already=already,
        unknown=unknown,
        ambiguous=ambiguous,
        waiting_for=(
            await name_of(db, artifact.owner_user_id)
            if await owner_membership_id(db, artifact) is not None
            and artifact.owner_user_id is not None
            else None
        ),
        filed=True,
    )


async def _subjects_named(
    db: AsyncSession, organization_id: UUID, term: str
) -> list[tuple[ShareChange, str]]:
    """The members and groups of the organization a name or address stands for, as view-only
    shares with the label to report each by. Compared case-insensitively and whole: the
    sharing dialogs pick from a list, and a run has only the words it was given."""
    wanted = term.lower()  # as Postgres `lower()` folds it, as in `find_active`
    found: list[tuple[ShareChange, str]] = [
        (ShareChange(subject_user_id=user_id, level=GrantLevel.READ), full_name or email)
        for user_id, email, full_name in await member_repo.find_active(
            db, organization_id=organization_id, term=term
        )
    ]
    found += [
        (ShareChange(subject_group_id=group.id, level=GrantLevel.READ), group.name)
        for group, _ in await group_repo.list_for_org(db, organization_id)
        if group.name.lower() == wanted
    ]
    return found


async def _may(db: AsyncSession, artifact: Artifact, user_id: UUID | None, perm: Perm) -> bool:
    """Whether a run acting for `user_id` may do `perm` to `artifact`.

    Its owner may, and so may anybody the authz engine gives `perm` - the rule a
    person managing it in the console is held to. Both are read from an active
    membership first, so a departed or deactivated member's run keeps no reach,
    their own pages included. A run with nobody behind it reaches only an
    artifact that has nobody behind it either.
    """
    if user_id is None:
        return artifact.owner_user_id is None
    principal = await PrincipalService(db).for_member(
        organization_id=artifact.organization_id, user_id=user_id
    )
    ctx = principal
    if ctx is None:
        return False
    if artifact.owner_user_id == user_id:
        return True
    return await _authorized(db, ctx, artifact, perm)


def archived_hidden(artifact: Artifact, *, can_edit: bool) -> bool:
    """Whether an archived page is a missing one to this caller: only its editors see it.

    The one rule behind reading, listing and sharing an archived page. A live page
    is never hidden by it.
    """
    return artifact.archived_at is not None and not can_edit


async def _prune(db: AsyncSession, artifact: Artifact) -> None:
    """Drop the versions past `ARTIFACT_MAX_VERSIONS`, their bytes after the commit.

    The version a public link is pinned to is kept however old it is: the link
    would otherwise open nothing the moment a schedule published past it. So is
    the version the page's audience is served, while newer ones wait for consent -
    and the newest one the owner consented to, which a republish of the same queries
    is compared against: an unbound version published after it must not cost it.

    A pruned version's bytes stay when a kept version has the same content: the
    path is the digest, so a page that went back to an earlier state shares it.
    """
    audience = await artifact_repo.latest_served(db, artifact.id)
    membership = await owner_membership_id(db, artifact)
    consented = (
        await artifact_repo.latest_consent(
            db, artifact.id, membership_id=membership, after=artifact.consent_withdrawn_at
        )
        if membership is not None
        else None
    )
    beyond = await artifact_repo.versions_beyond(
        db,
        artifact.id,
        keep=settings.ARTIFACT_MAX_VERSIONS,
        kept=[
            number
            for number in (
                artifact.public_version_number,
                audience.number if audience is not None else None,
                consented.number if consented is not None else None,
            )
            if number is not None
        ],
    )
    if not beyond:
        return
    await artifact_repo.delete_versions(db, [version.id for version in beyond])
    kept = set(await artifact_repo.storage_paths(db, artifact.id))
    orphaned = sorted({version.storage_path for version in beyond} - kept)
    if orphaned:
        spawn_after_commit(db, _unlink_best_effort(orphaned), name="artifact-prune")


async def _published(
    db: AsyncSession,
    artifact: Artifact,
    version: ArtifactVersion,
    *,
    created: bool,
    unchanged: bool,
    bindings: dict[str, BindingDisclosure | WorkflowLogDisclosure | str],
    actions: list[ActionDisclosure] | str,
    notes: list[str],
    form: str | None = None,
) -> PublishedArtifact:
    consent = ConsentState.NOT_NEEDED
    audience: ArtifactVersion | None = version
    owner: str | None = None
    if version.bindings:
        consent = shown_state(version, artifact, await owner_membership_id(db, artifact))
        if consent != ConsentState.CONSENTED:
            audience = await artifact_repo.latest_served(db, artifact.id)
            owner = await _owner_name(db, artifact)
    return PublishedArtifact(
        artifact_id=artifact.id,
        organization_id=artifact.organization_id,
        version_id=version.id,
        version_number=version.number,
        name=artifact.name,
        title=artifact.title,
        created=created,
        unchanged=unchanged,
        visibility=artifact.visibility,
        public=artifact.public_key is not None,
        bindings=bindings,
        actions=actions,
        form=form,
        consent=consent,
        audience_version=audience.number if audience is not None else None,
        owner_name=owner,
        notes=notes,
    )


def public_url_for(artifact: Artifact) -> str | None:
    """The link a stranger opens, on the frontend's own origin, or `None` when off."""
    if artifact.public_key is None:
        return None
    return f"{settings.FRONTEND_URL.rstrip('/')}/a/{artifact.public_key}"


def embed_url_for(artifact: Artifact) -> str | None:
    """The address another site frames, on the content origin, or `None` when the link is off."""
    if artifact.public_key is None:
        return None
    return f"{_content_origin()}{settings.API_V1_STR}/artifact-embed/{artifact.public_key}"


def console_url_for(artifact_id: UUID, organization_id: UUID) -> str:
    """Where a member opens it in the console, naming the organization it is in.

    The console scopes every request to the reader's last-used organization, so
    somebody in two of them following a link into the other would be told the
    page is not available. `?org=` is the parameter the console adopts for that,
    the same one alert links carry.
    """
    return f"/apps/{artifact_id}?org={organization_id}"


def _view(
    version: ArtifactVersion,
    *,
    live: bool,
    viewer: Principal | None = None,
    inject: bool = False,
    actions: bool = False,
    public_key: str | None = None,
    password_hash: str | None = None,
    awaiting_consent: bool = False,
    form: bool = False,
) -> ArtifactView:
    """A signed address for one version's bytes, valid for `ARTIFACT_VIEW_TTL_SECONDS`.

    A fresh nonce for every address, so each load of a frame has its own. With a
    `viewer` the address is a member's: it names them, and with `inject` the page
    is served with its data written in (:meth:`ArtifactService.content` decides that
    afresh on each load). Without one it is a public link's - minted for `public_key`, and
    with `inject` for a page whose public data gate held now, which the content route checks
    again on each load; `password_hash` is the link's password hash at the mint, if any.
    """
    lifetime = timedelta(seconds=settings.ARTIFACT_VIEW_TTL_SECONDS)
    nonce = secrets.token_urlsafe(16)
    token = create_artifact_view_token(
        version.id,
        expires_in=lifetime,
        nonce=nonce,
        live=live,
        audience="public" if viewer is None else "member",
        user_id=None if viewer is None else viewer.user_id,
        organization_id=None if viewer is None else viewer.organization_id,
        inject=inject,
        actions=actions,
        public_key=public_key,
        password_hash=password_hash,
    )
    return ArtifactView(
        url=f"{_content_origin()}{settings.API_V1_STR}/artifact-content/{token}",
        expires_at=datetime.now(UTC) + lifetime,
        version=ArtifactVersionRead.model_validate(version),
        nonce=nonce,
        live=live,
        injected=inject,
        awaiting_consent=awaiting_consent,
        bindings=len(version.bindings),
        actions_enabled=actions,
        form_enabled=form,
    )


def with_platform_script(document: bytes, script: str) -> bytes:
    """The document with the platform `script` first in it, after the doctype.

    First, because the script only listens on `document`, and a `<script>`
    before `<html>` is placed by the parser into the head it opens implicitly -
    the page's own `<html lang>` attributes still land on that element. After
    the doctype, because one that is not first is ignored and the page renders
    in quirks mode. It used to look for `<head>`, then `<html>`, by pattern, and
    a `<!-- <head> -->` comment or the text of a script put it where it never ran.
    """
    lead = next(_DOCUMENT_LEAD.finditer(document)).end()
    return document[:lead] + script.encode("utf-8") + document[lead:]


_SELECTION_SCRIPT = (
    Path(__file__).resolve().parent.parent / "core" / "catalog" / "artifact_selection.js"
).read_text("utf-8")
_MEMBER_SELECTION = f'<script data-agenticos="selection">{_SELECTION_SCRIPT}</script>'


def render(
    version: ArtifactVersion,
    data: bytes,
    *,
    title: str,
    nonce: str,
    live: bool,
    initial: Mapping[str, AnyBindingData] | None = None,
    actions: bool = False,
    form: bool = False,
    member: bool = False,
) -> bytes:
    """The document a frame shows: HTML as written, Markdown rendered into a page.

    Either way behind :func:`platform_script`, which names the version's bindings
    and, with `initial`, carries their data.
    """
    if version.media_type == ArtifactMediaType.MARKDOWN:
        body = _MARKDOWN.render(data.decode("utf-8"))
        data = _MARKDOWN_PAGE.format(title=escape(title), body=body).encode("utf-8")
    names = [binding["name"] for binding in version.bindings]
    script = platform_script(
        nonce=nonce, live=live, names=names, initial=initial, actions=actions, form=form
    )
    if b"app-file:" in data:
        script += f"<script>{_FILE_BLOCKS}</script>"
    if member:
        script += _MEMBER_SELECTION
    return with_platform_script(data, script)


async def library_file(name: str) -> tuple[bytes, str]:
    """One file of the library set and its media type, read once and kept.

    Raises:
        NotFoundError: The name is not one the set serves.
    """
    media_type = ARTIFACT_LIBRARY.get(name)
    if media_type is None:
        raise NotFoundError(message="No such library file", details={"name": name})
    data = _library_bytes.get(name)
    if data is None:
        data = await asyncio.to_thread((_LIBRARY_ROOT / name).read_bytes)
        _library_bytes[name] = data
    return data, media_type


_EMBED_FORM_SCRIPT = """
  // The page's form: values go to this link's form route, never anywhere the page
  // names, and the visitor reads what was sent. One at a time; the page hears a code.
  var form = __FORM__;
  var sent = document.getElementById("sent");
  var sentText = document.getElementById("sent-text");
  var sending = false;
  document.getElementById("sent-close").addEventListener("click", function () {
    sent.hidden = true;
  });
  function described(values) {
    return Object.keys(values).map(function (key) {
      var value = values[key];
      return key + ": " + (typeof value === "string" ? value : JSON.stringify(value));
    }).join(", ");
  }
  function outcome(status, body) {
    if (status === 201) return { status: "sent" };
    if (status === 422) {
      var details = body && body.error && body.error.details;
      var problems = details && Array.isArray(details.problems) ? details.problems : [];
      return {
        status: "invalid_input",
        problems: problems.map(function (item) {
          return { field: String(item && item.field), kind: String(item && item.type) };
        })
      };
    }
    if (status === 429) return { status: "rate_limited" };
    if (status === 403 || status === 404) return { status: "unavailable" };
    return { status: "failed" };
  }
  window.addEventListener("message", function (event) {
    if (event.source !== frame.contentWindow) return;
    var data = event.data;
    if (!data || data.type !== "agenticos:submit" || data.n !== form.n) return;
    if (typeof data.id !== "string") return;
    function reply(result) {
      frame.contentWindow.postMessage(
        Object.assign({ type: "agenticos:submit-result", n: form.n, id: data.id }, result), "*"
      );
    }
    var values = data.values;
    if (sending) return reply({ status: "busy" });
    if (!values || typeof values !== "object" || Array.isArray(values)) {
      return reply({ status: "invalid_input" });
    }
    var what, payload;
    try {
      what = described(values);
      payload = JSON.stringify({ version: form.version, values: values });
    } catch (error) {
      return reply({ status: "invalid_input" });
    }
    sending = true;
    sentText.textContent = "Sending: " + what;
    sent.hidden = false;
    fetch(form.url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      credentials: "omit",
      cache: "no-store"
    }).then(function (response) {
      return response.json().catch(function () { return null; }).then(function (body) {
        return outcome(response.status, body);
      });
    }, function () {
      return { status: "failed" };
    }).then(function (result) {
      sending = false;
      sentText.textContent = (result.status === "sent" ? "Sent: " : "Not sent: ") + what;
      reply(result);
    });
  });
"""
"""What the embed document adds for a page that declares a form: `__FORM__` is its config."""


def _embed_document(
    *,
    nonce: str,
    title: str,
    frame_url: str | None,
    public_url: str,
    form: EmbedForm | None = None,
) -> bytes:
    """The embed page: the artifact in a sandboxed frame, and a bar for its links.

    Without a frame URL it says the page opens on its own address instead - a link
    behind a password cannot be typed into somebody else's site. Nor does it carry
    the page's title then: the embed address answers anyone who has the key, and a
    title is often exactly what the password was meant to keep - a client's name.

    With a `form`, the document also answers its page's `submit`: it posts the values to
    the public link's form route on its own origin, one request at a time, shows the
    visitor in a second bar what was sent and how it went, and tells the page a short
    code. Only a request from its own frame under the page's nonce is taken.
    """
    safe_title = escape(title) if frame_url is not None else "Protected page"
    if frame_url is None:
        body = (
            f'<p class="note">This page is protected. <a href="{escape(public_url)}" '
            'target="_blank" rel="noopener noreferrer">Open it on its own page</a>.</p>'
        )
    else:
        body = (
            f'<iframe id="page" title="{safe_title}" src="{escape(frame_url)}" '
            'sandbox="allow-scripts allow-modals" referrerpolicy="no-referrer"></iframe>'
            '<div id="bar" hidden><span>Open <strong id="address"></strong>?</span>'
            '<a id="open" target="_blank" rel="noopener noreferrer">Open</a>'
            '<button id="cancel" type="button">Cancel</button></div>'
        )
        if form is not None:
            body += (
                '<div id="sent" role="status" hidden><span id="sent-text"></span>'
                '<button id="sent-close" type="button">Close</button></div>'
            )
    form_script = (
        _EMBED_FORM_SCRIPT.replace(
            "__FORM__",
            _script_json({"n": form.page_nonce, "version": form.version, "url": form.url}),
        )
        if form is not None
        else ""
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{safe_title}</title>
<style>
:root {{ color-scheme: light dark; }}
html, body {{ margin: 0; height: 100%; }}
body {{ font: 14px/1.4 system-ui, sans-serif; }}
iframe {{ border: 0; width: 100%; height: 100%; display: block; }}
.note {{ padding: 1rem; }}
#bar {{ position: fixed; left: 0; right: 0; bottom: 0; display: flex; gap: 0.5rem;
  align-items: center; padding: 0.5rem 0.75rem; background: Canvas; color: CanvasText;
  border-top: 1px solid color-mix(in srgb, CanvasText 20%, transparent); }}
#bar span, #sent span {{ flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
#bar[hidden], #sent[hidden] {{ display: none; }}
#sent {{ position: fixed; left: 0; right: 0; bottom: 0; display: flex; gap: 0.5rem;
  align-items: center; padding: 0.5rem 0.75rem; background: Canvas; color: CanvasText;
  border-top: 1px solid color-mix(in srgb, CanvasText 20%, transparent); }}
</style></head><body>
{body}
<script nonce="{nonce}">(function () {{
  var frame = document.getElementById("page");
  var bar = document.getElementById("bar");
  if (!frame || !bar) return;
  var open = document.getElementById("open");
  window.addEventListener("message", function (event) {{
    if (event.source !== frame.contentWindow) return;
    // One address at a time: while the bar asks about one, a page posting another
    // would swap what the reader is reading for what they then click.
    if (!bar.hidden) return;
    var data = event.data;
    if (!data || data.type !== "agenticos:open-link" || typeof data.href !== "string") return;
    var url;
    try {{ url = new URL(data.href); }} catch (error) {{ return; }}
    if (url.protocol !== "https:" && url.protocol !== "http:") return;
    document.getElementById("address").textContent = url.href;
    open.href = url.href;
    bar.hidden = false;
  }});
  open.addEventListener("click", function () {{ bar.hidden = true; }});
  document.getElementById("cancel").addEventListener("click", function () {{ bar.hidden = true; }});
{form_script}
}})();</script>
</body></html>
""".encode()


def _form_audited(actions: Sequence[dict[str, str]]) -> dict[str, str]:
    """The workflow a published version's public link may submit to, when it declares one."""
    form = artifact_actions.form_of(actions)
    return {"form_workflow_id": str(form.form_workflow_id)} if form is not None else {}


def _agent_actions_audited(actions: Sequence[dict[str, str]]) -> dict[str, list[str]]:
    """The agents a published version may run (#3898), when it declares any: kept apart
    from `actions`, which has only ever listed workflow ids."""
    agents = [a["agent_id"] for a in actions if "agent_id" in a]
    return {"agent_actions": agents} if agents else {}


def _refuse_key(ctx: Principal) -> None:
    """Following a page is a person's preference; a key changes none of them."""
    if ctx.api_key_id is not None:
        raise AuthorizationError(
            message="Following an app is a person's choice, made in the console, not by an API key",
            details={"subject": "api_key"},
        )


class ArtifactService:
    """Open, share and manage the artifacts an organization's agents published."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(
        self,
        ctx: Principal,
        artifact_id: UUID,
        *,
        perm: Perm = Perm.ARTIFACTS_VIEW,
        archived: bool = False,
    ) -> Artifact:
        """The artifact, when the caller may do `perm` to it.

        Args:
            archived: Whether an archived artifact is found too. Only reading it,
                archiving, restoring and deleting it ask for one; to every other
                path an archived page is a missing one.

        Raises:
            NotFoundError: No such artifact in the caller's organization, one the
                caller may not do `perm` to, or an archived one not asked for.
        """
        artifact = await artifact_repo.get(
            self.db, artifact_id, organization_id=ctx.organization_id
        )
        # 404 for all three: whether a private artifact exists is itself something
        # the caller may not learn, and a revoked member is told the same thing.
        if (
            artifact is None
            or (artifact.archived_at is not None and not archived)
            or not await _authorized(self.db, ctx, artifact, perm)
        ):
            raise NotFoundError(message="App not found", details={"artifact_id": str(artifact_id)})
        return artifact

    async def read(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """One artifact, and whether the caller may manage it - decided here, grants included.

        An archived artifact is read only by a caller who may edit it, the one who
        can restore it; anybody else is told it is not found.
        """
        try:
            artifact = await self.get(ctx, artifact_id, archived=True)
        except NotFoundError:
            await self._offer_access_request(ctx, artifact_id)
            raise
        can_edit = await _authorized(self.db, ctx, artifact, Perm.ARTIFACTS_EDIT)
        if archived_hidden(artifact, can_edit=can_edit):
            raise NotFoundError(message="App not found", details={"artifact_id": str(artifact_id)})
        return await self._detail(ctx, artifact, can_edit=can_edit)

    async def load(self, ctx: Principal, artifact_id: UUID) -> Artifact:
        """The artifact in the caller's organization, for the sharing routes to check further.

        Asks nothing of the caller's access to a live page - sharing decides who may
        manage it - but an archived page is found only by a caller who may edit it, as
        :meth:`read` answers.

        Raises:
            NotFoundError: No such artifact in the caller's organization, or an
                archived one the caller may not edit.
        """
        artifact = await artifact_repo.get(
            self.db, artifact_id, organization_id=ctx.organization_id
        )
        if artifact is not None:
            # Only an archived page asks who may edit it.
            can_edit = artifact.archived_at is None or await _authorized(
                self.db, ctx, artifact, Perm.ARTIFACTS_EDIT
            )
            if not archived_hidden(artifact, can_edit=can_edit):
                return artifact
        raise NotFoundError(message="App not found", details={"artifact_id": str(artifact_id)})

    async def _offer_access_request(self, ctx: Principal, artifact_id: UUID) -> None:
        """Answer a member who cannot open a page that they may ask for access, in place of
        "not found" - and nothing else about it: no title, owner or agent.

        Raises nothing for anyone else (another organization's page, an archived or
        missing one, a caller with no member behind them), who keep the plain 404.

        Raises:
            AccessRequestableError: The page is in the caller's organization, live, and
                theirs to ask for.
        """
        artifact = await artifact_repo.get(
            self.db, artifact_id, organization_id=ctx.organization_id
        )
        if artifact is None or artifact.archived_at is not None or ctx.user_id is None:
            return
        if (
            await member_repo.get_active(
                self.db, organization_id=ctx.organization_id, user_id=ctx.user_id
            )
            is None
        ):
            return
        asked = await artifact_share_request_repo.pending(
            self.db, artifact.id, kind=ShareRequestKind.ACCESS, requester_user_id=ctx.user_id
        )
        raise AccessRequestableError(
            details={"artifact_id": artifact.id, "requested": asked is not None}
        )

    async def follow(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Be told in the inbox when this page gets a new version (#1977).

        Anybody who may open the page may follow it; following twice is
        following once. A person's own choice, made in the console: an
        organization key is refused, since a read-only one would otherwise
        change its issuer's notifications.

        Raises:
            AuthorizationError: The caller is an organization key.
        """
        _refuse_key(ctx)
        artifact = await self.get(ctx, artifact_id)
        await artifact_repo.follow(self.db, artifact_id=artifact.id, user_id=ctx.subject_id)
        return await self.read(ctx, artifact.id)

    async def unfollow(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Stop being told about new versions. Not following already is not an error.

        Raises:
            AuthorizationError: The caller is an organization key - see `follow`.
        """
        _refuse_key(ctx)
        artifact = await self.get(ctx, artifact_id)
        await artifact_repo.unfollow(self.db, artifact_id=artifact.id, user_id=ctx.subject_id)
        return await self.read(ctx, artifact.id)

    async def _detail(
        self, ctx: Principal, artifact: Artifact, *, can_edit: bool
    ) -> ArtifactDetail:
        """The artifact at the version `ctx` is served, with its consent for one served the latest."""
        view = await served(self.db, ctx, artifact, can_edit=can_edit)
        current = view.version
        names = await artifact_repo.environment_names(
            self.db, [artifact.environment_id] if artifact.environment_id else []
        )
        pinned = (
            await artifact_repo.get_version_by_number(
                self.db, artifact.id, artifact.public_version_number
            )
            if artifact.public_version_number is not None
            else None
        )
        discussion: Literal["hidden", "view", "comment", "edit"] = "hidden"
        if ctx.user_id and not ctx.api_key_id and artifact.archived_at is None:
            if can_edit:
                discussion = "edit"
            elif current:
                access = await resource_grant_repo.discussion_access(
                    self.db, ctx.organization_id, ctx.user_id, artifact.id
                )
                discussion = (
                    "comment" if "comment" in access else "view" if "view" in access else "hidden"
                )
        return ArtifactDetail(
            **self._read(artifact, current, names).model_dump(),
            discussion=discussion,
            can_edit=can_edit,
            following=ctx.user_id is not None
            and await artifact_repo.is_following(
                self.db, artifact_id=artifact.id, user_id=ctx.user_id
            ),
            public_link=ArtifactPublicLinkRead(
                execution_choices=await public_app.choices(self.db, ctx, artifact)
                if can_edit
                else [],
                execution=PublicExecution.model_validate(
                    {
                        k: v
                        for k, v in artifact.public_execution.items()
                        if k in PublicExecution.model_fields
                    }
                )
                if can_edit and artifact.public_execution
                else None,
                expires_at=artifact.public_expires_at,
                pinned_version_id=pinned.id if pinned is not None else None,
                pinned_version=artifact.public_version_number,
                password_protected=artifact.public_password_hash is not None,
                view_count=artifact.public_view_count,
                last_viewed_at=artifact.public_last_viewed_at,
                embed_origins=list(artifact.embed_origins or []),
                embed_url=embed_url_for(artifact),
            ),
            may_change_owner=may_change_owner(ctx, artifact),
            may_grant_edit_data=may_grant_edit_data(ctx, artifact),
            may_confirm_public_data=may_confirm(ctx, artifact),
            public_data=(
                await ArtifactPublicDataService(self.db).state(ctx, artifact) if can_edit else None
            ),
            bindings=_binding_reads(current) if can_edit else [],
            consent=(
                await self._consent(ctx, artifact, current, can_edit=can_edit)
                if view.latest and current is not None and current.bindings
                else None
            ),
        )

    async def detail(self, ctx: Principal, artifact: Artifact) -> ArtifactDetail:
        """`artifact` as `ctx` reads it, whether they may edit it decided here."""
        return await self._detail(ctx, artifact, can_edit=await self._can_edit(ctx, artifact))

    async def _consent(
        self, ctx: Principal, artifact: Artifact, latest: ArtifactVersion, *, can_edit: bool
    ) -> ArtifactConsentRead:
        """Where the latest version's data stands, for a caller served it."""
        membership = await owner_membership_id(self.db, artifact)
        state = shown_state(latest, artifact, membership)
        audience = await artifact_repo.latest_served(self.db, artifact.id)
        confirms = may_confirm(ctx, artifact)
        automatic = state == ConsentState.CONSENTED and latest.consent_automatic
        owner = ctx.user_id is not None and ctx.user_id == artifact.owner_user_id
        return ArtifactConsentRead(
            version=latest.number,
            state=state.value,
            fingerprint=latest.query_fingerprint,
            automatic=automatic,
            grown=await grown(self.db, ctx, artifact, latest) if automatic and confirms else [],
            via=(
                await name_of(self.db, latest.consent_via_grant)
                if automatic and confirms and latest.consent_via_grant is not None
                else None
            ),
            audience_version=audience.number if audience is not None else None,
            shared=audience is not None
            and (not audience.bindings or consent_holds(audience, artifact, membership)),
            owner_name=await _owner_name(self.db, artifact),
            withdrawn_at=artifact.consent_withdrawn_at,
            auto_consent=artifact.auto_consent,
            may_confirm=confirms,
            may_withdraw=can_edit and as_themselves(ctx),
            may_enable_auto_consent=owner and as_themselves(ctx),
            may_disable_auto_consent=owner
            or PrincipalService.scope_for(ctx, Perm.ARTIFACTS_EDIT) is Scope.ALL,
        )

    @staticmethod
    def _read(
        artifact: Artifact, current: ArtifactVersion | None, environment_names: dict[UUID, str]
    ) -> ArtifactRead:
        return ArtifactRead(
            id=artifact.id,
            name=artifact.name,
            title=artifact.title,
            visibility=artifact.visibility,
            owner_user_id=artifact.owner_user_id,
            agent_id=artifact.agent_id,
            environment_id=artifact.environment_id,
            environment_name=(
                environment_names.get(artifact.environment_id)
                if artifact.environment_id is not None
                else None
            ),
            public_url=public_url_for(artifact),
            published_at=artifact.published_at,
            current_version=(
                ArtifactVersionRead.model_validate(current) if current is not None else None
            ),
            live=current is not None and bool(current.bindings),
            archived_at=artifact.archived_at,
            created_at=artifact.created_at,
            updated_at=artifact.updated_at,
        )

    async def _listing_query(
        self,
        ctx: Principal,
        *,
        shared_with_me: bool,
        include_archived: bool,
        search: str | None,
        agent_id: UUID | None,
        only_ids: Sequence[UUID] | None,
        project_id: UUID | None,
    ) -> Select[Artifact] | None:
        """Authorized product select for listing, or `None` when the caller lists nothing."""
        if ctx.is_anonymous:
            return None
        principal = ctx
        authz = AuthorizationService(self.db)
        edit_scope = PrincipalService.scope_for(ctx, Perm.ARTIFACTS_EDIT)
        edit_ids: list[UUID] = []
        if include_archived:
            edit_reach = await shareable_list_reach(
                self.db,
                principal,
                resource_type_key=ARTIFACT.key,
                perm=Perm.ARTIFACTS_EDIT,
            )
            if edit_reach not in (Empty, SeeAll):
                edit_ids = list(edit_reach)
        archived_reach = artifact_repo._editable(
            user_id=ctx.subject_id, scope=edit_scope, grant_ids=edit_ids
        )
        grant_ids: list[UUID] = []
        if shared_with_me:
            # Product narrowing: org-visible or granted, never the caller's own.
            grant_ids = await resource_grant_repo.list_shared_ids(
                self.db,
                organization_id=ctx.organization_id,
                subject_user_id=ctx.subject_id,
                resource_type=ARTIFACT.key,
            )
        q = artifact_repo.listing_select(
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            shared_with_me=shared_with_me,
            shared_ids=grant_ids,
            include_archived=include_archived,
            archived_reach=archived_reach,
            search=search,
            agent_id=agent_id,
            only_ids=only_ids,
            project_id=project_id,
        )
        return await authz.filter_query(principal, Action.ARTIFACTS_VIEW, q)

    async def list_readable(
        self,
        ctx: Principal,
        *,
        shared_with_me: bool = False,
        include_archived: bool = False,
        search: str | None = None,
        agent_id: UUID | None = None,
        group_id: UUID | None = None,
        project_id: UUID | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> ArtifactList:
        """A page of the artifacts this caller may open, newest publication first.

        Archived ones only with `include_archived`, and then only those the caller may
        edit - the rule :meth:`read` applies. Each is read at the version the caller is
        served; one with none available to them yet has no `current_version`.

        `group_id` narrows to the pages shared with one group, and each page
        names the groups it is shared with, as every other resource's card does.
        `project_id` narrows to the pages made in one project's chats; a project
        the caller cannot see answers 404, as opening it does.

        Raises:
            NotFoundError: If `project_id` names a project the caller cannot see.
        """
        if project_id is not None:
            await ProjectService(self.db).get(ctx, project_id)
        q = await self._listing_query(
            ctx,
            shared_with_me=shared_with_me,
            include_archived=include_archived,
            search=search,
            agent_id=agent_id,
            only_ids=await shared_with_group(
                self.db, ctx, resource_type=ARTIFACT, group_id=group_id
            ),
            project_id=project_id,
        )
        if q is None:
            return ArtifactList(items=[], total=0)
        items, total = await artifact_repo.page_listing(self.db, q, skip=skip, limit=limit)
        current = await served_many(self.db, ctx, items)
        groups = await groups_sharing(
            self.db, ctx, resource_type=ARTIFACT, resource_ids=[item.id for item in items]
        )
        departments = await groups_sharing(
            self.db,
            ctx,
            resource_type=ARTIFACT,
            resource_ids=[key for key, names in groups.items() if names],
            member_only=True,
        )
        names = await artifact_repo.environment_names(
            self.db, sorted({item.environment_id for item in items if item.environment_id})
        )
        return ArtifactList(
            items=[
                self._read(item, current.get(item.id), names).model_copy(
                    update={
                        "shared_groups": groups[item.id],
                        "my_departments": departments.get(item.id, []),
                    }
                )
                for item in items
            ],
            total=total,
        )

    async def publishing_agents(self, ctx: Principal) -> ArtifactAgentList:
        """The agents behind the artifacts this caller may open - the list's agent filter."""
        if ctx.is_anonymous:
            return ArtifactAgentList(items=[])
        principal = ctx
        q = artifact_repo.publishing_agents_select(organization_id=ctx.organization_id)
        q = await AuthorizationService(self.db).filter_query(principal, Action.ARTIFACTS_VIEW, q)
        agents = await artifact_repo.publishing_agents(self.db, q)
        return ArtifactAgentList(
            items=[
                ArtifactAgent(
                    id=agent.id,
                    name=agent.name,
                    slug=agent.slug,
                    has_avatar=agent.has_avatar,
                    avatar_color=agent.avatar_color,
                )
                for agent in agents
            ]
        )

    async def versions(self, ctx: Principal, artifact_id: UUID) -> ArtifactVersionList:
        """The kept versions the caller may open, newest first.

        All of them for a caller served the latest version; for the page's audience,
        the consented or unbound ones up to the one it is served - never one waiting
        for consent, or declined.
        """
        artifact = await self.get(ctx, artifact_id)
        view = await self._served(ctx, artifact)
        versions = visible_versions(view, await artifact_repo.list_versions(self.db, artifact.id))
        membership = (
            await owner_membership_id(self.db, artifact)
            if any(version.consent_state == ConsentState.CONSENTED.value for version in versions)
            else None
        )
        return ArtifactVersionList(
            items=[
                ArtifactVersionRead.model_validate(version).model_copy(
                    update={"consent_state": shown_state(version, artifact, membership).value}
                )
                for version in versions
            ],
            total=len(versions),
        )

    async def _served(self, ctx: Principal, artifact: Artifact) -> Served:
        """The version `ctx` is served of `artifact`, with whether they may edit it decided here."""
        can_edit = await _authorized(self.db, ctx, artifact, Perm.ARTIFACTS_EDIT)
        return await served(self.db, ctx, artifact, can_edit=can_edit)

    async def _filing_action(self, ctx: Principal, artifact: Artifact, workflow_id: UUID) -> str:
        view = await self._served(ctx, artifact)
        if view.version is not None:
            actions = await artifact_actions.viewer_actions(self.db, ctx, view.version)
            for action in actions:
                if action.workflow_id == workflow_id and any(
                    field.type in ("file", "files") for field in action.fields
                ):
                    return action.name
        raise BadRequestError(message="Select a current workflow action with a file input")

    async def automatic_task(
        self, ctx: Principal, artifact_id: UUID, data: AutomaticAppTaskCreate
    ) -> AppTaskRead:
        """Create a task only for a destination the authenticated caller just reviewed."""
        artifact = await self.get(ctx, artifact_id)
        workflow = await self._filing_action(ctx, artifact, data.workflow_id)
        configured = (artifact.task_destinations or {}).get(str(data.workflow_id))
        if configured != data.destination.model_dump(mode="json"):
            raise BadRequestError(
                message="The App destination changed. Reload and confirm it again."
            )
        return await AppTaskService(self.db).automatic(ctx, artifact, data, workflow)

    async def update(
        self, ctx: Principal, artifact_id: UUID, data: ArtifactUpdate
    ) -> ArtifactDetail:
        """Update title or authenticated workflow filing preferences without changing page content."""
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
        if data.filing is not None:
            rule = data.filing
            await self._filing_action(ctx, artifact, rule.workflow_id)
            if rule.destination is not None:
                await ProjectService(self.db).get(
                    ctx, rule.destination.project_id, perm=Perm.PROJECTS_USE
                )
                project_path(rule.destination.root)
            locked = await artifact_repo.lock(self.db, artifact.id)
            if locked is None:
                raise NotFoundError(message="App not found")
            destinations = dict(locked.task_destinations or {})
            if rule.destination is None:
                destinations.pop(str(rule.workflow_id), None)
            else:
                destinations[str(rule.workflow_id)] = rule.destination.model_dump(mode="json")
            artifact = await artifact_repo.update(
                self.db, artifact=locked, update_data={"task_destinations": destinations}
            )
        if data.title is not None:
            artifact = await artifact_repo.update(
                self.db, artifact=artifact, update_data={"title": data.title}
            )
        return await self._detail(ctx, artifact, can_edit=True)

    async def publish_draft(
        self,
        ctx: Principal,
        locked: Artifact,
        latest: ArtifactVersion | None,
        media_type: ArtifactMediaType,
        content: str,
    ) -> ArtifactVersion:
        """Publish an editor's locked revision using the ordinary consent and retention rules."""
        data = content.encode()
        if problem := publish_problem(name=locked.name, media_type=media_type, data=data):
            raise BadRequestError(message=problem, details={})
        bindings = await self._reresolved(ctx, locked, _bindings_of(latest))
        actions = latest.actions if latest else []
        await self._recheck_actions(
            ctx, locked, artifact_actions.actions_of(actions), artifact_actions.form_of(actions)
        )
        digest = hashlib.sha256(data).hexdigest()
        path = version_storage_path(locked, digest, media_type)
        await get_file_storage().save_at(path, data)
        version = await _append_version(
            self.db,
            locked,
            latest,
            media_type=media_type.value,
            size_bytes=len(data),
            sha256=digest,
            storage_path=path,
            run_id=None,
            bindings=[b.model_dump(mode="json") for b in bindings],
            actions=actions,
            consent=await consent_for(
                self.db, locked, fingerprint=fingerprint(bindings), person=ctx
            ),
            actor_user_id=ctx.subject_id,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.draft_published",
            target_type="artifact",
            target_id=str(locked.id),
            details={"version": version.number},
        )
        await _audit_automatic_consent(self.db, locked, version, actor_user_id=ctx.user_id)
        return version

    async def restore_version(
        self, ctx: Principal, artifact_id: UUID, version_id: UUID
    ) -> ArtifactDetail:
        """Make a kept version the current one again, as a new version with its bytes.

        History is never rewritten: the restore is itself a version, so it can be
        undone the same way, and the conversation that published the version it
        replaced still opens that one. The bytes are content-addressed, so nothing
        new is stored. The new version records the number it was restored from,
        so the history says which versions a person put back rather than a run
        wrote. Restoring the current version changes nothing.

        A restored version's page queries are kept, and what they reach is read
        again from the tables now (:func:`~app.services.artifact_bindings.reresolve`):
        the caller and the page's owner must both read every table they reach. Its
        consent is decided as a publish's is: carried when the queries match the
        newest consent that holds, automatic for the owner's own restore with
        auto-consent on, and waiting for the owner otherwise.

        Raises:
            NotFoundError: The artifact is not the caller's to change, the version
                is not one of its kept versions, or storage no longer has its
                bytes - restored, it would be a current version that 404s.
            AuthorizationError: The caller or the page's owner cannot read a table
                the version's data reads, or the version declares actions that the
                page's agent no longer binds, that are no longer startable by hand, or
                that the caller may not view and run - or that agent or its spec is gone.
            BadRequestError: A table no longer answers a filter or the sort of the
                version's data - a column converted since.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
        locked = await artifact_repo.lock(self.db, artifact.id)
        source = await artifact_repo.get_version(self.db, version_id, artifact_id=artifact.id)
        if locked is None or source is None:
            raise NotFoundError(
                message="This version of the app is no longer kept",
                details={"artifact_id": artifact_id, "version_id": version_id},
            )
        latest = await artifact_repo.latest_version(self.db, locked.id)
        if latest is not None and latest.id == source.id:
            return await self._detail(ctx, locked, can_edit=True)
        if not await get_file_storage().exists(source.storage_path):
            logger.warning(
                "artifact_bytes_missing",
                extra={"version_id": str(source.id), "storage_path": source.storage_path},
            )
            raise NotFoundError(
                message="That version's content is gone from storage, so it cannot be restored",
                details={"artifact_id": artifact_id, "version_id": version_id},
            )
        bindings = await self._reresolved(ctx, locked, _bindings_of(source))
        await self._recheck_actions(
            ctx,
            locked,
            artifact_actions.actions_of(source.actions),
            artifact_actions.form_of(source.actions),
        )
        version = await _append_version(
            self.db,
            locked,
            latest,
            media_type=source.media_type,
            size_bytes=source.size_bytes,
            sha256=source.sha256,
            storage_path=source.storage_path,
            run_id=None,
            bindings=[binding.model_dump(mode="json") for binding in bindings],
            actions=source.actions,
            consent=await consent_for(
                self.db, locked, fingerprint=fingerprint(bindings), person=ctx
            ),
            restored_from=source.number,
            actor_user_id=ctx.subject_id,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.version_restored",
            target_type="artifact",
            target_id=str(locked.id),
            details={
                "version": version.number,
                "restored": source.number,
                "bindings": [binding.name for binding in bindings],
            },
        )
        await _audit_automatic_consent(self.db, locked, version, actor_user_id=ctx.user_id)
        return await self._detail(ctx, locked, can_edit=True)

    async def _recheck_actions(
        self,
        ctx: Principal,
        artifact: Artifact,
        stored: list[ArtifactAction],
        form: ArtifactForm | None = None,
    ) -> None:
        """Refuse a restore whose actions or form the agent's spec or the caller no longer
        allows.

        The allowlist is the workflows bound in the Workflows capability of the spec the
        page's agent runs now in the page's environment; an agent or spec that is gone
        refuses the restore.
        """
        if not stored and form is None:
            return
        from app.agents.capabilities.workflows import workflow_ids_of

        spec = await self._publishing_spec(artifact)
        if spec is None:
            raise AuthorizationError(
                message=(
                    "This version runs workflows or agents, but the page's agent is gone, so "
                    "it can't be restored."
                ),
                details={"artifact_id": artifact.id},
            )
        problems = await artifact_actions.reresolve_actions(
            self.db,
            stored,
            organization_id=artifact.organization_id,
            person=ctx,
            allowed=frozenset(workflow_ids_of(spec)),
            allowed_agents=app_agent_actions.subagent_ids(spec),
        )
        if form is not None:
            problem = await artifact_actions.reresolve_form(
                self.db,
                form,
                organization_id=artifact.organization_id,
                person=ctx,
                allowed=frozenset(workflow_ids_of(spec)),
            )
            if problem is not None:
                problems.append(problem)
        if problems:
            raise AuthorizationError(
                message=f"{' '.join(problems)} So this version can't be restored with its actions.",
                details={"artifact_id": artifact.id},
            )

    async def _allowed_workflows(self, artifact: Artifact) -> frozenset[UUID] | None:
        """The workflows bound in the Workflows capability of the spec the page's agent
        runs now, in the page's environment; `None` when that agent or spec is gone."""
        # Function-local: the capability package reaches the services through the factory.
        from app.agents.capabilities.workflows import workflow_ids_of

        spec = await self._publishing_spec(artifact)
        return None if spec is None else frozenset(workflow_ids_of(spec))

    async def _publishing_spec(self, artifact: Artifact) -> AgentSpec | None:
        """The spec the page's agent runs now, in the page's environment; `None` when
        that agent or spec is gone."""
        if artifact.agent_id is None:
            return None
        agent = await agent_repo.get(
            self.db, artifact.agent_id, organization_id=artifact.organization_id
        )
        if agent is None:
            return None
        version_id = agent.current_version_id
        if artifact.environment_id is not None:
            environment = await agent_environment_repo.get(
                self.db, artifact.environment_id, organization_id=artifact.organization_id
            )
            version_id = environment.version_id if environment is not None else None
        if version_id is None:
            return None
        version = await agent_repo.get_version(
            self.db, version_id, organization_id=artifact.organization_id
        )
        if version is None:
            return None
        return AgentSpec.model_validate(version.spec)

    async def _reresolved(
        self, ctx: Principal, artifact: Artifact, stored: list[StoredBinding]
    ) -> list[StoredBinding]:
        """A restored version's page queries, each with its reach read again as `ctx`."""
        if not stored:
            return []
        logged = [b.name for b in stored if isinstance(b, WorkflowLogBinding)]
        if logged and artifact.public_key is not None:
            raise BadRequestError(
                message=f"{public_link_problem(logged)} So this version can't be restored.",
                details={"artifact_id": artifact.id},
            )
        allowed: frozenset[UUID] = frozenset()
        if logged:
            bound = await self._allowed_workflows(artifact)
            if bound is None:
                raise AuthorizationError(
                    message=(
                        "This version reads a workflow's log, but the page's agent is gone, "
                        "so it can't be restored."
                    ),
                    details={"artifact_id": artifact.id},
                )
            allowed = bound
        owner = await _owner(self.db, artifact, ctx)
        resolved: list[StoredBinding] = []
        refused: list[Refused] = []
        for binding in stored:
            outcome = await reresolve(
                self.db, binding, person=ctx, owner=owner, workflow_ids=allowed
            )
            if isinstance(outcome, Refused):
                refused.append(outcome)
            else:
                resolved.append(outcome)
        if refused:
            message = f"{' '.join(r.message for r in refused)} So this version can't be restored."
            details = {"artifact_id": artifact.id}
            if any(r.forbidden for r in refused):
                raise AuthorizationError(message=message, details=details)
            raise BadRequestError(message=message, details=details)
        return resolved

    async def set_public_link(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Turn on the "anyone with the link" address, or rotate it when it is on.

        Rotating is the same call on purpose: a link that leaked is replaced by
        asking for a link, and the old key stops opening anything at once. The
        link's settings stay: a new address for the same link.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
        rotated = artifact.public_key is not None
        # Every version the link could show: the newest the audience is served, and any later.
        served = await artifact_repo.latest_served(self.db, artifact.id)
        logged = sorted(
            {
                b.name
                for version in await artifact_repo.list_versions(self.db, artifact.id)
                if served is None or version.number >= served.number
                for b in _bindings_of(version)
                if isinstance(b, WorkflowLogBinding)
            }
        )
        if logged:
            raise BadRequestError(
                message=public_link_problem(logged), details={"artifact_id": str(artifact.id)}
            )
        artifact = await artifact_repo.update(
            self.db,
            artifact=artifact,
            update_data={
                "public_key": secrets.token_urlsafe(_PUBLIC_KEY_BYTES),
                "public_execution": None,
            },
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.public_link_rotated" if rotated else "artifact.public_link_enabled",
            target_type="artifact",
            target_id=str(artifact.id),
        )
        return await self._detail(ctx, artifact, can_edit=True)

    async def update_public_link(
        self, ctx: Principal, artifact_id: UUID, data: ArtifactPublicLinkUpdate
    ) -> ArtifactDetail:
        """Change the public link's expiry, pinned version, password or embedding sites.

        The settings hold whether or not the link is on, so they can be made before
        it is. The audit entry names which settings changed, never a password.

        Raises:
            NotFoundError: The artifact is not the caller's to change.
            BadRequestError: An expiry in the past, a version that is not kept or
                whose data waits for consent, or an embedding site that is not an
                origin - each naming its field.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
        changes = writable(data, over=Artifact)
        update: dict[str, object] = {}
        if "expires_at" in changes:
            expires_at = changes["expires_at"]
            if expires_at is not None and expires_at <= datetime.now(UTC):
                raise refused_field("expires_at", "The link's expiry has to be in the future.")
            update["public_expires_at"] = expires_at
        if "pinned_version_id" in changes:
            # Under the lock a publish takes before it prunes, so the version
            # checked here cannot be pruned between the check and the write.
            await artifact_repo.lock(self.db, artifact.id)
            update["public_version_number"] = await self._pinned_number(
                artifact, changes["pinned_version_id"]
            )
        if "password" in changes:
            password = changes["password"]
            update["public_password_hash"] = (
                await asyncio.to_thread(get_password_hash, password)
                if password is not None
                else None
            )
        widened: PublicDataVoid | None = None
        if (
            "password" in changes
            and changes["password"] is None
            and artifact.public_password_hash is not None
        ):
            widened = PublicDataVoid.PASSWORD_REMOVED
        if "embed_origins" in changes:
            update["embed_origins"] = normalise_embed_origins(changes["embed_origins"])
            if set(update["embed_origins"]) - set(artifact.embed_origins or []):
                widened = PublicDataVoid.ORIGIN_ADDED
        # Replacing the audience or pin always needs a new, explicit review.
        if "execution" in changes:
            if update:
                raise refused_field(
                    "execution", "Save link settings separately before reviewing execution."
                )
            locked = await artifact_repo.lock(self.db, artifact.id)
            if locked is None:
                raise NotFoundError(message="App not found")
            artifact = locked
            update["public_execution"] = (
                (await public_app.authorize(self.db, ctx, artifact, data.execution)).model_dump(
                    mode="json"
                )
                if data.execution
                else None
            )
        elif update:
            update["public_execution"] = None
        if update:
            artifact = await artifact_repo.update(self.db, artifact=artifact, update_data=update)
            if widened is not None:
                # A wider audience than the one the owner confirmed for.
                artifact = await void_public_data(self.db, ctx, artifact, widened)
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="artifact.public_link_updated",
                target_type="artifact",
                target_id=str(artifact.id),
                details={"fields": sorted(changes)},
            )
        return await self._detail(ctx, artifact, can_edit=True)

    async def _pinned_number(self, artifact: Artifact, version_id: UUID | None) -> int | None:
        if version_id is None:
            return None
        version = await artifact_repo.get_version(self.db, version_id, artifact_id=artifact.id)
        if version is None:
            raise refused_field("pinned_version_id", "That version of the app is no longer kept.")
        # The link is for the audience, which never sees a version waiting for consent.
        if version.consent_state not in SERVED_STATES:
            raise refused_field(
                "pinned_version_id",
                "The owner hasn't confirmed that version's data, so the link can't show it.",
            )
        logged = [b.name for b in _bindings_of(version) if isinstance(b, WorkflowLogBinding)]
        if logged:
            raise refused_field("pinned_version_id", public_link_problem(logged))
        # A kept row whose bytes are gone would pin the link to a page that 404s.
        if not await get_file_storage().exists(version.storage_path):
            raise refused_field("pinned_version_id", "That version's content is gone from storage.")
        return version.number

    async def clear_public_link(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Turn the public address off. A frame already open keeps the page it has, but a
        reload of it is a 404 at once: its signed address is checked against the link."""
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
        artifact = await self._turn_off_public_link(ctx, artifact)
        return await self._detail(ctx, artifact, can_edit=True)

    async def _turn_off_public_link(
        self,
        ctx: Principal,
        artifact: Artifact,
        reason: PublicDataVoid = PublicDataVoid.LINK_OFF,
    ) -> Artifact:
        """Clear the public key, audited, when one is on, and with it the owner's consent to
        show the page's data on it (for `reason`). Its settings stay for next time."""
        # Under the lock a confirm takes, so one that began before this cannot land after it.
        locked = await artifact_repo.lock(self.db, artifact.id)
        artifact = locked or artifact
        artifact = await void_public_data(self.db, ctx, artifact, reason)
        if artifact.public_key is None:
            return artifact
        artifact = await artifact_repo.update(
            self.db,
            artifact=artifact,
            update_data={
                "public_key": None,
                "public_execution": None,
            },
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.public_link_disabled",
            target_type="artifact",
            target_id=str(artifact.id),
        )
        return artifact

    async def archive(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Archive a page: it keeps its versions, grants and name, and serves nothing.

        Its public link is turned off, as `clear_public_link` turns it off, and a
        restore does not turn it back on - an address that was sent out before the
        archive stays dead until someone makes a new one. A signed address minted
        before the archive serves nothing more either, so a frame already open
        keeps only what it had loaded. Archiving twice is not an error.

        Raises:
            NotFoundError: The artifact is not the caller's to change.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT, archived=True)
        if artifact.archived_at is not None:
            return await self._detail(ctx, artifact, can_edit=True)
        artifact = await self._turn_off_public_link(ctx, artifact, PublicDataVoid.ARCHIVED)
        artifact = await artifact_repo.update(
            self.db, artifact=artifact, update_data={"archived_at": datetime.now(UTC)}
        )
        await void_all(self.db, artifact, VoidReason.ARCHIVED)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.archived",
            target_type="artifact",
            target_id=str(artifact.id),
            details={"name": artifact.name},
        )
        return await self._detail(ctx, artifact, can_edit=True)

    async def unarchive(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Restore an archived page, so it is served again, as archiving left it.

        Asks for the same edit right archiving does. The public link stays off.

        Raises:
            NotFoundError: The artifact is not the caller's to change.
            BadRequestError: The artifact is not archived.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT, archived=True)
        if artifact.archived_at is None:
            raise BadRequestError(
                message=f"App '{artifact.title}' is not archived",
                details={"artifact_id": artifact.id},
            )
        artifact = await artifact_repo.update(
            self.db, artifact=artifact, update_data={"archived_at": None}
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.unarchived",
            target_type="artifact",
            target_id=str(artifact.id),
            details={"name": artifact.name},
        )
        return await self._detail(ctx, artifact, can_edit=True)

    async def _lock_for_delete(self, artifact: Artifact) -> None:
        """Release partial row locks before waiting for a busy writer to finish."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _DELETE_LOCK_SECONDS
        while True:
            try:
                async with self.db.begin_nested():
                    await artifact_repo.lock_for_delete(self.db, artifact)
            except DBAPIError as failure:
                if getattr(failure.orig, "sqlstate", None) != LOCK_NOT_AVAILABLE:
                    raise
                if loop.time() >= deadline:
                    raise ConcurrentChangeError(
                        message="This App is being updated. Nothing was deleted; try again.",
                        details={"artifact_id": artifact.id},
                    ) from failure
                await asyncio.sleep(0.05)
            else:
                return

    async def delete(self, ctx: Principal, artifact_id: UUID) -> None:
        """Delete an artifact, every version, its grants and its link - archived or not.

        The bytes go after the commit, so a rollback leaves rows that still point
        at what is stored.

        Raises:
            ConcurrentChangeError: Source locks stay busy beyond the short retry
                window. No grants, rows or stored bytes have been removed.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT, archived=True)
        await self._lock_for_delete(artifact)
        await resource_grant_repo.delete_for_resource(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=ARTIFACT.key,
            resource_id=artifact.id,
        )
        prefix = _prefix(artifact.organization_id, artifact.id)
        # Its App tasks go with it, and with them the copies they keep; Project files stay.
        task_files = await app_task_repo.storage_paths(
            self.db, await app_task_repo.task_ids_of(self.db, artifact_id=artifact.id)
        )
        await artifact_repo.delete_artifact(self.db, artifact)
        spawn_after_commit(self.db, delete_files_best_effort(task_files), name="app-task-files")
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.deleted",
            target_type="artifact",
            target_id=str(artifact_id),
            details={"name": artifact.name},
        )
        spawn_after_commit(self.db, _remove_prefix_best_effort(prefix), name="artifact-delete")

    async def disclosure(
        self, ctx: Principal, artifact_id: UUID, version_id: UUID
    ) -> ArtifactDisclosure:
        """What confirming a version would share, and with whom, in words.

        Each page query as its owner reads the tables now, every table it reads, and
        the page's audience: its visibility, the people and groups it is shared with,
        and the roles that open every page. For a caller who may confirm it
        (:func:`~app.services.artifact_consent.may_confirm`).

        Raises:
            NotFoundError: The artifact is not the caller's to open, or the version is
                not one of its kept versions.
            AuthorizationError: The caller may not confirm its data.
        """
        artifact = await self.get(ctx, artifact_id)
        self.held_to_confirming(ctx, artifact)
        version = await self.kept(artifact, version_id)
        bindings = _bindings_of(version)
        problem, sources = await self.tables_for_words(ctx, artifact, bindings)
        log_parts = await self.log_words(ctx, artifact, bindings)
        people, groups = await self._grantees(ctx, artifact)
        shown = {
            binding.name: binding
            for binding in bindings
            if isinstance(binding, ArtifactBinding)
            and all(table_id in sources for table_id in binding.reach.tables)
        }
        return ArtifactDisclosure(
            version=version.number,
            fingerprint=version.query_fingerprint,
            bindings={
                **{name: disclose(binding, sources) for name, binding in shown.items()},
                **{name: disclose_log(parts) for name, parts in log_parts.items()},
            },
            parts={
                **{name: describe(binding, sources) for name, binding in shown.items()},
                **log_parts,
            },
            tables=sorted({source.name for source in sources.values()}),
            visibility=artifact.visibility,
            people=people,
            groups=groups,
            roles=[
                *PAGE_ROLES,
                *await custom_role_repo.names_holding(
                    self.db,
                    artifact.organization_id,
                    permission=Perm.ARTIFACTS_VIEW.value,
                    scopes=[Scope.ALL.value],
                ),
            ],
            problem=problem,
        )

    async def log_words(
        self, ctx: Principal, artifact: Artifact, bindings: Sequence[StoredBinding]
    ) -> dict[str, WorkflowLogParts]:
        """The workflow-log bindings as structured parts, each workflow named as the page's
        owner may view it - or, for what the owner no longer may, as `ctx` does. One neither
        may view is left out: its name is not for them."""
        owner_principal = (
            await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=artifact.owner_user_id
            )
            if artifact.owner_user_id is not None
            else None
        )
        owner = owner_principal
        parts: dict[str, WorkflowLogParts] = {}
        for binding in bindings:
            if not isinstance(binding, WorkflowLogBinding):
                continue
            workflow = None
            for reader in (owner, ctx):
                if reader is not None and workflow is None:
                    workflow = await workflow_of(self.db, reader, binding)
            if workflow is not None:
                parts[binding.name] = await parts_of(self.db, binding, workflow)
        return parts

    async def tables_for_words(
        self, ctx: Principal, artifact: Artifact, bindings: Sequence[StoredBinding]
    ) -> tuple[str | None, dict[UUID, TableSource]]:
        """The tables `bindings` reach, as the page's owner reads them - and, for what the
        owner no longer can, as `ctx` does - to put a page query into words.

        The first part is why it cannot be confirmed: the owner is gone or can't read a table.
        """
        owner_principal = (
            await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=artifact.owner_user_id
            )
            if artifact.owner_user_id is not None
            else None
        )
        owner = owner_principal
        problem, sources = await self._owner_reads(owner, bindings)
        if owner is not None and owner.user_id != ctx.user_id:
            # An admin confirming for the owner may read a table the owner no longer
            # can; the words are still worth showing beside the refusal.
            _, mine = await self._owner_reads(ctx, bindings)
            sources = {**mine, **sources}
        return problem, sources

    async def _grantees(self, ctx: Principal, artifact: Artifact) -> tuple[list[str], list[str]]:
        """List every grant for consent, using account IDs when the directory is private."""
        grants = await resource_grant_repo.list_for_resource(
            self.db,
            organization_id=artifact.organization_id,
            resource_type=ARTIFACT.key,
            resource_id=artifact.id,
        )
        user_ids = [grant.subject_user_id for grant in grants if grant.subject_user_id]
        if PrincipalService.holds(ctx, Perm.MEMBERS_VIEW):
            emails = await visible_member_emails(self.db, ctx, user_ids=user_ids)
            people = sorted(email for email in emails.values() if email is not None)
        else:
            people = sorted(str(user_id) for user_id in user_ids)
        names = await group_repo.get_names(
            self.db,
            organization_id=artifact.organization_id,
            group_ids=[grant.subject_group_id for grant in grants if grant.subject_group_id],
        )
        return people, sorted(names.values())

    async def confirm_data(
        self,
        ctx: Principal,
        artifact_id: UUID,
        version_id: UUID,
        data: ArtifactConsentCreate,
    ) -> ArtifactDetail:
        """Consent to the page's audience reading the latest version's data.

        By the page's owner, or by a holder of `artifacts:edit` at scope `ALL` for
        them - each as themselves; a grant to edit the page is not enough. The
        consent is recorded under the owner's membership now, so it lapses if they
        leave, and the owner must still read every table the queries reach. Audited
        `artifact.data_consented`, with `for_owner` when an admin gave it. Confirming
        a consent that already holds changes nothing.

        Raises:
            NotFoundError: The artifact is not the caller's to open, or the version is
                not one of its kept versions.
            AuthorizationError: The caller may not confirm its data, or the page's
                owner is no longer an active member or can't read a table it reaches.
            ConcurrentChangeError: The version is no longer the latest, or its page
                queries are not the ones the person was shown.
            BadRequestError: The version reads no data.
        """
        artifact = await self.get(ctx, artifact_id)
        self.held_to_confirming(ctx, artifact)
        # Under the lock a publish takes, so no version lands between this check and the write.
        await artifact_repo.lock(self.db, artifact.id)
        # Again on the locked, fresh row: a switch of owner committed since `get` must not
        # let the old owner record a consent under the new owner's membership.
        self.held_to_confirming(ctx, artifact)
        version = await self.kept(artifact, version_id)
        latest = await artifact_repo.latest_version(self.db, artifact.id)
        if (
            latest is None
            or latest.id != version.id
            or version.query_fingerprint != data.fingerprint
        ):
            raise ConcurrentChangeError(
                message="The page changed since you opened this. Review it again.",
                details={"artifact_id": artifact.id, "version_id": version.id},
            )
        if not version.bindings:
            raise BadRequestError(
                message="This version reads no data, so there is nothing to confirm.",
                details={"artifact_id": artifact.id, "version_id": version.id},
            )
        owner_principal = (
            await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=artifact.owner_user_id
            )
            if artifact.owner_user_id is not None
            else None
        )
        owner = owner_principal
        problem, _ = await self._owner_reads(owner, _bindings_of(version))
        membership = await owner_membership_id(self.db, artifact)
        if problem is not None or owner is None or membership is None:
            raise AuthorizationError(
                message=problem or _OWNER_GONE, details={"artifact_id": artifact.id}
            )
        if consent_holds(version, artifact, membership):
            return await self._detail(ctx, artifact, can_edit=await self._can_edit(ctx, artifact))
        await artifact_repo.update_version(
            self.db,
            version=version,
            update_data={
                "consent_state": ConsentState.CONSENTED.value,
                "consented_at": datetime.now(UTC),
                "consented_by_user_id": ctx.subject_id,
                "consented_by_membership_id": membership,
                "consent_automatic": False,
            },
        )
        await settle_version_request(
            self.db,
            artifact,
            version,
            status=ShareRequestStatus.APPROVED,
            by_user_id=ctx.user_id,
        )
        await _notify_followers(self.db, artifact, version, actor_user_id=ctx.subject_id)
        details: dict[str, object] = {
            "version": version.number,
            "fingerprint": version.query_fingerprint,
            "automatic": False,
        }
        if ctx.subject_id != artifact.owner_user_id:
            details["for_owner"] = str(artifact.owner_user_id)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.data_consented",
            target_type="artifact",
            target_id=str(artifact.id),
            details=details,
        )
        return await self._detail(ctx, artifact, can_edit=await self._can_edit(ctx, artifact))

    async def withdraw_consent(self, ctx: Principal, artifact_id: UUID) -> ArtifactDetail:
        """Stop the page's audience reading its data: void every consent given so far.

        Withdrawing narrows who reads the data, so anyone who may edit the page may,
        as themselves. Every consent on every version is void, not just the latest's -
        the audience keeps the page and gets its bindings `awaiting_consent`, never an
        older version's data - and auto-consent is turned off, so only the owner
        confirming again shares it. Every `edit_data` grant on the page is lowered to
        `edit` too, so a data editor's next republish waits for the owner instead of
        undoing the withdrawal. Audited `artifact.data_withdrawn`.

        Raises:
            NotFoundError: The artifact is not the caller's to change.
            AuthorizationError: The caller is not acting as themselves.
        """
        artifact = await self.get(ctx, artifact_id, perm=Perm.ARTIFACTS_EDIT)
        if not as_themselves(ctx):
            raise AuthorizationError(message=_AS_THEMSELVES, details={"artifact_id": artifact.id})
        await artifact_repo.lock(self.db, artifact.id)
        audience = await artifact_repo.latest_served(self.db, artifact.id)
        auto_consent_was_on = artifact.auto_consent
        artifact = await artifact_repo.update(
            self.db,
            artifact=artifact,
            update_data={"consent_withdrawn_at": datetime.now(UTC), "auto_consent": False},
        )
        artifact = await void_public_data(self.db, ctx, artifact, PublicDataVoid.CONSENT_WITHDRAWN)
        lowered = await resource_grant_repo.lower_edit_data(
            self.db, organization_id=artifact.organization_id, resource_id=artifact.id
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="artifact.data_withdrawn",
            target_type="artifact",
            target_id=str(artifact.id),
            details={
                "audience_version": audience.number if audience is not None else None,
                "auto_consent_was_on": auto_consent_was_on,
                "edit_data_lowered": lowered,
            },
        )
        return await self._detail(ctx, artifact, can_edit=True)

    async def set_auto_consent(
        self, ctx: Principal, artifact_id: UUID, data: ArtifactAutoConsentUpdate
    ) -> ArtifactDetail:
        """Turn "don't ask for consent on republish" on or off.

        On: only the page's owner, as themselves, having confirmed the text that says
        what it does (`confirmed` names its version, :data:`AUTO_CONSENT_WORDING`).
        Off: the owner, or a holder of `artifacts:edit` at scope `ALL`. Audited
        `artifact.auto_consent_changed` with the confirmed text's version.

        Raises:
            NotFoundError: The artifact is not the caller's to open.
            AuthorizationError: The caller may not make this change.
            BadRequestError: Turning it on without confirming the current text.
        """
        artifact = await self.get(ctx, artifact_id)
        # Who the owner is is read on the locked, fresh row, not the one `get` returned.
        await artifact_repo.lock(self.db, artifact.id)
        owner = ctx.user_id is not None and ctx.user_id == artifact.owner_user_id
        if data.enabled and not (owner and as_themselves(ctx)):
            raise AuthorizationError(
                message="Only the page's owner, signed in as themselves, can turn this on.",
                details={"artifact_id": artifact.id},
            )
        if not data.enabled and not (
            owner or PrincipalService.scope_for(ctx, Perm.ARTIFACTS_EDIT) is Scope.ALL
        ):
            raise AuthorizationError(
                message="Only the page's owner or an admin can turn this off.",
                details={"artifact_id": artifact.id},
            )
        if data.enabled and data.confirmed != AUTO_CONSENT_WORDING:
            raise refused_field(
                "confirmed", "Confirm what turning this on does before turning it on."
            )
        if artifact.auto_consent != data.enabled:
            artifact = await artifact_repo.update(
                self.db, artifact=artifact, update_data={"auto_consent": data.enabled}
            )
            await record_audit(
                self.db,
                actor_user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                action="artifact.auto_consent_changed",
                target_type="artifact",
                target_id=str(artifact.id),
                details={
                    "enabled": data.enabled,
                    "wording": AUTO_CONSENT_WORDING if data.enabled else None,
                    "wording_text": AUTO_CONSENT_TEXTS[AUTO_CONSENT_WORDING]
                    if data.enabled
                    else None,
                },
            )
        return await self._detail(ctx, artifact, can_edit=await self._can_edit(ctx, artifact))

    async def change_owner(
        self, ctx: Principal, artifact_id: UUID, data: ArtifactOwnerUpdate
    ) -> ArtifactDetail:
        """Hand the page to another active member of its organization.

        Only its owner, or an Owner or Admin for any page (`artifacts:edit` at scope `ALL`,
        a page without an owner included), each signed in as themselves - not a grant to
        edit it. Immediate: the page's data waits for the new owner's consent, and
        auto-consent goes off. Audited `artifact.owner_changed`; the old and the new
        owner are notified. See :func:`app.services.artifact_ownership.change_owner`.

        Raises:
            NotFoundError: The artifact is not the caller's to open.
            AuthorizationError: The caller may not change its owner.
            BadRequestError: The new owner owns it already, or is not an active member.
        """
        artifact = await self.get(ctx, artifact_id)
        require_may_change_owner(ctx, artifact)
        artifact = await change_owner(self.db, ctx, artifact, new_owner_user_id=data.user_id)
        return await self._detail(ctx, artifact, can_edit=await self._can_edit(ctx, artifact))

    @staticmethod
    def held_to_confirming(ctx: Principal, artifact: Artifact) -> None:
        if not may_confirm(ctx, artifact):
            raise AuthorizationError(
                message=(
                    "Only the page's owner, or an Owner or Admin for them, can confirm its "
                    "data - signed in as themselves."
                ),
                details={"artifact_id": artifact.id},
            )

    async def _can_edit(self, ctx: Principal, artifact: Artifact) -> bool:
        return await _authorized(self.db, ctx, artifact, Perm.ARTIFACTS_EDIT)

    async def kept(self, artifact: Artifact, version_id: UUID) -> ArtifactVersion:
        version = await artifact_repo.get_version(self.db, version_id, artifact_id=artifact.id)
        if version is None:
            raise NotFoundError(
                message="This version of the app is no longer kept",
                details={"artifact_id": artifact.id, "version_id": version_id},
            )
        return version

    async def _owner_reads(
        self, reader: Principal | None, bindings: Sequence[StoredBinding]
    ) -> tuple[str | None, dict[UUID, TableSource]]:
        """Every table the page queries reach, as `reader` reads them, and what they can't.

        Check 1 as the page's owner: `None` when every table is readable, otherwise a
        sentence naming the ones that are not - or saying the owner is gone.
        """
        if reader is None:
            return _OWNER_GONE, {}
        service = VirtualTableService(self.db)
        sources: dict[UUID, TableSource] = {}
        lacking: list[UUID] = []
        tables = [b for b in bindings if isinstance(b, ArtifactBinding)]
        for table_id in sorted({table for b in tables for table in b.reach.tables}):
            try:
                sources[table_id] = await service.table_source(reader, table_id)
            except NotFoundError:
                lacking.append(table_id)
        unviewable = [
            b
            for b in bindings
            if isinstance(b, WorkflowLogBinding) and await workflow_of(self.db, reader, b) is None
        ]
        problems: list[str] = []
        if lacking:
            problems.append(
                f"The page's owner can't access {len(lacking)} of the tables it uses, so its data "
                "can't be shared. Get the owner access to those tables, or publish the page "
                "without them."
            )
        if unviewable:
            problems.append(
                f"The page's owner can't view {len(unviewable)} of the workflows whose log it "
                "reads, so its data can't be shared. Get the owner access to those workflows, "
                "or publish the page without them."
            )
        return (" ".join(problems) or None), sources

    async def view(
        self,
        ctx: Principal,
        artifact_id: UUID,
        *,
        version_id: UUID | None = None,
        data: bool = False,
    ) -> ArtifactView:
        """A signed address for the version the caller is served, or for one named version.

        The page's audience may name only a version :meth:`versions` lists for it, so
        it never opens one waiting for consent.

        With `data`, and only for the version the caller is served, the page is served
        with its bindings' data written into it (`injected`), so it has them on load.
        Without it - a thumbnail, a card, a history preview - the page gets none.

        Raises:
            NotFoundError: The artifact is not the caller's to open, nothing of it is
                available to them yet (`not_available_yet`), or the version asked for
                was pruned or is not one they may open.
        """
        artifact = await self.get(ctx, artifact_id)
        view = await self._served(ctx, artifact)
        if view.version is None:
            raise _not_available_yet(artifact)
        version = view.version
        if version_id is not None and version_id != version.id:
            asked = await artifact_repo.get_version(self.db, version_id, artifact_id=artifact.id)
            if asked is None or not visible_versions(view, [asked]):
                raise NotFoundError(
                    message="This version of the app is no longer kept",
                    details={"artifact_id": str(artifact_id), "version_id": version_id},
                )
            # An older version's bindings say what it read once; only the version a
            # viewer is served reads data, so only its page asks for it.
            return _view(asked, live=False, viewer=ctx)
        live = bool(version.bindings)
        # Only a member is served data: an app admin who belongs to no organization
        # reads through the data route, which refuses them with the reason to show.
        member = (
            live
            and data
            and ctx.user_id is not None
            and await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=ctx.user_id
            )
            is not None
        )
        # Only the page viewer asks for `data`; a card or a thumbnail never gets actions,
        # nor does a caller the start route would refuse. The address carries it, so the
        # served page's script knows it may ask the console to start one.
        offered = (
            await artifact_actions.viewer_actions(self.db, ctx, version)
            if data
            and ctx.user_id is not None
            and as_themselves(ctx)
            and await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=ctx.user_id
            )
            is not None
            else []
        )
        # A page that declares none has nothing to ask for, so its address and its
        # script carry no flag at all.
        shown = _view(
            version,
            live=live,
            viewer=ctx,
            inject=bool(member),
            actions=bool(offered),
            awaiting_consent=live and not view.data,
        )
        for action in offered:
            configured = (artifact.task_destinations or {}).get(str(action.workflow_id))
            if configured:
                destination = ProjectFiling.model_validate(configured)
                try:
                    project = await ProjectService(self.db).get(
                        ctx, destination.project_id, perm=Perm.PROJECTS_USE
                    )
                except AuthorizationError, NotFoundError:
                    continue
                action.destination = destination
                action.project_name = project.name
        shown.actions = offered
        return shown

    async def thumbnail(
        self, ctx: Principal, artifact_id: UUID, *, version_id: UUID | None = None
    ) -> ArtifactThumbnailRead:
        """A cached static preview of a version this caller may open, without live data.

        Access and visible-version checks run before the cache. Snapshot data
        already published in the page is visible; live records and actions are
        never supplied to the renderer or cached across readers.
        """
        from app.services.artifact_render import RenderRequest
        from app.services.artifact_thumbnails import render_thumbnail

        shown = await self.view(ctx, artifact_id, version_id=version_id)
        version = await artifact_repo.get_version(
            self.db, shown.version.id, artifact_id=artifact_id
        )
        if version is None:
            raise NotFoundError(
                message="App version no longer available", details={"artifact_id": str(artifact_id)}
            )
        source = await _load_version(version, missing="App version no longer available")
        document = render(version, source, title="", nonce=shown.nonce, live=bool(version.bindings))
        return await render_thumbnail(
            version.id, RenderRequest(document=document, nonce=shown.nonce, bindings={})
        )

    async def start_action(
        self,
        ctx: Principal,
        artifact_id: UUID,
        version_id: UUID,
        workflow_id: UUID,
        data: ArtifactActionRunCreate,
    ) -> ArtifactActionRunStarted:
        """Start a workflow the version declares, as the caller, from the page.

        `version_id` must be the version the caller is served now - never a kept older
        one, and for the audience never one waiting for consent - and the workflow one it
        declares that the caller may view and run. The run is theirs, not the page's.
        Audited `artifact.action_started` with the run's id, never its input.

        Raises:
            NotFoundError: The artifact is not the caller's to open, `version_id` is not
                the version they are served, or the workflow is not an action they may run.
            AuthorizationError: The caller is not a member acting as themselves.
            RateLimitError: Too many runs started from this page in the last minute.
            WorkflowRunInputInvalidError: The input does not fit the workflow's fields.
            WorkflowAdmissionQuotaError: The caller's or the organization's outstanding
                work is at its ceiling.
        """
        artifact = await self.get(ctx, artifact_id)
        view = await self._served(ctx, artifact)
        if view.version is None or view.version.id != version_id:
            raise NotFoundError(
                message="This version of the app is not the one being served",
                details={"artifact_id": str(artifact_id), "version_id": str(version_id)},
            )
        if data.task_id is not None:
            return await AppTaskService(self.db).submit(
                ctx,
                artifact,
                view.version,
                workflow_id,
                data.input,
                task_id=data.task_id,
                idempotency_key=data.idempotency_key,
            )
        return await artifact_actions.start_action(
            self.db, ctx, artifact, view.version, workflow_id, data.input
        )

    async def start_agent_action(
        self,
        ctx: Principal,
        artifact_id: UUID,
        version_id: UUID,
        agent_id: UUID,
        data: ArtifactActionRunCreate,
    ) -> ArtifactActionRunStarted:
        """Queue a run of an agent the version declares, as the caller, from the page (#3898).

        As :meth:`start_action`, for an agent: its input is a `prompt` and the task's
        `files`, and it answers the run request the page reads the run by.

        Raises:
            NotFoundError: As for :meth:`start_action`, or a task not of this App.
            AuthorizationError: Not a member acting as themselves, a task the caller may
                only read, or one whose conversation another member opened.
            BadRequestError: The input is not a prompt and the task's files.
            RateLimitError: Too many runs started from this page in the last minute.
        """
        artifact = await self.get(ctx, artifact_id)
        view = await self._served(ctx, artifact)
        if view.version is None or view.version.id != version_id:
            raise NotFoundError(
                message="This version of the app is not the one being served",
                details={"artifact_id": str(artifact_id), "version_id": str(version_id)},
            )
        task = (
            await AppTaskService(self.db).for_agent_action(ctx, data.task_id, artifact)
            if data.task_id is not None
            else None
        )
        return await app_agent_actions.start(
            self.db,
            ctx,
            artifact,
            view.version,
            agent_id,
            data.input,
            task=task,
            idempotency_key=data.idempotency_key,
        )

    async def agent_action_run(
        self, ctx: Principal, artifact_id: UUID, request_id: UUID
    ) -> ArtifactActionRun:
        """How an agent run this page queued for the caller stands (#3898).

        Raises:
            NotFoundError: The artifact is not the caller's to open, or the run is not one
                this page queued for them.
        """
        artifact = await self.get(ctx, artifact_id)
        return await app_agent_actions.state(self.db, ctx, artifact, request_id)

    async def action_run(
        self, ctx: Principal, artifact_id: UUID, run_id: UUID
    ) -> ArtifactActionRun:
        """How a run this page started for the caller stands, for the page to show.

        Raises:
            NotFoundError: The artifact is not the caller's to open, or the run is not one
                this page started for them.
        """
        artifact = await self.get(ctx, artifact_id)
        return await artifact_actions.run_state(self.db, ctx, artifact, run_id)

    async def data(
        self, ctx: Principal, artifact_id: UUID, version_id: UUID, *, rows: bool = True
    ) -> ArtifactData:
        """A page version's live data: every binding's page query, read as the page's owner.

        Everyone allowed the data reads the same records, whatever their own access to
        the tables: the owner's, as the member they are now. The owner and the roles
        that read every table (`tables:view` at scope `ALL`) are allowed it always;
        anyone else only while the owner's consent to the version they are served
        holds (:mod:`app.services.artifact_consent`), and otherwise gets every binding
        `unavailable`, `awaiting_consent`.

        A binding is `unavailable` when the owner is no longer an active member
        (`creator_gone`) or cannot read a table its query reaches
        (`creator_lost_access`), when something it reaches changed since it was
        published (`source_changed`, naming what in `changed`), or when the page's
        deadline left no time for it (`timeout`); only a caller who may edit the page
        is told why, but `awaiting_consent` is told to everyone. Only the version the
        caller is served is read; another gets every binding `unavailable` with the
        reason `not_current`, and `current` false - unlike `reason`, told to every
        viewer, so a console showing it moves to the version served now.

        Each binding reads in a savepoint of its own, so a query stopped by its
        `statement_timeout` costs that binding alone and the request still commits.
        The page's deadline is a deadline, never a cancellation: it is checked before
        every query and between bindings.

        With `rows` off no record is loaded: each binding is `unavailable` for the
        reasons the page's own read would find (its owner, access, drift, a query its
        table no longer answers, a timeout), and otherwise `ok` with no records. What an
        editor's strip needs, for a page that was served with its data already: a second
        full read would hold the claim the page's own load takes. It holds a claim of its
        own, and passes the same process gate.

        Raises:
            RateLimitError: `ctx` already has a load in flight, or this process is
                serving as many loads as it may. Refused at once, never queued.
            NotFoundError: The artifact is not the caller's to open, or the version
                is not one of its kept versions that the caller may open.
        """
        async with rate_limit.one_in_flight(
            "artifact_data" if rows else "artifact_data_reasons",
            f"org:{ctx.organization_id}:user:{ctx.subject_id}",
            ttl_seconds=settings.ARTIFACT_DATA_READ_TIMEOUT_SECONDS + 5,
            message=_IN_FLIGHT,
        ):
            gate = _load_gate()
            if gate.locked():
                raise RateLimitError(message=_BUSY, details={"retry_after_seconds": 1})
            async with gate:
                return await self._data(ctx, artifact_id, version_id, rows=rows)

    async def _data(
        self, ctx: Principal, artifact_id: UUID, version_id: UUID, *, rows: bool = True
    ) -> ArtifactData:
        artifact = await self.get(ctx, artifact_id)
        can_edit = await _authorized(self.db, ctx, artifact, Perm.ARTIFACTS_EDIT)
        view = await served(self.db, ctx, artifact, can_edit=can_edit)
        version = await artifact_repo.get_version(self.db, version_id, artifact_id=artifact.id)
        if version is None or not visible_versions(view, [version]):
            raise NotFoundError(
                message="This version of the app is no longer kept",
                details={"artifact_id": str(artifact_id), "version_id": str(version_id)},
            )
        current = view.version is not None and view.version.id == version.id
        return ArtifactData(
            bindings=await self._read_page(
                artifact, version, view, can_edit=can_edit, current=current, rows=rows
            ),
            current=current,
            read_at=datetime.now(UTC),
        )

    async def _read_page(
        self,
        artifact: Artifact,
        version: ArtifactVersion,
        view: Served,
        *,
        can_edit: bool,
        current: bool,
        isolate_failures: bool = False,
        shared: PublicReads | None = None,
        rows: bool = True,
    ) -> dict[str, AnyBindingData]:
        """Every binding of `version` read as the page's owner, shaped for one viewer.

        The one read the data route and a page served with its data share. With
        `isolate_failures` a binding the database failed on is `failed` rather than an
        error, so the page still renders. With `shared`, a public page's reads: a kept one is
        reused, and one that reaches the tables is counted against the page's allowance.
        Without `rows`, only whether each binding could be read (see :meth:`data`).
        """
        deadline = ReadDeadline(
            settings.ARTIFACT_DATA_READ_TIMEOUT_SECONDS,
            settings.ARTIFACT_DATA_STATEMENT_TIMEOUT_MS,
        )
        bindings = sorted(_bindings_of(version), key=lambda item: item.name)
        owner_principal = (
            await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=artifact.owner_user_id
            )
            if bindings and artifact.owner_user_id is not None
            else None
        )
        owner = owner_principal
        reads: dict[str, BindingRows | LogRead | Unavailable] = {}
        for binding in bindings:
            if not current:
                reads[binding.name] = Unavailable("not_current")
            elif owner is None:
                reads[binding.name] = self._unavailable(binding, Unavailable("creator_gone"))
            elif not view.data:
                reads[binding.name] = Unavailable("awaiting_consent")
            else:
                try:
                    if isinstance(binding, WorkflowLogBinding):
                        reads[binding.name] = (
                            Unavailable("public_link")
                            if shared is not None
                            else await self._read_log(owner, binding, deadline, rows=rows)
                        )
                    elif not rows:
                        reads[binding.name] = await self._read_reasons(owner, binding, deadline)
                    elif shared is None:
                        reads[binding.name] = await self._read_binding(owner, binding, deadline)
                    else:
                        reads[binding.name] = await self._read_shared(
                            shared, owner, binding, deadline
                        )
                except DBAPIError as failed:
                    # Never the message: a database error carries its bound parameters,
                    # which are the query's filter values - and an error raised past
                    # here is logged whole by the exception handler.
                    logger.warning(
                        "artifact_data_binding_failed",
                        extra={
                            "binding": binding.name,
                            **_source(binding),
                            "error_type": type(failed).__name__,
                            "sqlstate": getattr(failed.orig, "sqlstate", None),
                        },
                    )
                    # A reasons-only read says `failed` as the page's own load does.
                    if rows and not isolate_failures:
                        raise DatabaseError(
                            message="A binding's data could not be read",
                            details={"binding": binding.name},
                        ) from None
                    reads[binding.name] = self._unavailable(binding, Unavailable("failed"))
        return page_data(
            reads,
            max_bytes=settings.ARTIFACT_DATA_MAX_BYTES,
            can_edit=can_edit,
            logs=_logs(version),
        )

    async def _read_shared(
        self,
        shared: PublicReads,
        owner: Principal,
        binding: ArtifactBinding,
        deadline: ReadDeadline,
    ) -> BindingRows | Unavailable:
        """A public page's binding: its kept read, or one from the tables if the page's
        allowance and this process have room - `busy` otherwise, which is never kept."""
        # Every gate before the cache: the source step holds the owner's access to the
        # tables and the drift check, which a kept read must not outlive.
        source = await self._binding_source(owner, binding, deadline)
        if isinstance(source, Unavailable):
            return source
        kept = shared.lookup(binding.name)
        if kept is not None:
            return kept
        gate = _load_gate()
        if gate.locked() or not await shared.admit():
            return Unavailable("busy")
        # `admit` awaits: the gate may have filled meanwhile, and a full gate refuses.
        if gate.locked():
            return Unavailable("busy")
        async with gate:
            read = await self._read_rows(owner, binding, source, deadline)
        if isinstance(read, BindingRows):
            shared.store(binding.name, read)
        return read

    async def _read_reasons(
        self, owner: Principal, binding: ArtifactBinding, deadline: ReadDeadline
    ) -> BindingRows | Unavailable:
        """A binding as the page's own read finds it, with no records loaded.

        The query still runs, for none of its rows (`max_records=0` measures one and
        loads nothing), so a filter a converted column no longer answers, a statement
        that times out and the access and drift checks come out as they do in the page's
        load.
        """
        source = await self._binding_source(owner, binding, deadline)
        if isinstance(source, Unavailable):
            return source
        return await self._read_rows(owner, binding, source, deadline, max_records=0)

    async def _read_binding(
        self, owner: Principal, binding: ArtifactBinding, deadline: ReadDeadline
    ) -> BindingRows | Unavailable:
        """One binding's page query read as the page's `owner`, or why it reads nothing."""
        source = await self._binding_source(owner, binding, deadline)
        if isinstance(source, Unavailable):
            return source
        return await self._read_rows(owner, binding, source, deadline)

    async def _binding_source(
        self, owner: Principal, binding: ArtifactBinding, deadline: ReadDeadline
    ) -> TableSource | Unavailable:
        """The binding's table as its owner reads it now, or why the binding reads nothing."""
        if deadline.remaining_ms() <= 0:
            return self._unavailable(binding, Unavailable("timeout"))
        service = VirtualTableService(self.db)
        try:
            async with self.db.begin_nested():
                prior = await virtual_table_repo.statement_timeout(self.db)
                source = await page_source(service, owner, binding, deadline=deadline)
                await virtual_table_repo.restore_statement_timeout(self.db, setting=prior)
        except DeadlineReached:
            return self._unavailable(binding, Unavailable("timeout"))
        except DBAPIError as failed:
            if getattr(failed.orig, "sqlstate", None) != _STATEMENT_TIMEOUT:
                raise
            return self._unavailable(binding, Unavailable("timeout"))
        if isinstance(source, Unavailable):
            return self._unavailable(binding, source)
        return source

    async def _read_rows(
        self,
        owner: Principal,
        binding: ArtifactBinding,
        source: TableSource,
        deadline: ReadDeadline,
        *,
        max_records: int | None = None,
    ) -> BindingRows | Unavailable:
        """The rows of a binding whose `source` is known, at most `max_records` of them."""
        if deadline.remaining_ms() <= 0:
            return self._unavailable(binding, Unavailable("timeout"))
        service = VirtualTableService(self.db)
        try:
            async with self.db.begin_nested():
                prior = await virtual_table_repo.statement_timeout(self.db)
                rows = await service.read_bound(
                    owner,
                    table_id=source.id,
                    columns=source.columns,
                    filters=binding.filters,
                    sort=binding.sort,
                    column_ids=list(binding.fields.values()),
                    shape=shape_for(source.columns, binding.fields),
                    max_records=(
                        min(binding.limit, settings.ARTIFACT_DATA_MAX_RECORDS)
                        if max_records is None
                        else max_records
                    ),
                    max_bytes=settings.ARTIFACT_DATA_MAX_BYTES,
                    deadline=deadline,
                )
                # Only on success: a statement stopped by its timeout aborts the
                # savepoint, and rolling that back restores the setting by itself.
                await virtual_table_repo.restore_statement_timeout(self.db, setting=prior)
        except InvalidQueryError:
            # The revisions match, yet the table no longer answers a filter or the sort:
            # a query restored before its columns were converted. One binding, never the page.
            return self._unavailable(binding, Unavailable("source_changed", source.name))
        except DeadlineReached:
            return self._unavailable(binding, Unavailable("timeout"))
        except DBAPIError as failed:
            if getattr(failed.orig, "sqlstate", None) != _STATEMENT_TIMEOUT:
                raise
            return self._unavailable(binding, Unavailable("timeout"))
        return BindingRows(fields=binding.fields, rows=rows)

    async def _read_log(
        self,
        owner: Principal,
        binding: WorkflowLogBinding,
        deadline: ReadDeadline,
        *,
        rows: bool,
    ) -> LogRead | Unavailable:
        """A workflow-log binding read as the page's `owner`, or why it reads nothing.

        The owner's access to the workflow and the step are checked first, on every read.
        Without `rows` nothing is loaded, only whether it could be.
        """
        if deadline.remaining_ms() <= 0:
            return self._unavailable(binding, Unavailable("timeout"))
        try:
            async with self.db.begin_nested():
                prior = await virtual_table_repo.statement_timeout(self.db)
                await deadline.arm(self.db)
                found = await availability(self.db, owner, binding)
                result: LogRead | Unavailable
                if isinstance(found, Gone):
                    result = Unavailable(found.reason, found.changed)
                elif rows:
                    result = await read_log(self.db, owner, binding)
                else:
                    result = LogRead(
                        "lines" if binding.lines is not None else "per_day",
                        [],
                        [],
                        0,
                        [],
                        0,
                        None,
                        None,
                    )
                await virtual_table_repo.restore_statement_timeout(self.db, setting=prior)
        except DeadlineReached:
            return self._unavailable(binding, Unavailable("timeout"))
        except DBAPIError as failed:
            if getattr(failed.orig, "sqlstate", None) != _STATEMENT_TIMEOUT:
                raise
            return self._unavailable(binding, Unavailable("timeout"))
        return self._unavailable(binding, result) if isinstance(result, Unavailable) else result

    @staticmethod
    def _unavailable(binding: StoredBinding, unavailable: Unavailable) -> Unavailable:
        # Never the exception: a database error carries its bound parameters, which
        # are the query's filter values.
        logger.info(
            "artifact_data_binding_unavailable",
            extra={
                "binding": binding.name,
                **_source(binding),
                "reason": unavailable.reason,
            },
        )
        return unavailable

    async def _public(self, public_key: str) -> tuple[Artifact, ArtifactVersion]:
        """The artifact behind a public key and the version its link shows.

        Its pinned version, or the one the page's audience is served - never a version
        waiting for consent, whose page a stranger must not see before members do.

        Raises:
            NotFoundError: No artifact has this key - never made, revoked, rotated,
                expired or archived, which the caller cannot tell apart - or none of
                its versions is available to its audience yet.
        """
        artifact = await artifact_repo.get_by_public_key(self.db, public_key)
        # Archiving clears the key; checked here as well, so an archived page with a
        # key - written by hand, or by a path that forgot - still opens nothing.
        if artifact is not None and (
            artifact.archived_at is not None
            or (
                artifact.public_expires_at is not None
                and artifact.public_expires_at <= datetime.now(UTC)
            )
        ):
            artifact = None
        version = None
        if artifact is not None:
            version = await public_version(self.db, artifact)
        if artifact is None or version is None:
            raise NotFoundError(message="App not found")
        return artifact, version

    async def public_view(
        self, public_key: str, *, password: str | None = None
    ) -> PublicArtifactRead:
        """The version behind a public link, for a caller with no account.

        Behind a password, a caller who gave none learns only that one is needed -
        not the title, not when it was published. Each page shown is one view on
        the link's counter.

        Raises:
            NotFoundError: The link does not open anything.
            AuthorizationError: The password given is not the link's.
        """
        artifact, version = await self._public(public_key)
        if artifact.public_password_hash is not None:
            if password is None:
                return PublicArtifactRead(password_required=True)
            if not await asyncio.to_thread(
                verify_password, password, artifact.public_password_hash
            ):
                raise AuthorizationError(
                    message="That password is not right.", details={"password_required": True}
                )
        org = await organization_repo.get_by_id(self.db, artifact.organization_id)
        if org is None:
            raise NotFoundError(message="App not found")
        interactive = await public_app.resolve(self.db, artifact, version)
        # An interactive page loads the embed next, which records its own view.
        if interactive is None:
            await artifact_repo.count_public_view(self.db, artifact.id, at=datetime.now(UTC))
        return PublicArtifactRead(
            interactive_url=embed_url_for(artifact) if interactive else None,
            show_agenticos_attribution=org.public_agenticos_attribution,
            title=artifact.title,
            published_at=artifact.published_at,
            # A stranger is nobody the data could be read as: the page is served with it
            # written in, or without, and never asks for it.
            view=_view(
                version,
                live=False,
                public_key=public_key,
                inject=await self._public_data_owner(artifact, version) is not None,
                password_hash=artifact.public_password_hash,
                form=artifact_actions.form_of(version.actions) is not None,
            ),
        )

    async def submit_public_form(
        self, public_key: str, submission: PublicFormSubmission
    ) -> WorkflowFormSubmitted:
        """Send a stranger's values from a public page to the form its version declares.

        The public page or the embed document posts them for the page in its frame,
        which cannot reach the network itself. The link must open the page now, behind
        its password if it has one, and still serve the version the visitor was shown;
        the form then decides as its own page would
        (:func:`~app.services.artifact_actions.submit_form`). Nothing of the form - its
        address, its title, its publisher - is told to the page or the visitor beyond
        its thanks.

        Raises:
            NotFoundError: The link opens nothing, serves another version now, or its
                version declares no open form; told alike.
            AuthorizationError: The link has a password and this is not it.
            RateLimitError: The form has taken its allowance for this minute.
            WorkflowRunInputInvalidError: The values do not fit the form's fields.
        """
        artifact, version = await self._public(public_key)
        if artifact.public_password_hash is not None and (
            submission.password is None
            or not await asyncio.to_thread(
                verify_password, submission.password, artifact.public_password_hash
            )
        ):
            raise AuthorizationError(
                message="That password is not right.", details={"password_required": True}
            )
        if version.number != submission.version:
            raise NotFoundError(
                message=artifact_actions.NO_FORM, details={"artifact_id": str(artifact.id)}
            )
        return await artifact_actions.submit_form(
            self.db,
            artifact,
            version,
            WorkflowFormSubmission(values=submission.values, website=submission.website),
        )

    async def embed(self, public_key: str) -> EmbedDocument:
        """The document another site frames for a public link.

        Framed only by the origins the artifact names; with none, by nobody. A link
        behind a password says to open it on its own page, and a link that opens
        nothing says so - both as documents, since what the visitor sees is a frame
        on somebody else's page rather than an API answer.
        """
        nonce = secrets.token_urlsafe(16)
        try:
            artifact, version = await self._public(public_key)
        except NotFoundError:
            return EmbedDocument(
                document=(
                    b"<!doctype html><meta charset=utf-8><title>Not available</title>"
                    b"<p style='font:14px system-ui;padding:1rem'>This page is not available.</p>"
                ),
                policy=embed_security_policy(nonce=nonce, embed_origins=[]),
                available=False,
            )
        origins = list(artifact.embed_origins or [])
        protected = artifact.public_password_hash is not None
        if not protected:
            await artifact_repo.count_public_view(self.db, artifact.id, at=datetime.now(UTC))
        form = not protected and artifact_actions.form_of(version.actions) is not None
        active = await public_app.resolve(self.db, artifact, version)
        frame = (
            None
            if protected
            else _view(
                version,
                live=False,
                public_key=public_key,
                inject=await self._public_data_owner(artifact, version) is not None,
                actions=active is not None,
                form=form,
            )
        )
        document = _embed_document(
            nonce=nonce,
            title=artifact.title,
            frame_url=frame.url if frame else None,
            public_url=public_url_for(artifact) or "",
            form=(
                EmbedForm(
                    page_nonce=frame.nonce,
                    version=version.number,
                    url=f"{settings.API_V1_STR}/public/apps/{public_key}/form",
                )
                if form and frame is not None
                else None
            ),
        )
        if frame and active:
            cfg = _script_json(
                {
                    "n": frame.nonce,
                    "generation": str(active.grant.generation),
                    "label": active.action.choice.label,
                    "name": active.action.choice.name,
                    "workflow": str(active.grant.workflow_id),
                    "fields": active.action.fields,
                    "suffixes": active.grant.suffixes,
                    "maxFiles": active.grant.max_files,
                    "maxMB": active.grant.max_mb,
                    "hours": active.grant.retention_hours,
                }
            )
            script = f'<script nonce="{nonce}">({_VISITOR_BRIDGE})({cfg})</script>'
            document = document.replace(b"</body>", script.encode() + b"</body>")
        return EmbedDocument(
            document=document,
            policy=embed_security_policy(
                nonce=nonce, embed_origins=origins, interactive=active is not None, form=form
            ),
            available=True,
        )

    async def content(self, token: str) -> ServedArtifact:
        """The document behind a signed address, ready to serve, and who may frame it.

        A member's address is framed by the console alone; a public link's also by the
        sites its page names for embedding. A member's address minted for a page's
        data (`inj`) is served with each binding's page query already read in - for
        the viewer it names, as they are served now (:meth:`_injection`). A public
        address is served only while it names the link's key as it is now - a rotated key
        ends it - and gets data only while every gate of :meth:`_public_injection` holds.

        Raises:
            NotFoundError: The token is invalid or expired, its version is gone,
                its artifact was archived since it was minted, or storage no
                longer has the version's bytes, or a public address names a key the
                link no longer has. One answer for all, so the route gives an attacker
                nothing to distinguish.
        """
        payload, version, artifact, data = await self._view_source(token)
        member = payload.get("aud") == "member"
        embeddable = (
            not member and artifact.public_key is not None and artifact.public_password_hash is None
        )
        # A token minted before the nonce existed has none to match replies on,
        # so its page is served as not live.
        nonce = payload.get("n")
        if not isinstance(nonce, str):
            nonce, live = "", False
        else:
            live = payload.get("live") is True
        actions = member and nonce != "" and payload.get("acts") is True
        # Only a stranger's page sends to a form: a member's runs are actions, confirmed.
        form = not member and nonce != "" and artifact_actions.form_of(version.actions) is not None
        if member:
            initial = (
                await self._injection(payload, artifact, version)
                if live and payload.get("inj") is True
                else None
            )
        else:
            initial = await self._public_injection(payload, artifact, version)
            if (
                payload.get("visitor") is True
                and nonce
                and await public_app.resolve(self.db, artifact, version)
            ):
                actions = True
                embeddable = True
        return ServedArtifact(
            document=render(
                version,
                data,
                title=artifact.title,
                nonce=nonce,
                live=live,
                initial=initial,
                actions=actions,
                form=form,
                member=member,
            ),
            embed_origins=([_content_origin()] if actions and not member else [])
            + (list(artifact.embed_origins or []) if embeddable else []),
            file_path=" " + content_address(f"{token}/files/") if b"app-file:" in data else "",
        )

    async def view_file(self, token: str, file_id: UUID, *, cover: bool) -> artifact_files.Download:
        """Only files explicitly referenced by this exact served version are visible."""
        payload, _, app, source = await self._view_source(token)
        if f"app-file:{file_id}".encode() not in source:
            raise NotFoundError(message="App file not found", details={})
        return await artifact_files.read(
            self.db, app, file_id, cover=cover, public=payload.get("aud") != "member"
        )

    async def _view_source(
        self, token: str
    ) -> tuple[dict[str, Any], ArtifactVersion, Artifact, bytes]:
        payload = verify_special_token(token, "artifact_view", audience=("member", "public"))
        version_id = read_uuid_claim(payload, "sub") if payload is not None else None
        found = (
            await artifact_repo.get_version_with_artifact(self.db, version_id)
            if version_id is not None
            else None
        )
        if payload is None or found is None or found[1].archived_at is not None:
            raise NotFoundError(message="App not found")
        version, artifact = found
        member = payload.get("aud") == "member"
        if not member and (
            not self._names_current_key(payload, artifact)
            or (
                artifact.public_expires_at is not None
                and artifact.public_expires_at <= datetime.now(UTC)
            )
        ):
            raise NotFoundError(message="App not found")
        data = await _load_version(version, missing="App not found")
        return payload, version, artifact, data

    @staticmethod
    def _names_current_key(claims: dict[str, Any], artifact: Artifact) -> bool:
        """Whether a public address was minted for the link's key as it is now."""
        named = claims.get("pk")
        return (
            artifact.public_key is not None
            and isinstance(named, str)
            and secrets.compare_digest(named, public_key_digest(artifact.public_key))
        )

    async def _public_data_owner(self, artifact: Artifact, version: ArtifactVersion) -> UUID | None:
        """The owner's membership the public link's data is read under, or `None` when the
        data gate does not hold for `version` now."""
        if not version.bindings:
            return None
        org = await organization_repo.get_by_id(self.db, artifact.organization_id)
        assert org is not None  # the artifact's own organization
        membership = await owner_membership_id(self.db, artifact)
        return membership if public_data_holds(artifact, version, membership, org) else None

    async def _public_injection(
        self, claims: dict[str, Any], artifact: Artifact, version: ArtifactVersion
    ) -> dict[str, AnyBindingData] | None:
        """What a page served to a stranger carries as its data, or `None` for a page with none.

        Only an address minted for it (`inj`) is asked, and every gate is checked afresh
        before anything is read, as no token is trusted past the link it names: the
        link is not expired and its password state is what it was at the mint (a page
        locked since gets nothing, and one that was behind a password was minted after the
        check), the version is still the one the link serves, and the organization's switch,
        the public consent, the members' consent and the owner hold
        (:func:`~app.services.artifact_public_data.public_data_holds`). If one fails, the
        page renders with every binding `unavailable`, and no reason - a stranger is told
        nothing about the tables.

        The owner's reads are shared across visitors for a short while and counted against
        the page's allowance when they reach the tables (:class:`PublicReads`); each
        binding is as an audience member would be told it, without the editor's reasons.
        """
        if claims.get("inj") is not True or not version.bindings:
            return None
        nothing = _nothing(_bindings_of(version))
        minted = claims.get("pw")
        current_digest = password_digest(artifact.public_password_hash)
        expires = artifact.public_expires_at
        if (
            "pw" not in claims
            or (minted is None) != (current_digest is None)
            or (
                current_digest is not None
                and not (isinstance(minted, str) and secrets.compare_digest(minted, current_digest))
            )
        ) or (expires is not None and expires <= datetime.now(UTC)):
            return nothing
        served_now = await public_version(self.db, artifact)
        if served_now is None or served_now.id != version.id:
            return nothing
        membership = await self._public_data_owner(artifact, version)
        if membership is None:
            return nothing
        return await self._read_page(
            artifact,
            version,
            Served(version=version, data=True, latest=False),
            can_edit=False,
            current=True,
            isolate_failures=True,
            shared=PublicReads(artifact.id, version, membership),
        )

    async def _injection(
        self, claims: dict[str, Any], artifact: Artifact, version: ArtifactVersion
    ) -> dict[str, AnyBindingData]:
        """What a page served to a member carries as its data: each binding, as they read it now.

        The token names the viewer, and nothing it says is trusted past that: the member
        is looked up as they are now, must still be allowed the page, and gets data only
        for the version they are served, by the consent rules of :func:`served` - the
        owner and the roles that read every table always, an editor or the audience while
        the owner's consent holds, and otherwise every binding `awaiting_consent`.
        A token for another organization, a viewer no longer a member or a version no
        longer served to them reads nothing. The load counts against the viewer's data
        limit and holds their one load in flight, as the data route does; refused, or
        failed in the database, a binding is `busy` or `failed` and the page still renders.
        Reasons are told only to an editor, as on the data route.
        """
        names = sorted(binding.name for binding in _bindings_of(version))
        user_id = read_uuid_claim(claims, "uid")
        organization_id = read_uuid_claim(claims, "org")
        reader_principal = (
            await PrincipalService(self.db).for_member(
                organization_id=artifact.organization_id, user_id=user_id
            )
            if user_id is not None and organization_id == artifact.organization_id
            else None
        )
        reader = reader_principal
        nothing = _nothing(_bindings_of(version))
        if reader is None:
            return nothing
        try:
            artifact = await self.get(reader, artifact.id)
        except NotFoundError:
            return nothing
        can_edit = await _authorized(self.db, reader, artifact, Perm.ARTIFACTS_EDIT)
        view = await served(self.db, reader, artifact, can_edit=can_edit)
        if view.version is None or view.version.id != version.id:
            return page_data(
                {name: Unavailable("not_current") for name in names},
                max_bytes=settings.ARTIFACT_DATA_MAX_BYTES,
                can_edit=can_edit,
                logs=_logs(version),
            )
        caller = f"org:{reader.organization_id}:user:{reader.subject_id}"
        busy = page_data(
            {name: Unavailable("busy") for name in names},
            max_bytes=settings.ARTIFACT_DATA_MAX_BYTES,
            can_edit=can_edit,
            logs=_logs(version),
        )
        decision = await rate_limit.consume_with_local_floor(
            surface="artifact_data", caller=caller, limit=rate_limit.artifact_data_limit()
        )
        if not decision.allowed:
            return busy
        try:
            async with rate_limit.one_in_flight(
                "artifact_data",
                caller,
                ttl_seconds=settings.ARTIFACT_DATA_READ_TIMEOUT_SECONDS + 5,
                message=_IN_FLIGHT,
            ):
                gate = _load_gate()
                if gate.locked():
                    return busy
                async with gate:
                    return await self._read_page(
                        artifact,
                        version,
                        view,
                        can_edit=can_edit,
                        current=True,
                        isolate_failures=True,
                    )
        except RateLimitError:
            return busy
