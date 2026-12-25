"""Reading public repositories on github.com, and nothing else.

Two fixed hosts, no credentials and no redirects: a repository is named as
`owner/name`, never by an address somebody chose, so there is no other place a request
could be sent. Every answer is bounded in bytes and every read in time.

**What is read is one commit.** A branch is resolved to its commit once, its tree is
read at that commit, and each file is fetched at it and compared with the git object id
the tree names. A push meanwhile therefore cannot mix two states of the repository, and
bytes that are not the ones git recorded are refused.

Nothing read here is run: it is text and bytes for the caller to validate and store.
"""

import asyncio
import hashlib
import logging
import re
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from itertools import batched
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field, ValidationError
from pydantic_core import PydanticCustomError

logger = logging.getLogger(__name__)

_API = "https://api.github.com"
_RAW = "https://raw.githubusercontent.com"
_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
_TIMEOUT = httpx.Timeout(15.0)
_DEADLINE_SECONDS = 120
_MAX_ANSWER_BYTES = 16 * 1024 * 1024
"""More than GitHub sends for a whole tree, which it cuts off at 7 MB."""
_DOWNLOADS_AT_ONCE = 8

_REPOSITORY = re.compile(
    r"(?:(?:https://)?(?:www\.)?github\.com/)?"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9_-]{0,38})/(?P<name>[A-Za-z0-9._-]{1,100}?)(?:\.git)?/?"
)
_BRANCH = re.compile(
    r"(?!.*(?:\.\.|//|@\{|/\.))[^\s\x00-\x20\x7f~^:?*\[\\/.][^\s\x00-\x20\x7f~^:?*\[\\]*"
)
_SHA = r"^[0-9a-f]{40}$"


class GitHubProblem(StrEnum):
    """Why a repository, or a skill in it, could not be read. The console words each one."""

    NOT_FOUND = "not_found"
    """No public repository by that name; a private one answers the same."""
    MOVED = "moved"
    """The name now leads elsewhere: renamed, transferred, or another repository's."""
    BRANCH_MISSING = "branch_missing"
    SKILL_MISSING = "skill_missing"
    """The commit has no `SKILL.md` in the folder."""
    SKILL_RENAMED = "skill_renamed"
    """`SKILL.md` gives another name, and a skill's name cannot change."""
    INVALID_SKILL = "invalid_skill"
    UNSUPPORTED_FILES = "unsupported_files"
    """The folder holds a symlink or a submodule."""
    TOO_LARGE = "too_large"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"

    @property
    def transient(self) -> bool:
        """Whether trying again later may answer differently with nobody changing anything."""
        return self in (GitHubProblem.RATE_LIMITED, GitHubProblem.UNAVAILABLE)


