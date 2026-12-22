"""The person's own GitHub token, read from their GitHub connection when git needs it."""

import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.exceptions import AuthorizationError
from app.services import github_git
from app.services.github_git import GITHUB_CATALOG_KEY, PersonalGithubToken
from app.services.mcp_catalog import get_entry

pytestmark = pytest.mark.anyio


def connection(name: str, *, default: bool = False) -> Any:
    return SimpleNamespace(name=name, is_default=default)


@pytest.fixture
def owned(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"rows": [], "headers": {}, "asked": []}

    @asynccontextmanager
    async def db_context():
        yield object()

    async def list_user_scoped_by_catalog_key(db: object, *, user_id: Any, catalog_key: str):
        state["asked"].append((user_id, catalog_key))
        return state["rows"]

    async def resolve_auth_headers(row: Any) -> dict[str, str] | None:
        return state["headers"].get(row.name)

    monkeypatch.setattr(github_git, "get_db_context", db_context)
    monkeypatch.setattr(
        github_git.mcp_connection_repo,
        "list_user_scoped_by_catalog_key",
        list_user_scoped_by_catalog_key,
    )
    monkeypatch.setattr(github_git, "resolve_auth_headers", resolve_auth_headers)
    return state


async def test_the_default_connection_answers_first(owned: dict[str, Any]) -> None:
    person = uuid4()
    owned["rows"] = [connection("first"), connection("chosen", default=True)]
    owned["headers"] = {
        "first": {"Authorization": "Bearer first-token"},
        "chosen": {"Authorization": "Bearer chosen-token"},
    }
    token = await PersonalGithubToken(user_id=person, organization_id=uuid4()).token()
    assert token is not None and token.get_secret_value() == "chosen-token"
    assert owned["asked"] == [(person, GITHUB_CATALOG_KEY)]


async def test_a_connection_that_cannot_be_used_is_passed_over(owned: dict[str, Any]) -> None:
    owned["rows"] = [
        connection("expired", default=True),
        connection("blank"),
        connection("works"),
    ]
    owned["headers"] = {
        "expired": None,
        "blank": {"Authorization": "Bearer "},
        "works": {"Authorization": "Bearer works-token"},
    }
    token = await PersonalGithubToken(user_id=uuid4(), organization_id=uuid4()).token()
    assert token is not None and token.get_secret_value() == "works-token"


async def test_a_person_with_no_working_connection_has_no_token(owned: dict[str, Any]) -> None:
    assert await PersonalGithubToken(user_id=uuid4(), organization_id=uuid4()).token() is None
    owned["rows"] = [connection("tokenless")]
    owned["headers"] = {"tokenless": {}}
    assert await PersonalGithubToken(user_id=uuid4(), organization_id=uuid4()).token() is None


async def test_a_delegated_key_is_rechecked_before_every_token_read(owned: dict[str, Any]) -> None:
    owned["rows"] = [connection("works")]
    owned["headers"] = {"works": {"Authorization": "Bearer works-token"}}
    checks: list[str] = []

    async def authority() -> None:
        checks.append("checked")

    credentials = PersonalGithubToken(user_id=uuid4(), organization_id=uuid4(), authority=authority)
    assert await credentials.token() is not None
    assert await credentials.token() is not None
    assert checks == ["checked", "checked"]


async def test_a_revoked_delegation_is_refused_before_any_connection_is_read(
    owned: dict[str, Any],
) -> None:
    """An unparked git call rechecks the delegation before it reads the token."""
    owned["rows"] = [connection("works")]
    owned["headers"] = {"works": {"Authorization": "Bearer works-token"}}

    async def revoked() -> None:
        raise AuthorizationError(message="Revoked")

    with pytest.raises(AuthorizationError):
        await PersonalGithubToken(
            user_id=uuid4(), organization_id=uuid4(), authority=revoked
        ).token()
    assert owned["asked"] == []


async def test_a_connection_the_server_policy_blocks_is_refused_before_it_is_unsealed(
    owned: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Blocking GitHub for one organization stops git there on the next call, and only there."""
    entry = get_entry(GITHUB_CATALOG_KEY)
    assert entry is not None
    row = connection("works")
    row.purpose, row.catalog_key, row.url = "mcp", GITHUB_CATALOG_KEY, entry.url
    row.organization_id = None
    owned["rows"] = [row]
    owned["headers"] = {"works": {"Authorization": "Bearer works-token"}}
    blocked, other = uuid4(), uuid4()
    policy = tmp_path / "policy.json"
    policy.write_text(
        json.dumps(
            {
                "deployment": {"mode": "all"},
                "organizations": {str(blocked): {"mode": "allow-list", "keys": []}},
            }
        )
    )
    monkeypatch.setattr(settings, "MCP_SERVER_POLICY_FILE", str(policy))
    unsealed: list[str] = []
    resolve = github_git.resolve_auth_headers

    async def recording(row: Any) -> dict[str, str] | None:
        unsealed.append(row.name)
        return await resolve(row)

    monkeypatch.setattr(github_git, "resolve_auth_headers", recording)

    with pytest.raises(AuthorizationError, match="blocked by the workspace or deployment policy"):
        await PersonalGithubToken(user_id=uuid4(), organization_id=blocked).token()
    assert unsealed == []
    assert await PersonalGithubToken(user_id=uuid4(), organization_id=other).token() is not None


def test_the_token_never_shows_in_a_repr() -> None:
    assert "token" not in repr(
        PersonalGithubToken(user_id=uuid4(), organization_id=uuid4())
    ).lower().replace("personalgithubtoken", "")
