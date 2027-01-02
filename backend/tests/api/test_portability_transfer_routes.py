"""The transfer API streams bytes and shares the service's reviewed state contract."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.permissions import Perm
from app.main import app
from app.schemas.portability_operation import PortabilityOperationRead
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution
from app.services.portability import PortableTransferService

pytestmark = pytest.mark.anyio


async def _bytes() -> AsyncIterator[bytes]:
    yield b"bundle"


async def test_transfer_routes_preserve_tickets_streams_and_review_revisions() -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    identity, request_id = uuid4(), uuid4()
    row = PortabilityOperationRead(
        id=identity,
        request_id=request_id,
        direction="import",
        phase="prepare",
        status="awaiting_upload",
        revision=1,
        completed_bytes=0,
        total_bytes=0,
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    service = MagicMock(spec=PortableTransferService)
    for name in ("start_export", "start_upload", "upload", "get", "apply", "cancel"):
        setattr(service, name, AsyncMock(return_value=row))
    service.download = AsyncMock(return_value=_bytes())
    app.dependency_overrides[deps.get_portable_transfer_service] = lambda: service
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            export = await client.post(
                "/api/v1/portability/exports",
                json={
                    "request_id": str(request_id),
                    "root_kind": "agent",
                    "root_id": str(uuid4()),
                    "resources": {},
                },
            )
            assert export.status_code == 202
            for path in ("", "a" * 513):
                invalid_path = await client.post(
                    "/api/v1/portability/exports",
                    json={
                        "request_id": str(uuid4()),
                        "root_kind": "project",
                        "root_id": str(uuid4()),
                        "resources": {},
                        "project_paths": [path],
                    },
                )
                assert invalid_path.status_code == 422
            service.start_export.assert_awaited_once()
            upload = await client.post(
                "/api/v1/portability/uploads",
                json={"request_id": str(request_id), "filename": "agent.zip", "size_bytes": 6},
            )
            assert upload.status_code == 201 and upload.json()["id"] == str(identity)
            sent = await client.put(f"/api/v1/portability/{identity}/upload", content=b"bundle")
            assert sent.status_code == 200
            assert service.upload.await_args.args[:2] == (ctx, identity)
            assert (await client.get(f"/api/v1/portability/{identity}")).status_code == 200
            applied = await client.post(
                f"/api/v1/portability/{identity}/apply",
                json={"expected_revision": 1, "choices": {}},
            )
            assert applied.status_code == 202
            assert service.apply.await_args.args[2].expected_revision == 1
            downloaded = await client.get(f"/api/v1/portability/{identity}/download")
            assert downloaded.content == b"bundle"
            assert downloaded.headers["content-type"] == "application/zip"
            assert downloaded.headers["cache-control"] == "no-store"
            cancelled = await client.delete(f"/api/v1/portability/{identity}")
            assert cancelled.status_code == 204 and cancelled.content == b""
            service.cancel.assert_awaited_once_with(ctx, identity)
            invalid = await client.post(
                "/api/v1/portability/uploads",
                json={
                    "request_id": str(uuid4()),
                    "filename": "x.zip",
                    "size_bytes": 512 * 1024 * 1024 + 1,
                },
            )
            assert invalid.status_code == 422
            workflow_key = Principal(
                user_id=ctx.user_id,
                organization_id=ctx.organization_id,
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                api_key_id=uuid4(),
                credential=Credential.API_KEY,
                impersonator_id=None,
                key_scopes=frozenset({Perm.WORKFLOWS_CREATE}),
                deployment_admin_granted=False,
            )
            assert PrincipalService.holds(workflow_key, Perm.WORKFLOWS_CREATE)
            assert not PrincipalService.holds(workflow_key, Perm.AGENTS_EDIT)
            app.dependency_overrides[deps.get_auth_context] = lambda: workflow_key
            workflow_export = await client.post(
                "/api/v1/portability/exports",
                json={
                    "request_id": str(uuid4()),
                    "root_kind": "workflow",
                    "root_id": str(uuid4()),
                    "resources": {},
                },
            )
            workflow_upload = await client.post(
                "/api/v1/portability/uploads",
                json={"request_id": str(uuid4()), "filename": "workflow.zip", "size_bytes": 1},
            )
            assert workflow_export.status_code == 202
            assert workflow_upload.status_code == 201
            viewer = Principal(
                user_id=ctx.user_id,
                organization_id=ctx.organization_id,
                active_member_role="viewer",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            )
            app.dependency_overrides[deps.get_auth_context] = lambda: viewer
            # The service resolves the project grant rather than the collection role.
            granted = await client.post(
                "/api/v1/portability/exports",
                json={
                    "request_id": str(uuid4()),
                    "root_kind": "project",
                    "root_id": str(uuid4()),
                    "resources": {},
                },
            )
            assert granted.status_code == 202
            assert (
                await client.post(
                    "/api/v1/portability/uploads",
                    json={"request_id": str(uuid4()), "filename": "x.zip", "size_bytes": 1},
                )
            ).status_code == 403
    finally:
        app.dependency_overrides.clear()