class GitHubReadError(Exception):
    """A read that did not give what was asked for, and why."""

    def __init__(self, problem: GitHubProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


def repository_name(raw: str) -> str:
    """`owner/name` from what a person pasted, or a `ValueError` naming what is accepted."""
    match = _REPOSITORY.fullmatch(raw.strip())
    if match is None or match["name"] in (".", ".."):
        raise PydanticCustomError(
            "github_repository",
            "Use a public GitHub repository, such as https://github.com/owner/name",
        )
    return f"{match['owner']}/{match['name']}"


def branch_name(raw: str) -> str:
    """A branch as git allows one to be called, or a `ValueError`."""
    branch = raw.strip()
    if len(branch) > 255 or branch.endswith(("/", ".")) or _BRANCH.fullmatch(branch) is None:
        raise PydanticCustomError("github_branch", "This is not a branch name")
    return branch


@dataclass(frozen=True, slots=True)
class Head:
    """A branch as it stood when it was read."""

    repository: str
    repository_id: int
    branch: str
    commit_sha: str


class TreeEntry(BaseModel):
    """One path of a commit, as git records it."""

    path: str = Field(min_length=1)
    mode: str
    type: str
    sha: str = Field(pattern=_SHA)
    size: int = Field(default=0, ge=0)

    @property
    def regular(self) -> bool:
        """An ordinary file: not a symlink, a submodule or a folder."""
        return self.type == "blob" and self.mode in ("100644", "100755")

    @property
    def executable(self) -> bool:
        return self.mode == "100755"


class _Repository(BaseModel):
    id: int
    full_name: str
    private: bool
    default_branch: str


class _Commit(BaseModel):
    type: str
    sha: str = Field(pattern=_SHA)


class _Reference(BaseModel):
    object: _Commit


class _Tree(BaseModel):
    tree: list[TreeEntry]
    truncated: bool


@asynccontextmanager
async def reading_github() -> AsyncGenerator[PublicGitHub]:
    """A client for one read, given up on after two minutes however far it got.

    Nothing but the read belongs inside: the deadline would cut a database write short too.
    """
    try:
        async with (
            asyncio.timeout(_DEADLINE_SECONDS),
            httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client,
        ):
            yield PublicGitHub(client)
    except TimeoutError as exc:
        raise GitHubReadError(GitHubProblem.UNAVAILABLE) from exc


class PublicGitHub:
    """The reads a skill import needs. Obtained from :func:`reading_github`."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def head(self, repository: str, branch: str | None) -> Head:
        """The newest commit of a branch, the default one when none is named."""
        found = await self._ask(
            _Repository, f"/repos/{quote(repository)}", missing=GitHubProblem.NOT_FOUND
        )
        if found.private:
            raise GitHubReadError(GitHubProblem.NOT_FOUND)
        try:
            name = repository_name(found.full_name)
            chosen = branch_name(branch or found.default_branch)
        except ValueError as exc:
            raise GitHubReadError(GitHubProblem.UNAVAILABLE) from exc
        reference = await self._ask(
            _Reference,
            f"/repos/{quote(name)}/git/ref/heads/{quote(chosen)}",
            missing=GitHubProblem.BRANCH_MISSING,
        )
        if reference.object.type != "commit":
            raise GitHubReadError(GitHubProblem.BRANCH_MISSING)
        return Head(
            repository=name,
            repository_id=found.id,
            branch=chosen,
            commit_sha=reference.object.sha,
        )

    async def tree(self, head: Head) -> list[TreeEntry]:
        """Every path of the commit. A repository GitHub will not list whole is refused."""
        found = await self._ask(
            _Tree,
            f"/repos/{quote(head.repository)}/git/trees/{head.commit_sha}?recursive=1",
            missing=GitHubProblem.UNAVAILABLE,
        )
        if found.truncated:
            raise GitHubReadError(GitHubProblem.TOO_LARGE)
        return found.tree

    async def read(self, head: Head, files: Sequence[TreeEntry]) -> list[bytes]:
        """The files' bytes at that commit, in order, each the object the tree names."""
        bodies: list[bytes] = []
        for batch in batched(files, _DOWNLOADS_AT_ONCE, strict=False):
            answers = await asyncio.gather(
                *(self._file(head, file) for file in batch), return_exceptions=True
            )
            for answer in answers:
                if isinstance(answer, BaseException):
                    raise answer
                bodies.append(answer)
        return bodies

    async def _file(self, head: Head, file: TreeEntry) -> bytes:
        raw = await self._get(
            f"{_RAW}/{quote(head.repository)}/{head.commit_sha}/{quote(file.path)}",
            missing=GitHubProblem.UNAVAILABLE,
            limit=file.size,
        )
        named = hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
        if named != file.sha:
            raise GitHubReadError(GitHubProblem.UNAVAILABLE)
        return raw

    async def _ask[M: BaseModel](self, model: type[M], path: str, *, missing: GitHubProblem) -> M:
        raw = await self._get(f"{_API}{path}", missing=missing, limit=_MAX_ANSWER_BYTES)
        try:
            return model.model_validate_json(raw)
        except ValidationError as exc:
            raise GitHubReadError(GitHubProblem.UNAVAILABLE) from exc

    async def _get(self, url: str, *, missing: GitHubProblem, limit: int) -> bytes:
        """The body of an ordinary answer of at most `limit` bytes, or why there is none."""
        body = bytearray()
        try:
            async with self._client.stream("GET", url, headers=_HEADERS) as answer:
                if answer.status_code == httpx.codes.OK:
                    async for part in answer.aiter_bytes():
                        body += part
                        if len(body) > limit:
                            raise GitHubReadError(GitHubProblem.TOO_LARGE)
                    return bytes(body)
        except httpx.HTTPError as exc:
            logger.warning("github_read_failed", extra={"error": type(exc).__name__})
            raise GitHubReadError(GitHubProblem.UNAVAILABLE) from exc
        status = answer.status_code
        if status in (403, 429):
            raise GitHubReadError(GitHubProblem.RATE_LIMITED)
        if answer.is_redirect:
            raise GitHubReadError(GitHubProblem.MOVED)
        # 409 is an empty repository, 451 one taken down.
        if status in (404, 409, 410, 451):
            raise GitHubReadError(missing)
        logger.warning("github_read_refused", extra={"status": status})
        raise GitHubReadError(GitHubProblem.UNAVAILABLE)
