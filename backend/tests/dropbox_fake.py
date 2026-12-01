"""A fake Dropbox account, answering below the HTTP client.

`DropboxAccount` holds an in-memory tree and an `httpx.MockTransport` handler for the
calls the Dropbox connector and `DropboxOAuth` make: the token endpoint, `list_folder`
with its `continue` and `get_latest_cursor`, `download` and `export`. The shapes are
the ones the live probes returned (tokens and hashes synthetic). Every request is
recorded as made, so a test can assert which host got what. Failures are queued per
endpoint, which is how a test decides what Dropbox answers next.

Change cursors follow what was observed: a cursor is a position in the account's change
log for one folder, recursive or not (a non-recursive one does not see a subfolder's
changes), and every `continue` answers a different cursor, even when nothing changed.
A Paper document's editor text reaches `export` at once, but its metadata - and so the
change log - moves only when `save_paper` is called.

**The account's namespaces.** By default the account's root namespace is its home
namespace (a personal account, or a team without a separate team space), so every
existing test is a personal account. `team_space()` turns it into a team member's
account as the probes on a Business team found it (factbase 6.12): the home tree
becomes the member's own folder, listed inside a team root that also holds team
folders and, with `add(..., parent="team-root")`, loose files (none existed on the
probed team; Dropbox lists a root's files with its folders).
`users/get_current_account` answers the `root_info`, and the `Dropbox-API-Path-Root`
header on `files/*` picks the view: absent, the home; `root` with the account's root
id, the team root; any other root id, 422 `invalid_root`. Ids resolve the same under
either view. Cursors are bound to the view they were issued under (continued under
the other, 409 `reset`). A folder the member cannot open (`hidden`) is not listed and
its path is `path/not_found`, as observed. A Paper document in a team folder exports
only with the header: 6.12 recorded the 409 without a tag, so the tag here (`other`)
is not Dropbox's. A folder listed with `sharing_info.no_access: true` (`no_access`)
was never observed live; its `path/not_found` on listing is an assumption, there only
so the connector's skip of such a folder is tested. No header may reach the token
endpoint, `users/*` or the revoke endpoint.
"""

import base64
import hashlib
import json
from dataclasses import dataclass, field
from urllib.parse import parse_qs

import httpx

from app.services.dropbox_oauth import SCOPES

APP_KEY = "abcdefghij12345"
APP_SECRET = "app-secret-value-123"
REFRESH_TOKEN = "refresh-token-value-0123456789-0123456789-0123456789-0123456789-abcd"
ACCOUNT_ID = "dbid:AAH4f99T0taONIb-OurWxbNQ6ywGRopQngc12345"


def access_token(number: int) -> str:
    """An access token shaped like Dropbox's: `sl.` and 1501 characters in all."""
    return f"sl.{number:04d}".ljust(1501, "x")


def throttled(retry_after: int | None = 5, *, header: bool = True) -> httpx.Response:
    """A 429 in the documented shape, `Retry-After` in the header or only in the body."""
    headers = {"retry-after": str(retry_after)} if header and retry_after is not None else {}
    body = {
        "error_summary": "too_many_requests/..",
        "error": {"reason": {".tag": "too_many_requests"}, "retry_after": retry_after},
    }
    return httpx.Response(429, json=body, headers=headers)


def server_error(status: int = 503) -> httpx.Response:
    return httpx.Response(status, text="Error in call to API function")


def conflict(*tags: str) -> httpx.Response:
    """A 409 whose `error` is `tags[0]`, with `tags[1]` nested under it when there is one."""
    error: dict[str, object] = {".tag": tags[0]}
    if len(tags) > 1:
        error[tags[0]] = {".tag": tags[1]}
    return httpx.Response(409, json={"error_summary": "/".join(tags) + "/..", "error": error})


def reset() -> httpx.Response:
    return conflict("reset")


def plain_text_400() -> httpx.Response:
    return httpx.Response(
        400,
        text='Error in call to API function "files/list_folder/continue": Invalid "cursor" parameter',
    )


def expired_access_token() -> httpx.Response:
    return httpx.Response(401, json={"error": {".tag": "expired_access_token"}})


def invalid_access_token() -> httpx.Response:
    return httpx.Response(
        401,
        json={
            "error_summary": "invalid_access_token/..",
            "error": {".tag": "invalid_access_token"},
        },
    )


