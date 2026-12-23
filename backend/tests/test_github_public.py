"""Reading a public repository: what is accepted as one, and every answer that is not whole.

What the reads are for is in `tests/integration/test_skill_github.py`; this is the client's
own ground - the addresses it takes, and that an answer GitHub cut short, sent elsewhere or
made up is a named problem rather than half a repository.
"""

import asyncio
from collections.abc import Iterator

import httpx
import pytest

from app.core import github_public
from app.core.github_public import (
    GitHubProblem,
    GitHubReadError,
    branch_name,
    reading_github,
    repository_name,
)
from tests.github_fake import FakeGitHub, Repository

pytestmark = pytest.mark.anyio

REPO = "octo/skills"


@pytest.fixture
def github() -> Iterator[FakeGitHub]:
    with FakeGitHub().installed() as fake:
        yield fake


@pytest.fixture
def repo(github: FakeGitHub) -> Repository:
    return github.repository(REPO)


async def _problem() -> GitHubProblem:
    """What reading the whole of the repository's default branch stumbles on."""
    with pytest.raises(GitHubReadError) as refused:
        async with reading_github() as client:
            head = await client.head(REPO, None)
            await client.read(head, [file for file in await client.tree(head) if file.regular])
    return refused.value.problem


@pytest.mark.parametrize(
    "raw",
    [
        "octo/skills",
        " octo/skills/ ",
        "github.com/octo/skills",
        "https://github.com/octo/skills.git",
        "https://www.github.com/octo/skills/",
    ],
)
def test_a_repository_as_people_paste_one(raw: str) -> None:
    assert repository_name(raw) == REPO


@pytest.mark.security
@pytest.mark.parametrize(
    "raw",
    [
        "http://github.com/octo/skills",
        "https://github.com.evil.example/octo/skills",
        "https://github.com@evil.example/octo/skills",
        "https://github.com/octo/skills?x=1",
        "https://github.com/octo/skills/tree/main",
        "octo/..",
        "octo/.",
        "../skills",
        "octo/ski lls",
        "octo\n/skills",
        "",
    ],
)
def test_nothing_else_is_one(raw: str) -> None:
    with pytest.raises(ValueError, match="public GitHub repository"):
        repository_name(raw)


@pytest.mark.parametrize("raw", ["main", "release/1.x", " fix-#12 ", "füße"])
def test_a_branch(raw: str) -> None:
    assert branch_name(raw) == raw.strip()


@pytest.mark.security
@pytest.mark.parametrize(
    "raw", ["", "..", "a/../b", "a//b", ".x", "a/.x", "/a", "a/", "a.", "a b", "a?b", "a" * 256]
)
def test_not_a_branch(raw: str) -> None:
    with pytest.raises(ValueError, match="not a branch"):
        branch_name(raw)


async def test_the_files_of_a_commit_in_the_order_asked(repo: Repository) -> None:
    files = {f"{number:02}.txt": f"{number}" for number in range(20)}
    sha = repo.push(files)

    async with reading_github() as client:
        head = await client.head(REPO, None)
        tree = await client.tree(head)
        bodies = await client.read(head, tree)

    assert head.commit_sha == sha
    assert [body.decode() for body in bodies] == [str(number) for number in range(20)]


@pytest.mark.security
async def test_an_answer_larger_than_the_commit_says_is_cut_off(
    github: FakeGitHub, repo: Repository
) -> None:
    repo.push({"a.txt": "small"})
    github.broken = lambda request: (
        httpx.Response(200, content=b"x" * 100) if "raw." in str(request.url) else None
    )

    assert await _problem() is GitHubProblem.TOO_LARGE


@pytest.mark.security
async def test_bytes_that_are_not_the_object_the_commit_names(
    github: FakeGitHub, repo: Repository
) -> None:
    repo.push({"a.txt": "small"})
    github.broken = lambda request: (
        httpx.Response(200, content=b"SMALL") if "raw." in str(request.url) else None
    )

    assert await _problem() is GitHubProblem.UNAVAILABLE


@pytest.mark.parametrize(
    ("body", "on"),
    [
        (b"<html>", "/repos/octo/skills"),
        (b'{"id": 1, "full_name": "../x", "private": false, "default_branch": "m"}', "skills"),
        (b'{"id": 1, "full_name": "o/n", "private": false, "default_branch": "a b"}', "skills"),
        (b'{"object": {"type": "commit", "sha": "../../x"}}', "/git/ref/"),
    ],
    ids=["not-json", "another-kind-of-name", "not-a-branch", "not-a-commit"],
)
async def test_an_answer_that_makes_no_sense(
    github: FakeGitHub, repo: Repository, body: bytes, on: str
) -> None:
    repo.push({"a.txt": "a"})
    github.broken = lambda request: (
        httpx.Response(200, content=body) if on in str(request.url) else None
    )

    assert await _problem() is GitHubProblem.UNAVAILABLE


async def test_a_branch_that_leads_to_no_commit(github: FakeGitHub, repo: Repository) -> None:
    body = b'{"object": {"type": "tag", "sha": "%s"}}' % (b"a" * 40)
    github.broken = lambda request: (
        httpx.Response(200, content=body) if "/git/ref/" in str(request.url) else None
    )

    assert await _problem() is GitHubProblem.BRANCH_MISSING


async def test_a_repository_with_no_commit_yet(github: FakeGitHub, repo: Repository) -> None:
    github.fail(409, on="/git/ref/")

    assert await _problem() is GitHubProblem.BRANCH_MISSING


async def test_no_connection(github: FakeGitHub, repo: Repository) -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    github.broken = unreachable

    assert await _problem() is GitHubProblem.UNAVAILABLE


async def test_a_read_that_takes_too_long(
    github: FakeGitHub, repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(github_public, "_DEADLINE_SECONDS", 0.01)

    with pytest.raises(GitHubReadError) as refused:
        async with reading_github():
            await asyncio.sleep(5)

    assert refused.value.problem is GitHubProblem.UNAVAILABLE
