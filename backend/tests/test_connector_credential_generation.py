"""A sync reads a credential and the generation it was read at from one row."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.secret_kinds import ApiKeySecret, SecretKind, seal_secret
from app.core.vault import VaultScope
from app.worker.tasks import rag_tasks

pytestmark = [pytest.mark.anyio, pytest.mark.security]


def _row(organization_id: uuid.UUID, *, sealed: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        kind=SecretKind.API_KEY.value,
        sealed_secret=sealed,
        key_version=1,
        authorization_generation=uuid.uuid4(),
    )


async def test_the_generation_is_the_one_of_the_row_the_credential_came_from() -> None:
    organization_id = uuid.uuid4()
    sealed = seal_secret(
        ApiKeySecret(api_key="sk-live-key"), scope=VaultScope.organization(organization_id)
    )
    row = _row(organization_id, sealed=sealed.ciphertext)
    row.key_version = sealed.key_version
    separate_read = AsyncMock(side_effect=AssertionError("generation read apart from the row"))

    with (
        patch.object(rag_tasks.organization_secret_repo, "get", new=AsyncMock(return_value=row)),
        patch.object(
            rag_tasks.organization_secret_repo, "authorization_generation", new=separate_read
        ),
    ):
        credential, generation = await rag_tasks._connector_credential(
            MagicMock(), row.id, organization_id
        )

    assert isinstance(credential, ApiKeySecret)
    assert generation == row.authorization_generation


async def test_a_credential_that_will_not_open_still_reports_its_generation() -> None:
    organization_id = uuid.uuid4()
    row = _row(organization_id, sealed="not-an-envelope")

    with patch.object(rag_tasks.organization_secret_repo, "get", new=AsyncMock(return_value=row)):
        credential, generation = await rag_tasks._connector_credential(
            MagicMock(), row.id, organization_id
        )

    assert credential is None
    assert generation == row.authorization_generation


@pytest.mark.parametrize("missing", ["no_secret", "deleted"])
async def test_a_source_without_a_usable_secret_has_neither(missing: str) -> None:
    organization_id = uuid.uuid4()
    secret_id = None if missing == "no_secret" else uuid.uuid4()

    with patch.object(rag_tasks.organization_secret_repo, "get", new=AsyncMock(return_value=None)):
        assert await rag_tasks._connector_credential(MagicMock(), secret_id, organization_id) == (
            None,
            None,
        )