HOME_NAMESPACE = "3170150001"
TEAM_ROOT_NAMESPACE = "3170150999"
# The member's own folder, as the team root lists it; inside the fake it is the "root" node.
HOME_FOLDER_ID = "id:memberhomefolder"


def invalid_root(account: DropboxAccount) -> httpx.Response:
    """The 422 a `root` header naming another root gets: the account's current `RootInfo`."""
    info = account.root_info()
    return httpx.Response(
        422,
        json={
            "error_summary": f"invalid_root/{info['.tag']}/..",
            "error": {".tag": "invalid_root", "invalid_root": info},
        },
    )


def missing_scope(scope: str = "files.content.read") -> httpx.Response:
    return httpx.Response(401, json={"error": {".tag": "missing_scope", "required_scope": scope}})


def invalid_grant() -> httpx.Response:
    return httpx.Response(
        400,
        json={"error": "invalid_grant", "error_description": "refresh token is invalid or revoked"},
    )


def invalid_client() -> httpx.Response:
    return httpx.Response(
        400,
        json={
            "error": "invalid_client: Invalid client_id or client_secret",
            "error_description": "Invalid client_id or client_secret",
        },
    )


@dataclass
class Node:
    id: str
    name: str
    parent: str | None
    content: bytes | None = None  # a folder has none
    editor_text: str | None = None  # a Paper document's text before it is saved
    paper: bool = False
    cloud_only: bool = False
    # The member's access was removed: Dropbox neither lists it nor resolves its path.
    hidden: bool = False
    # Listed with `sharing_info.no_access` (never observed live; the connector skips it).
    no_access: bool = False
    team_folder: bool = False
    export_options: list[str] = field(default_factory=list)
    symlink: bool = False
    revision: int = 1

    @property
    def is_folder(self) -> bool:
        return self.content is None and not self.paper and not self.cloud_only

    @property
    def downloadable(self) -> bool:
        return not self.paper and not self.cloud_only


@dataclass
class Change:
    sequence: int
    node_id: str
    parent: str | None
    deleted: bool = False


