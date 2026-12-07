"""Dropbox sync connector: one or more folders of one Dropbox account, read through the Dropbox HTTP API.

**The credential's reach is the source's reach.** The source signs in as a Dropbox
app (`DropboxAppSecret`) with the refresh token one account granted it. An app
created with *App folder* access sees only its own folder, which is `/` to it; a
*Full Dropbox* app sees the whole account, including every shared folder mounted in
it. The access type is fixed when the app is created, so nothing a source's editor
types widens it - the setup documentation is where that decision is made
(`docs/howto/configure-sync-sources.md#dropbox-setup`).

**The change signal is a cursor per folder.** `remote_version` stores one
`files/list_folder` cursor for each configured folder. The next run asks Dropbox what
changed since each one and, when the answer is nothing for all of them, the sync stops
before listing or downloading a thing. A cursor is taken before the listing, so a
change made while the listing runs reaches the next run rather than falling between
the two. A cursor Dropbox no longer honours, or one whose folder was renamed or
deleted, is a change: the folders are listed again, and a file whose revision is
unchanged is not downloaded again.

**Files are identified by Dropbox's id**, which survives a rename and a move, so a
renamed file is the same document under a new name. Its revision is the content hash
Dropbox reports (never `rev`, which a parent folder's rename changes).

**Dropbox Paper is read as Markdown.** Paper documents are not downloadable; they are
exported. Every other cloud-only file (Google Docs, Office files that open only in
the browser) is listed under its own name and fails on its own, so an earlier
document at its id is never removed, and the failure names the file on the sync log.

**Two hosts, and the access token goes to both.** `api.dropboxapi.com` answers
metadata calls and issues tokens, `content.dropboxapi.com` serves bytes. Neither is
typed by a source's editor, so there is no address for a tenant to aim inside the
deployment's network and no `PinnedAsyncClient` is needed. Redirects are not followed.

**A source reads one space: Personal or Team space.** Personal (the default, and every
source configured before the choice existed) reads the authorizing account's own
Dropbox exactly as described above. Team space reads the team's shared root: each
`files/*` request carries `Dropbox-API-Path-Root` naming the account's root namespace,
read from `users/get_current_account` once per sync, so team folders and any loose
files sit at the top. The member's own folder is listed there too, under their name
(`root_info.home_path`), and Team space does not read it: Personal does. It is left out
whatever it is named, and a configured folder in it is refused. Only when Dropbox names
no own folder is nothing left out. Personal space accepts the own folder's name too: a
folder Dropbox does not have as typed (`/Dawid W/Handbook`) is retried in the home
without it (`/Handbook`), after one account lookup per sync that may fail quietly; the
path as typed always wins. Nothing else changes: paths are typed from
that root, files keep their ids (and so their documents), and the reach is still the
member's - a folder they cannot open is not read. Cursors are bound
to the header they were issued under, so a team version names its root
(`dropbox-team/1 <root> <cursor> ...`) and is never continued under another one. A
team-linked admin app, which would read the whole team, is not supported.
"""

import json
import logging
import re
import time
import unicodedata
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import datetime
from functools import partial
from pathlib import Path, PurePosixPath
from typing import ClassVar, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.core.config import settings
from app.core.exceptions import AppException, BadRequestError, ExternalServiceError
from app.core.secret_kinds import DropboxAppSecret, SecretKind, StorableSecret
from app.services.dropbox_oauth import (
    AccessToken,
    DropboxOAuth,
    DropboxTokenRefused,
    DropboxUnavailable,
)
from app.services.rag.connectors import (
    BaseSyncConnector,
    ConfigRefusal,
    ConnectionCheck,
    ConnectorConfig,
    RemoteFile,
    RemoteListing,
    SourceChangedDuringSync,
    SourceCredentialRefused,
    WithdrawnFile,
)
from app.services.rag.connectors._http import (
    Retry,
    retry_after_seconds,
    with_retries,
    write_capped,
)

logger = logging.getLogger(__name__)

API = "https://api.dropboxapi.com/2"
CONTENT = "https://content.dropboxapi.com/2"
DEFAULT_INCLUDE = ("*.pdf", "*.docx", "*.md", "*.txt", "*.paper")
MAX_FOLDERS = 20
MAX_PATTERNS = 100
_VERSION_PREFIX = "dropbox/1"
_TEAM_PREFIX = "dropbox-team/1"
# Namespace ids are digits (the `ns:<digits>` path form); they go into a header and a version.
_NAMESPACE = r"^\d{1,20}$"
_TIMEOUT = httpx.Timeout(30.0)
_ATTEMPTS = 4
_MAX_RETRY_AFTER = 300.0
_TRANSIENT = frozenset({429, 500, 502, 503, 504})
# A token is renewed this many seconds before Dropbox would stop accepting it.
_TOKEN_MARGIN = 300.0
_PAGE_SIZE = 2000  # `list_folder` accepts 1..2000
_MIB = 1024 * 1024
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_TAG = re.compile(r"^[a-z_]{1,64}$")
_SCOPE = re.compile(r"^[a-z_.]{1,64}$")
_CURSOR = re.compile(r"^[A-Za-z0-9_-]{1,8192}$")
_ID = re.compile(r"^id:[A-Za-z0-9_-]{1,128}$")


