"""Testing a sync source's connection before it is saved.

The service asks what create asks, then hands the unsealed credential to the
connector's `check` and answers what it found. It stores nothing and the answer
never carries the credential.
"""

import asyncio
import uuid
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext, OrgRoleName
from app.core.secret_kinds import ApiKeySecret, SecretKind, StorableSecret
from app.schemas.sync_source import SyncSourceCheck
from app.services import sync_source as sync_source_module
from app.services.rag.connectors import (
    CONNECTOR_REGISTRY,
    BaseSyncConnector,
    ConnectionCheck,
    ConnectorConfig,
    RemoteListing,
)
from app.services.sync_source import SyncSourceService

pytestmark = pytest.mark.anyio

_ORG = uuid.uuid4()
_SECRET_ID = uuid.uuid4()
_SECRET_TEXT = "sk-never-in-an-answer"


class _Checkable(BaseSyncConnector):
    CONNECTOR_TYPE = "checkable"
    DISPLAY_NAME = "Checkable"
    SECRET_KIND: ClassVar[SecretKind] = SecretKind.API_KEY
    events: ClassVar[list[str]] = []
    seen: ClassVar[list[StorableSecret | None]] = []
    behaviour: ClassVar[str] = "ok"

    async def list_files(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> RemoteListing:
        return RemoteListing(files=[])

    async def _fetch(self, *args: object) -> None:
        return None

    async def check(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> ConnectionCheck:
        type(self).events.append("check")
        type(self).seen.append(credential)
        if self.behaviour == "slow":
            await asyncio.sleep(5)
        if self.behaviour == "notes":
            return ConnectionCheck(ok=True, notes=["Paths start at the team's root."])
        return ConnectionCheck(ok=True)

    async def aclose(self) -> None:
        type(self).events.append("close")


class _NotCheckable(_Checkable):
    CONNECTOR_TYPE = "not_checkable"
    DISPLAY_NAME = "Not checkable"
    check = BaseSyncConnector.check


def _ctx() -> AuthContext:
    return AuthContext(user_id=uuid.uuid4(), organization_id=_ORG, role=OrgRoleName.OWNER.value)


def _body(connector_type: str = "checkable") -> SyncSourceCheck:
    return SyncSourceCheck(connector_type=connector_type, config={}, secret_id=_SECRET_ID)


@pytest.fixture(autouse=True)
def _registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(CONNECTOR_REGISTRY, "checkable", _Checkable)
    monkeypatch.setitem(CONNECTOR_REGISTRY, "not_checkable", _NotCheckable)
    _Checkable.events = []
    _Checkable.seen = []
    _Checkable.behaviour = "ok"


def _service(
    monkeypatch: pytest.MonkeyPatch, *, kind: str | None = "api_key", visible: bool = True
) -> tuple[SyncSourceService, AsyncMock]:
    """The real service over a vault row of `kind` (`None`: no such row)."""
    row = None if kind is None else SimpleNamespace(id=_SECRET_ID, kind=kind, hint="a1b2")
    monkeypatch.setattr(sync_source_module, "resolve_access", AsyncMock(return_value=visible))
    monkeypatch.setattr(
        sync_source_module.organization_secret_repo, "get", AsyncMock(return_value=row)
    )
    opened = AsyncMock(return_value=ApiKeySecret(api_key=_SECRET_TEXT))
    monkeypatch.setattr(
        sync_source_module.OrganizationSecretService,
        "connector_credential",
        opened,
    )
    create = AsyncMock()
    monkeypatch.setattr(sync_source_module.sync_source_repo, "create", create)
    db = MagicMock()
    db.flush = AsyncMock()
    db.add = MagicMock()
    return SyncSourceService(db), create


class TestWhatACheckRefuses:
    async def test_an_unknown_connector_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        service, _ = _service(monkeypatch)

        with pytest.raises(BadRequestError, match="Unknown connector type"):
            await service.check_connection(_body("nope"), ctx=_ctx())

    async def test_a_config_the_connector_would_refuse_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, _ = _service(monkeypatch)
        monkeypatch.setattr(
            _Checkable,
            "validate_config",
            AsyncMock(return_value=SimpleNamespace(message="Missing", field="site")),
        )

        with pytest.raises(BadRequestError, match="Invalid connector config"):
            await service.check_connection(_body(), ctx=_ctx())

        assert _Checkable.seen == []

    @pytest.mark.parametrize(
        ("kind", "visible"),
        [(None, True), ("api_key", False), ("gcp_service_account", True)],
        ids=["another organization's or absent", "not visible to the caller", "another kind"],
    )
    async def test_a_credential_the_caller_may_not_bind_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, kind: str | None, visible: bool
    ) -> None:
        service, _ = _service(monkeypatch, kind=kind, visible=visible)

        with pytest.raises(BadRequestError):
            await service.check_connection(_body(), ctx=_ctx())

        assert _Checkable.seen == []

    async def test_a_connector_that_cannot_check_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, _ = _service(monkeypatch)

        with pytest.raises(BadRequestError, match="cannot be tested"):
            await service.check_connection(_body("not_checkable"), ctx=_ctx())


class TestWhatACheckDoes:
    async def test_it_answers_the_connectors_findings_and_closes_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, _ = _service(monkeypatch)

        result = await service.check_connection(_body(), ctx=_ctx())

        assert result == ConnectionCheck(ok=True)
        assert _Checkable.events[-2:] == ["check", "close"]
        assert isinstance(_Checkable.seen[0], ApiKeySecret)

    async def test_it_stores_nothing_and_never_returns_the_credential(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, create = _service(monkeypatch)

        result = await service.check_connection(_body(), ctx=_ctx())

        create.assert_not_awaited()
        service.db.add.assert_not_called()
        assert _SECRET_TEXT not in result.model_dump_json()

    async def test_a_check_that_overruns_becomes_a_finding(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, _ = _service(monkeypatch)
        monkeypatch.setattr(sync_source_module, "_CHECK_SECONDS", 0.01)
        _Checkable.behaviour = "slow"

        result = await service.check_connection(_body(), ctx=_ctx())

        assert result.ok is False
        assert "did not finish" in result.findings[0]
        assert result.notes == []
        assert _Checkable.events[-2:] == ["check", "close"]

    async def test_it_answers_the_connectors_notes_beside_an_ok(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, _ = _service(monkeypatch)
        _Checkable.behaviour = "notes"

        result = await service.check_connection(_body(), ctx=_ctx())

        assert result.ok is True
        assert result.findings == []
        assert result.notes == ["Paths start at the team's root."]


class TestWhichConnectorsCanCheck:
    def test_only_a_connector_that_overrides_check_says_it_can(self) -> None:
        listed = {c.type: c.can_check for c in SyncSourceService.list_connectors().items}

        assert listed["sharepoint"] is True
        assert listed["gdrive"] is False
        assert listed["checkable"] is True
        assert listed["not_checkable"] is False