@dataclass
class DropboxAccount:
    """One account, its tree, and a record of every request made to any host."""

    nodes: dict[str, Node] = field(default_factory=lambda: {"root": Node("root", "", None)})
    changes: list[Change] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)
    queued: dict[str, list[httpx.Response | Exception]] = field(default_factory=dict)
    app_key: str = APP_KEY
    app_secret: str = APP_SECRET
    refresh_token: str = REFRESH_TOKEN
    token_expires_in: int = 14400
    tokens_issued: int = 0
    valid_tokens: set[str] = field(default_factory=set)
    expired_tokens: set[str] = field(default_factory=set)
    page_size: int = 2000
    cursors_issued: int = 0
    sequence: int = 0
    lineage_revoked: bool = False
    other_refresh_tokens: set[str] = field(default_factory=set)
    # An authorization code Dropbox issued, and the PKCE challenge it was bound to.
    authorization_codes: dict[str, str] = field(default_factory=dict)
    account_id: str = ACCOUNT_ID
    refresh_tokens_issued: int = 0
    home_namespace_id: str = HOME_NAMESPACE
    root_namespace_id: str = HOME_NAMESPACE
    home_path: str | None = None
    # What every access token of this account may do; `users/get_current_account`
    # needs `account_info.read`.
    granted_scopes: tuple[str, ...] = SCOPES

    def team_space(self, member_folder: str = "Dawid W") -> None:
        """Make this a team member whose team root differs from their home (6.12, P2/P3)."""
        self.root_namespace_id = TEAM_ROOT_NAMESPACE
        self.home_path = f"/{member_folder}"
        self.nodes["team-root"] = Node("team-root", "", None)
        home = self.nodes["root"]
        home.name = member_folder
        home.parent = "team-root"

    def rename_member_folder(self, name: str) -> None:
        """The member's own folder under another name, as the team root lists it."""
        self.nodes["root"].name = name
        self.home_path = f"/{name}"

    def add_team_folder(
        self, item_id: str, name: str, *, hidden: bool = False, no_access: bool = False
    ) -> Node:
        return self.add(
            item_id, name, parent="team-root", team_folder=True, hidden=hidden, no_access=no_access
        )

    def root_info(self) -> dict[str, object]:
        if self.root_namespace_id == self.home_namespace_id:
            return {
                ".tag": "user",
                "root_namespace_id": self.root_namespace_id,
                "home_namespace_id": self.home_namespace_id,
            }
        return {
            ".tag": "team",
            "root_namespace_id": self.root_namespace_id,
            "home_namespace_id": self.home_namespace_id,
            "home_path": self.home_path,
        }

    # -- the tree ---------------------------------------------------------------

    def _log(self, node: Node, *, deleted: bool = False) -> None:
        self.sequence += 1
        self.changes.append(Change(self.sequence, node.id, node.parent, deleted))

    def add(
        self,
        item_id: str,
        name: str,
        *,
        parent: str = "root",
        content: bytes | None = None,
        **kwargs: object,
    ) -> Node:
        node = Node(f"id:{item_id}", name, None if item_id == "root" else self._id(parent), content)
        for key, value in kwargs.items():
            setattr(node, key, value)
        self.nodes[node.id] = node
        self._log(node)
        return node

    def add_paper(self, item_id: str, name: str, text: str, *, parent: str = "root") -> Node:
        node = self.add(
            item_id,
            name,
            parent=parent,
            content=text.encode(),
            paper=True,
            export_options=["html", "markdown"],
        )
        node.editor_text = text
        return node

    def node(self, item_id: str) -> Node:
        return self.nodes[self._id(item_id)]

    @staticmethod
    def _id(item_id: str) -> str:
        if item_id in ("root", "team-root", HOME_FOLDER_ID):
            return "root" if item_id == HOME_FOLDER_ID else item_id
        return item_id if item_id.startswith("id:") else f"id:{item_id}"

    @staticmethod
    def _public_id(node: Node) -> str:
        return HOME_FOLDER_ID if node.id == "root" else node.id

    def _by_id(self, item_id: str) -> Node | None:
        node = self.nodes.get(self._id(item_id))
        return None if node is None or node.hidden else node

    def _in_team_folder(self, node: Node) -> bool:
        """Whether `node` sits in the team root outside the member's own folder."""
        current: Node | None = node
        while current is not None:
            if current.id == "root":
                return False
            if current.parent == "team-root":
                return True
            current = self.nodes.get(current.parent or "")
        return False

    def edit(self, item_id: str, content: bytes) -> None:
        node = self.node(item_id)
        node.content = content
        node.revision += 1
        self._log(node)

    def edit_paper(self, item_id: str, text: str) -> None:
        """The editor changed the text: `export` sees it now, the metadata does not."""
        self.node(item_id).editor_text = text

    def save_paper(self, item_id: str) -> None:
        node = self.node(item_id)
        assert node.editor_text is not None
        node.content = node.editor_text.encode()
        node.revision += 1
        self._log(node)

    def rename(self, item_id: str, name: str) -> None:
        node = self.node(item_id)
        self._log(node, deleted=True)
        node.name = name
        self._log(node)
        if node.is_folder:
            for child in self.nodes.values():
                if child.parent == node.id:
                    child.revision += 1

    def delete(self, item_id: str) -> None:
        node = self.node(item_id)
        self._log(node, deleted=True)
        del self.nodes[node.id]

    def queue(self, endpoint: str, *answers: httpx.Response | Exception) -> None:
        """Answer the next requests to `endpoint` (e.g. `files/download`) with these."""
        self.queued.setdefault(endpoint, []).extend(answers)

    def expire_tokens(self) -> None:
        self.expired_tokens |= self.valid_tokens
        self.valid_tokens.clear()

    # -- what is sent -----------------------------------------------------------

    def content_hash(self, node: Node) -> str:
        return hashlib.sha256(node.content or b"").hexdigest()

    def _sharing(self, node: Node) -> dict[str, object] | None:
        """`sharing_info` as a team member's entries carry it; none on a personal account."""
        if "team-root" not in self.nodes:
            return None
        if not node.is_folder:
            return {"read_only": False, "parent_shared_folder_id": self.root_namespace_id}
        info: dict[str, object] = {
            "no_access": node.no_access,
            "parent_shared_folder_id": self.root_namespace_id,
            "read_only": False,
            "traverse_only": False,
        }
        if node.team_folder:
            info["shared_folder_id"] = "9" + hashlib.sha256(node.id.encode()).hexdigest()[:9]
        return info

    def _metadata(self, node: Node) -> dict[str, object]:
        sharing = self._sharing(node)
        if node.is_folder:
            folder: dict[str, object] = {
                ".tag": "folder",
                "name": node.name,
                "id": self._public_id(node),
                "path_lower": "/x",
            }
            if sharing is not None:
                folder["sharing_info"] = sharing
            return folder
        entry: dict[str, object] = {
            ".tag": "file",
            "name": node.name,
            "id": node.id,
            "path_lower": f"/{node.name.lower()}",
            "client_modified": "2026-11-27T10:00:00Z",
            "server_modified": "2026-11-27T10:00:00Z",
            "rev": f"016613f9a2bb{node.revision:018d}",
            "size": 200 if node.paper else len(node.content or b""),
            "is_downloadable": node.downloadable,
            "content_hash": self.content_hash(node),
        }
        if node.paper or node.cloud_only:
            entry["export_info"] = {
                "export_as": "html" if node.paper else "docx",
                "export_options": node.export_options,
            }
        if node.symlink:
            entry["symlink_info"] = {"target": "/elsewhere"}
        if sharing is not None:
            entry["sharing_info"] = sharing
        return entry

    def _resolve(self, path: str, view: str) -> Node | None:
        """A path from the view's top (`root`, the home, or `team-root`), or an id under any view."""
        if path.startswith("id:"):
            return self._by_id(path)
        current = self.nodes[view]
        for part in [segment for segment in path.split("/") if segment]:
            matches = [
                child
                for child in self.nodes.values()
                if child.parent == current.id
                and not child.hidden
                and child.name.lower() == part.lower()
            ]
            if not matches:
                return None
            current = matches[0]
        return current

    def _children(self, folder: Node, *, recursive: bool) -> list[Node]:
        direct = [n for n in self.nodes.values() if n.parent == folder.id and not n.hidden]
        if not recursive:
            return direct
        return direct + [
            d for n in direct if n.is_folder for d in self._children(n, recursive=True)
        ]

    def _under(self, folder: Node, node_id: str, parent: str | None, *, recursive: bool) -> bool:
        if parent == folder.id:
            return True
        if not recursive:
            return False
        ancestor = self.nodes.get(parent or "")
        while ancestor is not None:
            if ancestor.id == folder.id:
                return True
            ancestor = self.nodes.get(ancestor.parent or "")
        return False

    def _cursor(self, folder: Node, recursive: bool, position: int, rooted: bool) -> str:
        """A position in the change log, bound to the view (`rooted`: the header was sent).

        It names the folder as it was called when issued.
        """
        self.cursors_issued += 1
        raw = json.dumps([folder.id, folder.name, recursive, position, self.cursors_issued, rooted])
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    def _read_cursor(self, cursor: str) -> tuple[Node | None, bool, int, bool] | None:
        """The folder, whether it is recursive, the position and the view; `None` if malformed.

        A folder renamed since the cursor was issued is gone for it, as Dropbox answers
        for a path that no longer exists.
        """
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
            folder_id, name, recursive, position, _, rooted = json.loads(raw)
        except ValueError:
            return None
        folder = self.nodes.get(folder_id)
        return (folder if folder and folder.name == name else None), recursive, position, rooted

    # -- the transport ----------------------------------------------------------

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        endpoint = path.removeprefix("/2/").removeprefix("/")
        queue = self.queued.get(endpoint)
        if queue:
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return self._stamped(answer)
        return self._stamped(self._answer(request, endpoint))

    @staticmethod
    def _stamped(response: httpx.Response) -> httpx.Response:
        response.headers["x-dropbox-request-id"] = "req-0123456789abcdef"
        return response

    def _view(self, request: httpx.Request) -> tuple[str, bool] | httpx.Response:
        """The node a `files/*` request's paths start at and whether it sent the header.

        The header itself is checked first, so a malformed one fails the test rather
        than reading the home.
        """
        header = request.headers.get("dropbox-api-path-root")
        if header is None:
            return "root", False
        root = json.loads(header)
        if root == {".tag": "home"}:
            return "root", True
        assert root.get(".tag") == "root", f"the fake has no path root {root}"
        if root["root"] != self.root_namespace_id:
            return invalid_root(self)
        return ("team-root" if "team-root" in self.nodes else "root"), True

    def _answer(self, request: httpx.Request, endpoint: str) -> httpx.Response:
        host = request.url.host
        if not endpoint.startswith("files/"):
            assert "dropbox-api-path-root" not in request.headers, f"a path root on {endpoint}"
        if endpoint == "oauth2/token":
            return self._token(request)
        header = request.headers.get("authorization", "")
        token = header.removeprefix("Bearer ")
        if token not in self.valid_tokens:
            return (
                expired_access_token() if token in self.expired_tokens else invalid_access_token()
            )
        if endpoint == "auth/token/revoke":
            # Ends the lineage the access token came from; the body is `null`.
            self.valid_tokens.discard(token)
            self.lineage_revoked = True
            return httpx.Response(200, content=b"null")
        if endpoint == "users/get_current_account":
            return self._current_account(request)
        view = self._view(request)
        if isinstance(view, httpx.Response):
            return view
        if host == "content.dropboxapi.com":
            return self._content(request, endpoint, rooted=view[1])
        body = json.loads(request.content)
        if endpoint == "files/list_folder":
            return self._list_folder(body, *view)
        if endpoint == "files/list_folder/continue":
            return self._continue(body, rooted=view[1])
        if endpoint == "files/list_folder/get_latest_cursor":
            return self._latest_cursor(body, *view)
        raise AssertionError(f"the fake has no {endpoint}")

    def _current_account(self, request: httpx.Request) -> httpx.Response:
        assert request.content in (b"", b"null"), "get_current_account takes no arguments"
        if "account_info.read" not in self.granted_scopes:
            return missing_scope("account_info.read")
        return httpx.Response(
            200,
            json={
                "account_id": self.account_id,
                "name": {"display_name": "Member"},
                "email": "member@example.com",
                "account_type": {".tag": "business"},
                "root_info": self.root_info(),
            },
        )

    def issue_code(self, code: str, challenge: str) -> None:
        """Dropbox redirected a browser with `code`, bound to this PKCE challenge."""
        self.authorization_codes[code] = challenge

    def _exchange(self, form: dict[str, list[str]]) -> httpx.Response:
        if form["client_id"] != [self.app_key] or form["client_secret"] != [self.app_secret]:
            return invalid_client()
        challenge = self.authorization_codes.pop(form["code"][0], None)
        digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
        if challenge != base64.urlsafe_b64encode(digest).rstrip(b"=").decode():
            return invalid_grant()
        self.refresh_tokens_issued += 1
        refresh = f"issued-refresh-{self.refresh_tokens_issued}-" + "x" * 40
        self.other_refresh_tokens.add(refresh)
        self.tokens_issued += 1
        token = access_token(self.tokens_issued)
        self.valid_tokens.add(token)
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": "bearer",
                "expires_in": self.token_expires_in,
                "refresh_token": refresh,
                "scope": " ".join(SCOPES),
                "uid": "1234567890",
                "account_id": self.account_id,
            },
        )

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        if form["grant_type"] == ["authorization_code"]:
            return self._exchange(form)
        if form["grant_type"] != ["refresh_token"] or form["client_id"] != [self.app_key]:
            return invalid_client()
        if form["client_secret"] != [self.app_secret]:
            return invalid_client()
        known = {self.refresh_token, *self.other_refresh_tokens}
        if form["refresh_token"][0] not in known or (
            self.lineage_revoked and form["refresh_token"] == [self.refresh_token]
        ):
            return invalid_grant()
        self.tokens_issued += 1
        token = access_token(self.tokens_issued)
        self.valid_tokens.add(token)
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": "bearer",
                "expires_in": self.token_expires_in,
            },
        )

    def _folder(self, path: str, view: str) -> tuple[Node | None, httpx.Response | None]:
        node = self._resolve(path, view)
        if node is None:
            return None, conflict("path", "not_found")
        if not node.is_folder:
            return None, conflict("path", "not_folder")
        return node, None

    def _page(
        self,
        nodes: list[Node],
        offset: int,
        folder: Node,
        recursive: bool,
        rooted: bool,
        size: int | None = None,
    ) -> dict[str, object]:
        size = size or self.page_size
        chunk = nodes[offset : offset + size]
        more = offset + size < len(nodes)
        return {
            "entries": [self._metadata(n) for n in chunk],
            "cursor": self._paging_cursor(folder, recursive, offset + len(chunk), rooted),
            "has_more": more,
        }

    def _paging_cursor(self, folder: Node, recursive: bool, offset: int, rooted: bool) -> str:
        self.cursors_issued += 1
        raw = f"page|{folder.id}|{int(recursive)}|{offset}|{self.cursors_issued}|{int(rooted)}"
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    def _list_folder(self, body: dict[str, object], view: str, rooted: bool) -> httpx.Response:
        limit = body.get("limit", 2000)
        if not isinstance(limit, int) or not 1 <= limit <= 2000:
            return httpx.Response(400, text="Limit must be less than equal to 2000")
        assert body.get("include_deleted") is False
        folder, refusal = self._folder(str(body["path"]), view)
        if refusal is not None:
            return refusal
        assert folder is not None
        if folder.no_access:
            return conflict("path", "not_found")
        recursive = bool(body.get("recursive"))
        nodes = self._children(folder, recursive=recursive)
        return httpx.Response(
            200,
            json=self._page(nodes, 0, folder, recursive, rooted, min(self.page_size, limit)),
        )

    def _continue(self, body: dict[str, object], *, rooted: bool) -> httpx.Response:
        cursor = str(body["cursor"])
        raw = ""
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        except ValueError:
            return plain_text_400()
        if raw.startswith("page|"):
            _, folder_id, recursive, offset, _, issued_rooted = raw.split("|")
            if (issued_rooted == "1") != rooted:
                return reset()
            folder = self.nodes.get(folder_id)
            if folder is None:
                return conflict("path", "not_found")
            nodes = self._children(folder, recursive=recursive == "1")
            return httpx.Response(
                200, json=self._page(nodes, int(offset), folder, recursive == "1", rooted)
            )
        read = self._read_cursor(cursor)
        if read is None:
            return plain_text_400()
        folder, recursive, position, issued_rooted = read
        if issued_rooted != rooted:
            return reset()
        if folder is None:
            return conflict("path", "not_found")
        entries = []
        for change in self.changes:
            if change.sequence <= position or not self._under(
                folder, change.node_id, change.parent, recursive=recursive
            ):
                continue
            node = self.nodes.get(change.node_id)
            if change.deleted or node is None:
                entries.append({".tag": "deleted", "name": "x", "path_lower": "/x"})
            else:
                entries.append(self._metadata(node))
        return httpx.Response(
            200,
            json={
                "entries": entries,
                "cursor": self._cursor(folder, recursive, self.sequence, rooted),
                "has_more": False,
            },
        )

    def _latest_cursor(self, body: dict[str, object], view: str, rooted: bool) -> httpx.Response:
        folder, refusal = self._folder(str(body["path"]), view)
        if refusal is not None:
            return refusal
        assert folder is not None
        assert body.get("include_deleted") is True
        cursor = self._cursor(folder, bool(body["recursive"]), self.sequence, rooted)
        return httpx.Response(200, json={"cursor": cursor})

    def _content(self, request: httpx.Request, endpoint: str, *, rooted: bool) -> httpx.Response:
        arg = json.loads(request.headers["dropbox-api-arg"])
        node = self._by_id(arg["path"])
        if node is None:
            return conflict("path", "not_found")
        if endpoint == "files/download":
            if not node.downloadable:
                return conflict("unsupported_file")
            return httpx.Response(200, content=node.content or b"")
        assert endpoint == "files/export"
        if node.downloadable:
            return conflict("non_exportable")
        if arg.get("export_format") not in node.export_options:
            return conflict("invalid_export_format")
        if not rooted and self._in_team_folder(node):
            # 6.12 P8: 409 without the header. The tag was not recorded; this one is
            # deliberately none the connector maps, so a missing header fails loudly.
            return conflict("other")
        text = (node.editor_text if node.paper else "") or ""
        result = {"export_metadata": {"name": f"{node.name[:-6]}.markdown", "size": len(text)}}
        return httpx.Response(
            200,
            content=text.encode(),
            headers={"dropbox-api-result": json.dumps(result), "content-type": "text/markdown"},
        )

    def hosts(self) -> set[str]:
        return {request.url.host for request in self.requests}

    def paths(self, host: str | None = None) -> list[str]:
        return [
            request.url.path.removeprefix("/2/").removeprefix("/")
            for request in self.requests
            if host is None or request.url.host == host
        ]