def _lines(values: list[str]) -> list[str]:
    """What a list field holds: stripped, blanks dropped."""
    return [stripped for value in values if (stripped := value.strip())]


class DropboxConfig(BaseModel):
    """Which folders a Dropbox source reads, and which files in them.

    The credential is not here - it is a `DropboxAppSecret` the source names in
    `secret_id`. `folders` is the one required field: defaulting it to `/` would
    silently mean the whole account.
    """

    folders: list[str] = Field(
        title="Folders",
        description=(
            "One folder per line, starting with /, e.g. /Handbook. Type paths as they appear "
            "in Dropbox: in Personal space that may start with your own folder's name "
            "(/Your Name/Handbook). / is the whole space - or, for an app with App folder "
            "access, the app's own folder. In Team space, / is the top of your team's shared "
            "folders (e.g. /Marketing), and your own Dropbox folder is not part of it."
        ),
        json_schema_extra={"x-textarea": True},
    )
    space: Literal["personal", "team"] = Field(
        default="personal",
        title="Space",
        description=(
            "Personal reads your own Dropbox, including the files at its top, by the paths "
            "Dropbox shows, with or without your own folder's name. Team space reads your "
            "team's shared folders and any files at the team's top, and leaves out your own "
            "Dropbox folder. A source sees only what the authorizing account can open."
        ),
        json_schema_extra={"x-enum-labels": {"personal": "Personal", "team": "Team space"}},
    )
    include_subfolders: bool = Field(
        default=True,
        title="Include subfolders",
        description="Also read the folders inside each folder, at any depth.",
    )
    include: list[str] = Field(
        default_factory=lambda: list(DEFAULT_INCLUDE),
        title="Include patterns",
        description=(
            "One pattern per line. A pattern without / matches a file's name at any depth "
            "(*.pdf); one with / matches its path below the folder (Policies/**/*.md). "
            "Case is ignored."
        ),
        json_schema_extra={"x-textarea": True},
    )
    exclude: list[str] = Field(
        default_factory=list,
        title="Exclude patterns",
        description=(
            "One pattern per line, the same syntax. A file matching one is not read; "
            "a folder matching one is not entered."
        ),
        json_schema_extra={"x-textarea": True},
    )

    @field_validator("folders")
    @classmethod
    def _folders(cls, value: list[str]) -> list[str]:
        """Each folder as a Dropbox path, `/` becoming `""` (the root), a trailing `/` dropped."""
        entries = _lines(value)
        if not entries:
            raise ValueError("Name at least one folder, e.g. /Handbook.")
        if len(entries) > MAX_FOLDERS:
            raise ValueError(
                f"A source reads at most {MAX_FOLDERS} folders. Split them over several sources."
            )
        folders: list[str] = []
        for entry in entries:
            if entry.lower().startswith(("id:", "ns:")):
                raise ValueError(
                    "Name folders by path. Dropbox ids and namespaces (id:, ns:) are not "
                    "supported here."
                )
            if not entry.startswith("/"):
                raise ValueError(
                    f"Each folder is a path starting with /, e.g. /Handbook. This one is not: {entry}"
                )
            if _CONTROL.search(entry):
                raise ValueError("A folder path may not contain control characters.")
            if len(entry) > 1000:
                raise ValueError("A folder path may be at most 1000 characters.")
            path = entry.removesuffix("/")
            if path and any(segment in ("", ".", "..") for segment in path[1:].split("/")):
                raise ValueError(f"A folder path may not contain empty, . or .. segments: {entry}")
            if any(path.lower() == earlier.lower() for earlier in folders):
                raise ValueError(f"{entry} is listed twice. Dropbox paths ignore case.")
            folders.append(path)
        return folders

    @field_validator("include", "exclude")
    @classmethod
    def _patterns(cls, value: list[str]) -> list[str]:
        """Glob patterns, outer `/` dropped; refused when they cannot be matched against."""
        entries = _lines(value)
        if len(entries) > MAX_PATTERNS:
            raise ValueError(f"A list may hold at most {MAX_PATTERNS} patterns.")
        patterns: list[str] = []
        for entry in entries:
            if _CONTROL.search(entry):
                raise ValueError("A pattern may not contain control characters.")
            if entry.startswith(("!", "#")):
                raise ValueError(
                    "A pattern cannot start with ! or #. List what to leave out under "
                    "Exclude patterns."
                )
            pattern = entry.strip("/")
            if not pattern:
                continue
            if ".." in pattern.split("/"):
                raise ValueError("A pattern may not contain .. segments.")
            if len(pattern) > 200:
                raise ValueError("A pattern may be at most 200 characters.")
            patterns.append(pattern)
        return patterns

    @field_validator("include")
    @classmethod
    def _include_something(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("Include at least one pattern, e.g. *.pdf.")
        return value


class _ExportInfo(BaseModel):
    export_options: list[str] = []


class _SharingInfo(BaseModel):
    no_access: bool = False


class _Entry(BaseModel):
    """A file or folder in a listing - the fields of each this connector reads."""

    tag: str = Field(alias=".tag")
    name: str = ""
    id: str | None = None
    size: int | None = None
    server_modified: datetime | None = None
    content_hash: str | None = None
    is_downloadable: bool = True
    export_info: _ExportInfo | None = None
    symlink_info: dict[str, object] | None = None
    sharing_info: _SharingInfo | None = None


class _Page(BaseModel):
    entries: list[_Entry] = []
    cursor: str
    has_more: bool = False


class _Cursor(BaseModel):
    cursor: str


class _RootInfo(BaseModel):
    """Where the account's namespaces are. Its `.tag` is not read: updated teams report `user`."""

    root_namespace_id: str = Field(pattern=_NAMESPACE)
    home_namespace_id: str = Field(pattern=_NAMESPACE)
    home_path: str | None = None


class _Account(BaseModel):
    root_info: _RootInfo


class _Rejected(ExternalServiceError):
    """Dropbox answered HTTP 400. The body is never read into the message: it can quote the cursor."""


class _RootChanged(SourceChangedDuringSync):
    """Dropbox answered 422 `invalid_root`: the root this sync read is no longer the account's."""


class _Conflict(ExternalServiceError):
    """Dropbox answered HTTP 409: a named condition, as the `error` tags it carries."""

    def __init__(self, what: str, tags: tuple[str, ...]) -> None:
        super().__init__(message=f"Dropbox could not complete the request for {what}.")
        self.tags = tags


def _dropbox_id(value: str | None) -> str:
    if value is None or not _ID.fullmatch(value):
        raise ExternalServiceError(
            message="Dropbox answered an id this connector does not recognise, so it was not used."
        )
    return value


def _cursor(value: str) -> str:
    if not _CURSOR.fullmatch(value):
        raise ExternalServiceError(
            message="Dropbox answered a cursor this connector does not recognise, so it was not used."
        )
    return value


def _version_head(root: str | None) -> list[str]:
    return [_VERSION_PREFIX] if root is None else [_TEAM_PREFIX, root]


def _parse_version(previous: str, count: int, root: str | None) -> list[str] | None:
    """The cursors in a stored version, or `None` when it is not one this connector wrote.

    `root` is the team root this run reads, `None` for the personal space. Anything
    else - another format, the wrong number of folders, the other space, another root -
    counts as no previous run, and is never sent to Dropbox: a cursor continued under
    another path root is not one Dropbox issued for it.
    """
    head = _version_head(root)
    parts = previous.split(" ")
    if len(parts) != count + len(head) or parts[: len(head)] != head:
        return None
    cursors = parts[len(head) :]
    return cursors if all(_CURSOR.fullmatch(cursor) for cursor in cursors) else None


def _json(response: httpx.Response) -> dict[str, object]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _tags(response: httpx.Response) -> tuple[str, ...]:
    """The `error` tag of an answer and the tag nested under it, each only if it is a plain tag."""
    error = _json(response).get("error")
    if not isinstance(error, dict):
        return ()
    tag = error.get(".tag")
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        return ()
    nested = error.get(tag)
    inner = nested.get(".tag") if isinstance(nested, dict) else None
    return (tag, inner) if isinstance(inner, str) and _TAG.fullmatch(inner) else (tag,)


def _retry_wait(response: httpx.Response) -> float | None:
    """How long Dropbox asked to wait: the header, else the body's `retry_after`, capped."""
    wait = retry_after_seconds(response.headers.get("retry-after"), cap=_MAX_RETRY_AFTER)
    if wait is not None:
        return wait
    error = _json(response).get("error")
    body = error.get("retry_after") if isinstance(error, dict) else None
    return min(float(body), _MAX_RETRY_AFTER) if isinstance(body, int) and body >= 0 else None


def _folder_refusal(exc: _Conflict, folder: str, space: str) -> BadRequestError | None:
    """The named refusal for a configured folder Dropbox cannot list, or `None`."""
    shown = folder or "/"
    if exc.tags == ("path", "not_found") and space == "team":
        # A team folder the member cannot open is not listed at all: Dropbox answers it
        # as missing, so the sentence names both.
        return BadRequestError(
            message=(
                f"There is no folder {shown} among your team's shared folders, or the Dropbox "
                "account this source reads cannot open it. Name a team folder from the top, "
                "e.g. /Marketing; your own Dropbox folder is read by Personal space."
            )
        )
    if exc.tags == ("path", "not_found"):
        return BadRequestError(
            message=(
                f"There is no folder {shown} in this Dropbox, or the app cannot see it. Type the "
                "path as it appears in Dropbox, with your own folder's name if it shows one. An "
                "app with App folder access sees only its own folder, as /."
            )
        )
    if exc.tags == ("path", "not_folder"):
        return BadRequestError(message=f"{shown} is a file, not a folder.")
    return None


def _glob(pattern: str, relative: str, name: str) -> bool:
    """A pattern with no `/` is matched on the name at any depth, one with `/` on the relative path."""
    return PurePosixPath(relative if "/" in pattern else name).full_match(
        pattern, case_sensitive=False
    )


class _Dropbox:
    """One sync's Dropbox session: the app's access token, retries, and which hosts get what.

    Every request is retried on a 429, a 5xx or a transport error, `_ATTEMPTS` times in
    all, honouring `Retry-After`. A refusal (400, 401, 403) is not retried, except an
    expired access token, which is renewed once.
    """

    def __init__(
        self,
        credential: DropboxAppSecret,
        client: httpx.AsyncClient,
        oauth: DropboxOAuth,
        backoff: float,
    ) -> None:
        self._credential = credential
        self._client = client
        self._oauth = oauth
        self._backoff = backoff
        self._token: str | None = None
        self._token_expires_at = 0.0
        # The team root every `files/*` request is read under; `None` reads the home.
        self.path_root: str | None = None
        self.account: _Account | None = None
        # Set once a lookup failed, so a sync asks Dropbox for the account at most once.
        self.account_unknown = False

    async def aclose(self) -> None:
        await self._client.aclose()
        await self._oauth.aclose()

    async def list_folder(self, target: str, *, limit: int) -> _Page:
        return await self._rpc(
            "files/list_folder",
            {
                "path": target,
                "recursive": False,
                "include_deleted": False,
                "limit": limit,
            },
            _Page,
            what="a folder's files",
        )

    async def list_continue(self, cursor: str, *, what: str) -> _Page:
        return await self._rpc("files/list_folder/continue", {"cursor": cursor}, _Page, what=what)

    async def latest_cursor(self, folder: str, *, recursive: bool) -> str:
        answer = await self._rpc(
            "files/list_folder/get_latest_cursor",
            {"path": folder, "recursive": recursive, "include_deleted": True},
            _Cursor,
            what="a folder's change feed",
        )
        return _cursor(answer.cursor)

    async def current_account(self) -> _Account:
        """The account's namespaces. Never sent under a path root: it is not a file call."""
        return await self._rpc(
            "users/get_current_account", None, _Account, what="the Dropbox account"
        )

    async def download(
        self, endpoint: str, arg: dict[str, str], dest: Path, *, what: str, limit: int
    ) -> None:
        """Stream a file, or its export, to `dest`, refusing more than `limit` bytes."""
        await self._send(f"{CONTENT}/{endpoint}", what=what, arg=arg, dest=dest, limit=limit)

    async def _rpc[M: BaseModel](
        self, endpoint: str, body: dict[str, object] | None, model: type[M], *, what: str
    ) -> M:
        """POST `body` (none at all when `None`) and read the answer as `model`."""
        response = await self._send(f"{API}/{endpoint}", what=what, body=body)
        try:
            return model.model_validate_json(response.content)
        except ValidationError:
            # Neither the body nor the validation error is quoted: both are Dropbox's.
            raise ExternalServiceError(
                message=f"Dropbox answered {what} with something this connector could not read."
            ) from None

    async def _send(
        self,
        url: str,
        *,
        what: str,
        body: dict[str, object] | None = None,
        arg: dict[str, str] | None = None,
        dest: Path | None = None,
        limit: int = 0,
    ) -> httpx.Response:
        """POST `url` and answer the 200, mapping every other answer to a refusal."""
        attempt = partial(self._once, url, body=body, arg=arg, dest=dest, limit=limit, what=what)
        response = await self._retrying(attempt, what=what)
        if response.status_code == 401 and _tags(response) == ("expired_access_token",):
            self._token = None
            response = await self._retrying(attempt, what=what)
        if response.status_code != 200:
            self._refuse(response, what=what)
        return response

    async def _once(
        self,
        url: str,
        *,
        body: dict[str, object] | None,
        arg: dict[str, str] | None,
        dest: Path | None,
        limit: int,
        what: str,
    ) -> httpx.Response | Retry:
        headers = {"Authorization": f"Bearer {await self._bearer()}"}
        if self.path_root is not None and url.startswith((f"{API}/files/", f"{CONTENT}/files/")):
            # Every file call, the first and each continue, carries the same root: a
            # cursor issued under one is `reset` under another.
            headers["Dropbox-API-Path-Root"] = json.dumps({".tag": "root", "root": self.path_root})
        if arg is not None:
            headers["Dropbox-API-Arg"] = json.dumps(arg)
        async with self._client.stream("POST", url, headers=headers, json=body) as response:
            if response.status_code == 200 and dest is not None:
                await write_capped(response, dest, what=what, limit=limit)
                return response
            await response.aread()
            if response.status_code in _TRANSIENT or (
                response.status_code == 409 and _tags(response) == ("retry_error",)
            ):
                return Retry(_retry_wait(response))
            return response

    def _refuse(self, response: httpx.Response, *, what: str) -> None:
        """Raise the refusal for a non-200 answer.

        Raises:
            _Rejected: HTTP 400.
            SourceCredentialRefused: HTTP 401, the credential is not accepted.
            BadRequestError: HTTP 403.
            _Conflict: HTTP 409, with the tags Dropbox named.
            _RootChanged: HTTP 422 `invalid_root`.
            ExternalServiceError: any other status.
        """
        status = response.status_code
        tags = _tags(response)
        if status == 409:
            raise _Conflict(what, tags)
        # Dropbox's own text stays out of the message; the request id is what its
        # support asks for.
        logger.warning(
            "Dropbox answered HTTP %d for %s (%s, request %s)",
            status,
            what,
            "/".join(tags) or "no tag",
            response.headers.get("x-dropbox-request-id"),
        )
        if status == 400:
            raise _Rejected(
                message=f"Dropbox did not accept the request for {what} (HTTP 400).",
                details={"status": status},
            )
        if status == 401:
            tag = tags[0] if tags else "HTTP 401"
            if tag == "invalid_access_token":
                raise SourceCredentialRefused(
                    "Dropbox no longer accepts this source's Dropbox app credential "
                    "(invalid_access_token). Authorize the app again from the Vault."
                )
            if tag == "missing_scope":
                error = _json(response).get("error")
                scope = error.get("required_scope") if isinstance(error, dict) else None
                missing = (
                    f"the {scope} permission"
                    if isinstance(scope, str) and _SCOPE.fullmatch(scope)
                    else "a permission"
                )
                raise SourceCredentialRefused(
                    f"The Dropbox app is missing {missing}. Add it on the app's Permissions "
                    "tab, submit, then authorize the app again from the Vault."
                )
            raise SourceCredentialRefused(f"Dropbox refused this source's credential ({tag}).")
        if status == 403:
            raise BadRequestError(
                message=f"Dropbox denied access to {what} ({tags[0] if tags else 'HTTP 403'})."
            )
        if status == 422 and tags[:1] == ("invalid_root",):
            # The body names the account's namespaces and home path; none of it is repeated.
            raise _RootChanged(
                message=(
                    "The Dropbox account's team space changed while this source was read. "
                    "The next sync reads it again."
                ),
                details={"status": status},
            )
        raise ExternalServiceError(
            message=f"Dropbox answered HTTP {status} when {what}.", details={"status": status}
        )

    async def _retrying[T](self, attempt: Callable[[], Awaitable[T | Retry]], *, what: str) -> T:
        return await with_retries(
            attempt, attempts=_ATTEMPTS, backoff=self._backoff, service="Dropbox", what=what
        )

    async def _bearer(self) -> str:
        """The app's access token, minted on first use and renewed shortly before it expires.

        Raises:
            SourceCredentialRefused: Dropbox refused the app or its refresh token.
            ExternalServiceError: Dropbox stayed unavailable.
        """
        if self._token is not None and time.monotonic() < self._token_expires_at:
            return self._token
        credential = self._credential

        async def attempt() -> AccessToken | Retry:
            try:
                return await self._oauth.refresh(
                    credential.app_key, credential.app_secret, credential.refresh_token
                )
            except DropboxUnavailable as exc:
                wait = None if exc.retry_after is None else min(exc.retry_after, _MAX_RETRY_AFTER)
                return Retry(wait)

        try:
            token = await self._retrying(attempt, what="signing in to Dropbox")
        except DropboxTokenRefused as exc:
            raise _sign_in_refusal(exc.code) from None
        self._token = token.value.get_secret_value()
        self._token_expires_at = time.monotonic() + max(token.expires_in - _TOKEN_MARGIN, 0.0)
        return self._token


def _showable(path: str | None) -> str | None:
    """`path` when it can sit in one of our sentences as it is, else `None`.

    Format characters (bidi overrides, zero-width marks) would let a name rewrite how
    the sentence around it reads, as control characters would.
    """
    if (
        path
        and path.startswith("/")
        and len(path) <= 1000
        and not _CONTROL.search(path)
        and not any(unicodedata.category(c) == "Cf" for c in path)
    ):
        return path
    return None


def _own_folder(info: _RootInfo) -> str | None:
    """The member's own folder as the team space lists it, which Team space leaves out.

    Left out whatever it is named: whether the name can be *shown* (`_showable`)
    only decides whether a refusal repeats it. `None` when the account has no
    separate team space (Team reads what Personal reads) or Dropbox names no own
    folder, in which case nothing is left out.
    """
    if info.root_namespace_id == info.home_namespace_id:
        return None
    home = info.home_path
    return home if home and home.startswith("/") else None


def _key(path: str) -> str:
    """A path as Dropbox compares names: one Unicode form, case folded (ß is ss)."""
    return unicodedata.normalize("NFC", path).casefold()


def _inside(path: str, folder: str) -> bool:
    """Whether `path` is `folder` or below it, compared as Dropbox compares names."""
    return _key(path) == _key(folder) or _key(path).startswith(f"{_key(folder)}/")


def _below(path: str, folder: str) -> str | None:
    """`path` relative to `folder`, as a comparison key, when it is strictly below it."""
    inner, outer = _key(path), _key(folder)
    return inner[len(outer) + 1 :] if inner.startswith(f"{outer}/") else None


def _refuse_own_folders(folders: list[str], own: str | None) -> None:
    """Refuse a Team space folder that is the member's own folder or inside it.

    Raises:
        BadRequestError: one is; the message says Personal space reads the same path.
    """
    if own is None:
        return
    for folder in folders:
        if not _inside(folder, own):
            continue
        named = folder if _showable(folder) is not None else "This folder"
        raise BadRequestError(
            message=(
                f"{named} is your own Dropbox folder or inside it, which Team space leaves "
                "out. Read it with a Personal space source, using the same path."
            )
        )


def _sign_in_refusal(code: str) -> SourceCredentialRefused:
    if code == "invalid_grant":
        return SourceCredentialRefused(
            "Dropbox no longer accepts the refresh token in this source's Dropbox app credential "
            "(invalid_grant). It stops working when the account disconnects the app or the "
            "credential is revoked. Authorize the app again from the Vault."
        )
    if code == "invalid_client":
        return SourceCredentialRefused(
            "Dropbox refused the app key or the app secret (invalid_client). Check both in the "
            "Vault against the app's Settings tab in the Dropbox App Console."
        )
    return SourceCredentialRefused(f"Dropbox refused the app's credentials ({code}).")


class DropboxConnector(BaseSyncConnector):
    """Reads folders of one Dropbox account into a collection.

    One instance serves one sync: it holds the Dropbox session - and the app's access
    token - between `remote_version`, `list_files` and the downloads, and `aclose`
    ends it. What `list_files` learns about each file's kind (a Paper document to
    export, a cloud-only file to refuse) is kept for `_fetch`.
    """

    CONNECTOR_TYPE: ClassVar[str] = "dropbox"
    DISPLAY_NAME: ClassVar[str] = "Dropbox"
    SECRET_KIND: ClassVar[SecretKind] = SecretKind.DROPBOX_APP
    CONFIG_MODEL: ClassVar[type[BaseModel]] = DropboxConfig
    # Seconds before the first retry of a transient failure, doubling after.
    RETRY_BACKOFF: ClassVar[float] = 1.0

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        """`transport` replaces the network for a test."""
        self._transport = transport
        self._session_: _Dropbox | None = None
        self._exports: dict[str, str] = {}
        self._cloud_only: set[str] = set()

    async def validate_config(self, config: ConnectorConfig) -> ConfigRefusal | None:
        """The required field, then every field's shape. Nothing is asked of Dropbox."""
        refusal = await super().validate_config(config)
        if refusal is not None:
            return refusal
        try:
            DropboxConfig.model_validate(config)
        except ValidationError as exc:
            error = exc.errors(include_url=False, include_input=False)[0]
            field = str(error["loc"][0]) if error["loc"] else None
            return ConfigRefusal(
                message=str(error["msg"]).removeprefix("Value error, "), field=field
            )
        return None

    async def _root(self, session: _Dropbox, parsed: DropboxConfig) -> str | None:
        """The team root this sync reads under, or `None` for the personal space.

        The personal space asks Dropbox nothing. The team space asks for the account's
        root once per session and roots every later file request in it.

        Raises:
            SourceCredentialRefused: the credential lacks `account_info.read`.
            BadRequestError: a Team space folder is the member's own folder or in it.
        """
        if parsed.space == "personal":
            # Set on every call, not once: a session that read the team space must
            # never root a personal request.
            session.path_root = None
            return None
        if session.account is None:
            session.account = await session.current_account()
        session.path_root = session.account.root_info.root_namespace_id
        _refuse_own_folders(parsed.folders, self._own(session, parsed))
        return session.path_root

    @staticmethod
    def _own(session: _Dropbox, parsed: DropboxConfig) -> str | None:
        """The own folder this Team space source leaves out; `None` for Personal."""
        if parsed.space == "personal" or session.account is None:
            return None
        return _own_folder(session.account.root_info)

    async def remote_version(
        self, config: ConnectorConfig, credential: StorableSecret | None, previous: str | None
    ) -> str:
        """`dropbox/1 <cursor> ...`: one change-feed cursor per folder, as this run began.

        In the team space it is `dropbox-team/1 <root> <cursor> ...`, the root being the
        namespace the cursors were issued under; a version of the other space or of
        another root is no previous run.

        `previous` is answered back unchanged when no folder has anything new, which is
        what lets the sync stop early; the fresh cursor each quiet check returns is
        discarded, because it differs on every call and storing it would make every run
        look changed. Otherwise the answer is fresh cursors, taken *before* the listing.

        Raises:
            BadRequestError: a configured folder does not exist, or is a file.
        """
        parsed = DropboxConfig.model_validate(config)
        session = self._session(credential)
        root = await self._root(session, parsed)
        if (
            previous is not None
            and (cursors := _parse_version(previous, len(parsed.folders), root)) is not None
            and not await self._changed(session, cursors)
        ):
            return previous
        latest: list[str] = []
        for folder in parsed.folders:
            latest.append(
                await self._at_folder(
                    session,
                    folder,
                    parsed.space,
                    partial(session.latest_cursor, recursive=parsed.include_subfolders),
                )
            )
        return " ".join([*_version_head(root), *latest])

    async def _changed(self, session: _Dropbox, cursors: list[str]) -> bool:
        """Whether any folder reports a change since its cursor.

        A cursor Dropbox no longer honours (a reset, a malformed one) and a folder that
        was renamed or deleted are changes: listing again is how the run finds out.
        Throttling and failures propagate, so a throttled check does not force a relist.
        """
        for cursor in cursors:
            try:
                while True:
                    page = await session.list_continue(cursor, what="a folder's changes")
                    if page.entries:
                        return True
                    if not page.has_more:
                        break
                    cursor = page.cursor
            except _Rejected:
                return True
            except _Conflict as exc:
                if exc.tags[:1] in (("reset",), ("path",)):
                    return True
                raise
        return False

    async def list_files(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> RemoteListing:
        """Every file the patterns select in the folders, and below them unless told not to.

        Folders are walked one at a time, each by its id once past the configured one.
        Complete unless a folder below a configured one could not be listed: that
        folder's files are not in the answer, and removing their documents because of
        one refusal would empty part of the collection. A configured folder failing
        raises, since there is nothing to list.

        Configured folders that overlap (/A and /A/B) walk the shared subtree twice, and a
        path pattern applies relative to whichever configured folder lists the file first.
        A team root that changed mid-walk ends the listing: every later folder would
        fail the same way.

        Team space leaves out the member's own folder: it is skipped where the walk
        meets it (only from `/`, since a configured folder in it is refused), so it is
        never queued and nothing below it is reached by id either.
        """
        parsed = DropboxConfig.model_validate(config)
        session = self._session(credential)
        await self._root(session, parsed)
        own = self._own(session, parsed)
        files: list[RemoteFile] = []
        problems: list[str] = []
        seen: set[str] = set()
        for folder in parsed.folders:
            # The own folder's path below this configured folder, as a `_key`, if it is there.
            skip = None if own is None else _below(own, folder)
            # (what to list, the path below the configured folder, whether it is the configured one)
            queue: deque[tuple[str, str, bool]] = deque([(folder, "", True)])
            while queue:
                target, relative, configured = queue.popleft()
                try:
                    first = await self._first_page(
                        session, target, folder, configured, parsed.space
                    )
                    async for entry in self._entries(session, first):
                        self._take(entry, relative, parsed, queue, files, seen, skip)
                except SourceCredentialRefused, SourceChangedDuringSync:
                    raise
                except AppException as exc:
                    if configured:
                        raise
                    problems.append(f"The folder {relative} could not be listed: {exc.message}")
        return RemoteListing(files=files, complete=not problems, problems=problems)

    async def _first_page(
        self,
        session: _Dropbox,
        target: str,
        folder: str,
        configured: bool,
        space: str,
        *,
        limit: int = _PAGE_SIZE,
    ) -> _Page:
        """The first page of a folder, a missing configured one named as the refusal it is."""
        if not configured:
            return await session.list_folder(target, limit=limit)
        return await self._at_folder(
            session, folder, space, partial(session.list_folder, limit=limit)
        )

    async def _at_folder[T](
        self, session: _Dropbox, folder: str, space: str, call: Callable[[str], Awaitable[T]]
    ) -> T:
        """`call` on a configured folder, as typed first, then as Personal space reads it.

        On a team account the member's own folder shows in Dropbox as `/Dawid W`, while
        Personal space reads it as `/`. Only when Dropbox has no folder at the path as
        typed is the account asked where the own folder is, and the path retried
        without that name. The path as typed always wins, and a folder still missing
        is named as typed.

        Raises:
            BadRequestError: the folder does not exist, or is a file.
        """
        try:
            return await call(folder)
        except _Conflict as exc:
            failed = exc
        # Never for `/`: it cannot be under the own folder (and an App folder app's own
        # folder is missing until something is put in it).
        if space == "personal" and folder and failed.tags == ("path", "not_found"):
            home = await self._in_home(session, folder)
            if home is not None:
                try:
                    return await call(home)
                except _Conflict as exc:
                    failed = exc
        refusal = _folder_refusal(failed, folder, space)
        if refusal is None:
            raise failed
        raise refusal

    async def _in_home(self, session: _Dropbox, folder: str) -> str | None:
        """`folder` typed with the own folder's name, as a path in the home; else `None`.

        Asks Dropbox for the account once per session. A lookup that fails for any
        reason - the credential lacks `account_info.read`, Dropbox is down - leaves the
        folder as typed: this is a convenience, and its failure must not refuse or flag
        a credential that reads the folders themselves.
        """
        if session.account is None and not session.account_unknown:
            try:
                session.account = await session.current_account()
            except AppException:
                session.account_unknown = True
                logger.info("Could not look up the Dropbox account; folder paths stay as typed")
        own = None if session.account is None else _own_folder(session.account.root_info)
        # One name at the top, as the own folder is listed in the team space.
        if own is None or "/" in own[1:] or not _inside(folder, own):
            return None
        return "/".join(["", *folder.split("/")[2:]]) if folder.count("/") > 1 else ""

    async def _entries(self, session: _Dropbox, first: _Page) -> AsyncGenerator[_Entry]:
        page = first
        while True:
            for entry in page.entries:
                yield entry
            if not page.has_more:
                return
            page = await session.list_continue(_cursor(page.cursor), what="a folder's files")

    def _take(
        self,
        entry: _Entry,
        relative: str,
        parsed: DropboxConfig,
        queue: deque[tuple[str, str, bool]],
        files: list[RemoteFile],
        seen: set[str],
        skip: str | None,
    ) -> None:
        """Queue a folder, or add a file the patterns select, to what the listing answers.

        `skip` is a folder path (a `_key`, below the configured folder) never entered.
        """
        path = f"{relative}/{entry.name}".lstrip("/")
        if entry.tag == "folder":
            if skip is not None and _key(path) == skip:
                return
            # A folder the account cannot open would fail to list on every run, and
            # that would keep the listing incomplete, so nothing would ever be removed.
            if entry.sharing_info is not None and entry.sharing_info.no_access:
                return
            if parsed.include_subfolders and not any(
                _glob(pattern, path, entry.name) for pattern in parsed.exclude
            ):
                queue.append((_dropbox_id(entry.id), path, False))
            return
        if entry.tag != "file" or entry.symlink_info is not None:
            return
        if not any(_glob(pattern, path, entry.name) for pattern in parsed.include) or any(
            _glob(pattern, path, entry.name) for pattern in parsed.exclude
        ):
            return
        file_id = _dropbox_id(entry.id)
        if file_id in seen:
            return
        seen.add(file_id)
        name, revision = entry.name, None
        if entry.is_downloadable:
            if entry.content_hash:
                suffix = PurePosixPath(name).suffix.lower()
                revision = f"content:{suffix}:{entry.content_hash}"
        elif (
            name.lower().endswith(".paper")
            and entry.export_info is not None
            and "markdown" in entry.export_info.export_options
        ):
            # The extension is ours: Dropbox names the export `.markdown`.
            name = f"{name[: -len('.paper')]}.md"
            self._exports[file_id] = "markdown"
            if entry.content_hash:
                revision = f"export:markdown:{entry.content_hash}"
        else:
            self._cloud_only.add(file_id)
        files.append(
            RemoteFile(
                id=file_id,
                name=name,
                # The size of a Paper document's stub is not its export's.
                size=None if file_id in self._exports else entry.size,
                modified_at=entry.server_modified,
                source_path=f"dropbox://{file_id}",
                revision=revision,
            )
        )

    async def _fetch(
        self,
        file: RemoteFile,
        dest_path: Path,
        config: ConnectorConfig,
        credential: StorableSecret | None,
    ) -> None:
        """Download one file, or export one Paper document as Markdown, to the path the base chose."""
        if file.id in self._cloud_only:
            raise self._cloud_document(file.name)
        session = self._session(credential)
        # A Paper export in a team folder needs the root; downloads carry it too.
        await self._root(session, DropboxConfig.model_validate(config))
        limit = settings.MAX_UPLOAD_SIZE_MB * _MIB
        if file.size is not None and file.size > limit:
            raise BadRequestError(
                message=(
                    f"{file.name} is {file.size // _MIB} MB, and a synced file may be at most "
                    f"{settings.MAX_UPLOAD_SIZE_MB} MB."
                ),
                details={"size_bytes": file.size, "limit_bytes": limit},
            )
        export = file.id in self._exports
        endpoint, arg = (
            ("files/export", {"path": file.id, "export_format": self._exports[file.id]})
            if export
            else ("files/download", {"path": file.id})
        )
        try:
            await session.download(endpoint, arg, dest_path, what=file.name, limit=limit)
        except _Conflict as exc:
            if exc.tags == ("path", "not_found"):
                raise WithdrawnFile(
                    f"{file.name} was deleted from Dropbox before it was read."
                ) from None
            if exc.tags == ("unsupported_file",):
                raise self._cloud_document(file.name) from None
            if export and exc.tags[:1] in (("non_exportable",), ("invalid_export_format",)):
                raise BadRequestError(
                    message=f"Dropbox would not export {file.name} as Markdown ({exc.tags[0]})."
                ) from None
            raise

    @staticmethod
    def _cloud_document(name: str) -> BadRequestError:
        return BadRequestError(
            message=(
                f"{name} is a Dropbox cloud document that opens only in the browser, and a "
                "Dropbox source reads only Dropbox Paper documents among those. Leave it out "
                "with an exclude pattern, or keep a downloadable copy in Dropbox."
            )
        )

    async def check(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> ConnectionCheck:
        """Sign in, then ask for the first entry of each folder, as a sync would.

        The first refusal is the finding, so the person sees why before saving rather
        than in a sync log.
        """
        parsed = DropboxConfig.model_validate(config)
        try:
            session = self._session(credential)
            await self._root(session, parsed)
            for folder in parsed.folders:
                await self._first_page(session, folder, folder, True, parsed.space, limit=1)
        except AppException as exc:
            return ConnectionCheck(ok=False, findings=[exc.message])
        return ConnectionCheck(ok=True)

    async def aclose(self) -> None:
        """End the Dropbox session. Safe to call twice, and before one was opened."""
        session, self._session_ = self._session_, None
        if session is not None:
            await session.aclose()

    def _session(self, credential: StorableSecret | None) -> _Dropbox:
        """This sync's Dropbox session, opened with the source's own credential.

        Raises:
            BadRequestError: the source names no credential, or one that is not a
                Dropbox app.
        """
        if credential is None:
            raise BadRequestError(
                message=(
                    "This Dropbox source has no credential. Add a Dropbox app to the Vault and "
                    "choose it as the source's credential."
                )
            )
        if not isinstance(credential, DropboxAppSecret):
            raise BadRequestError(
                message=(
                    "A Dropbox source needs a Dropbox app credential. Add one in the Vault and "
                    "choose it for this source."
                )
            )
        if self._session_ is None:
            client = httpx.AsyncClient(
                timeout=_TIMEOUT, follow_redirects=False, transport=self._transport
            )
            self._session_ = _Dropbox(
                credential, client, DropboxOAuth(self._transport), self.RETRY_BACKOFF
            )
        return self._session_
