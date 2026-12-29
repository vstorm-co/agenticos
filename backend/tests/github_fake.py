"""A GitHub that answers from memory: repositories, branches, and every commit pushed.

It holds what git does, so a test is about what was read rather than about how: a commit
never changes, each file has its real object id, and what is asked of it is recorded.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import patch
from urllib.parse import unquote

import httpx

EXECUTABLE = "100755"
SYMLINK = "120000"
SUBMODULE = "160000"

Entry = tuple[str, bytes]


def object_id(raw: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()


def skill_md(name: str, *, description: str = "Does things.", body: str = "Do it.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n{body}\n"


@dataclass
class Repository:
    id: int
    name: str
    default_branch: str = "main"
    private: bool = False
    truncated: bool = False
    branches: dict[str, str] = field(default_factory=dict)
    commits: dict[str, dict[str, Entry]] = field(default_factory=dict)

    def push(self, files: Mapping[str, str | bytes | Entry], *, branch: str = "main") -> str:
        """A commit holding exactly these files, now the newest of the branch."""
        tree = {
            path: body
            if isinstance(body, tuple)
            else ("100644", body.encode() if isinstance(body, str) else body)
            for path, body in files.items()
        }
        sha = hashlib.sha1(
            f"{self.id}/{len(self.commits)}".encode(), usedforsecurity=False
        ).hexdigest()
        self.commits[sha] = tree
        self.branches[branch] = sha
        return sha


class FakeGitHub:
    def __init__(self) -> None:
        self.repositories: dict[str, Repository] = {}
        self.renamed: set[str] = set()
        self.requests: list[str] = []
        """Every address asked for, in order."""
        self.broken: Callable[[httpx.Request], httpx.Response | None] = lambda _: None
        """Answers a request in GitHub's place, or leaves it to GitHub."""

    def repository(self, name: str, **settings: Any) -> Repository:
        repository = Repository(id=1000 + len(self.repositories), name=name, **settings)
        self.repositories[name.lower()] = repository
        return repository

    def asked(self, part: str) -> int:
        return sum(part in url for url in self.requests)

    def fail(self, status: int, *, on: str = "") -> None:
        """Answer `status` to every address holding `on`; `recover` puts GitHub back."""
        self.broken = lambda request: httpx.Response(status) if on in str(request.url) else None

    def recover(self) -> None:
        self.broken = lambda _: None

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(str(request.url))
        broken = self.broken(request)
        if broken is not None:
            return broken
        path = unquote(request.url.raw_path.decode())
        if request.url.host == "raw.githubusercontent.com":
            return self._raw(path)
        assert request.url.host == "api.github.com", request.url
        match = re.fullmatch(r"/repos/([^/]+/[^/]+)(?:/git/(ref/heads|trees)/(.+))?", path)
        assert match is not None, path
        if match[1].lower() in self.renamed:
            return httpx.Response(301, headers={"location": "https://api.github.com/moved"})
        repository = self.repositories.get(match[1].lower())
        if repository is None:
            return httpx.Response(404)
        if match[2] is None:
            return self._json(
                {
                    "id": repository.id,
                    "full_name": repository.name,
                    "private": repository.private,
                    "default_branch": repository.default_branch,
                }
            )
        if match[2] == "ref/heads":
            sha = repository.branches.get(match[3])
            if sha is None:
                return httpx.Response(404)
            return self._json({"object": {"type": "commit", "sha": sha}})
        return self._tree(repository, match[3].removesuffix("?recursive=1"))

    def _tree(self, repository: Repository, sha: str) -> httpx.Response:
        files = repository.commits[sha]
        folders = {
            "/".join(path.split("/")[:depth])
            for path in files
            for depth in range(1, path.count("/") + 1)
        }
        entries: list[dict[str, Any]] = [
            {"path": folder, "mode": "040000", "type": "tree", "sha": "0" * 40}
            for folder in folders
        ]
        for path, (mode, raw) in files.items():
            if mode == SUBMODULE:
                entries.append({"path": path, "mode": mode, "type": "commit", "sha": "1" * 40})
                continue
            entries.append(
                {
                    "path": path,
                    "mode": mode,
                    "type": "blob",
                    "sha": object_id(raw),
                    "size": len(raw),
                }
            )
        return self._json(
            {
                "tree": sorted(entries, key=lambda entry: entry["path"]),
                "truncated": repository.truncated,
            }
        )

    def _raw(self, path: str) -> httpx.Response:
        owner, name, sha, file = path[1:].split("/", 3)
        _mode, raw = self.repositories[f"{owner}/{name}".lower()].commits[sha][file]
        return httpx.Response(200, content=raw)

    @staticmethod
    def _json(body: dict[str, Any]) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(body).encode())

    @contextmanager
    def installed(self) -> Iterator[FakeGitHub]:
        """Every client that names no transport of its own reaches this one."""
        original = httpx.AsyncClient.__init__

        def connected(client: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
            kwargs.setdefault("transport", httpx.MockTransport(self.answer))
            original(client, *args, **kwargs)

        with patch.object(httpx.AsyncClient, "__init__", connected):
            yield self
