"""The boxd connection against a real boxd organization.

Skipped unless `BOXD_E2E=1`. Needs `BOXD_API_KEY` for an organization the test
may create and delete machines in. Each test creates one isolated machine, works in it,
attaches to it again by ref, and deletes it by the id it was created under.

    BOXD_E2E=1 BOXD_API_KEY=... uv run pytest tests/test_org_boxd_live.py -p no:randomly
"""

import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

import anyio
import boxd
import pytest
from pydantic import SecretStr
from pydantic_ai.workspaces import WorkspaceRef, WorkspaceUnavailableError

from app.agents.capabilities.sandbox._boxd import BoxdWorkspace

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(os.environ.get("BOXD_E2E") != "1", reason="set BOXD_E2E=1 to run"),
]


async def _deleted(client: boxd.AsyncBoxd, machine_id: str) -> bool:
    """Whether boxd stops reporting the machine; a delete can return a moment before it does."""
    for _ in range(30):
        try:
            machine = await client.machines.get(machine_id)
        except boxd.NotFoundError:
            return True
        if machine.status == "destroyed":
            return True
        await anyio.sleep(1)
    return False


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="module")
def provider() -> BoxdWorkspace:
    return BoxdWorkspace(
        api_key=SecretStr(os.environ["BOXD_API_KEY"]),
        name_prefix=os.environ.get("BOXD_E2E_NAME_PREFIX", "agenticos-e2e-"),
    )


@asynccontextmanager
async def _machine(provider: BoxdWorkspace) -> AsyncGenerator[WorkspaceRef]:
    backend = provider.backend(None)
    try:
        await backend.run(["true"])
        assert backend.ref is not None
        yield backend.ref
    finally:
        try:
            if backend.ref is not None:
                with anyio.fail_after(60, shield=True):
                    await provider.destroy(backend.ref)
        finally:
            with anyio.fail_after(10, shield=True):
                await backend.aclose()


@pytest.fixture
async def ref(provider: BoxdWorkspace) -> AsyncIterator[WorkspaceRef]:
    async with _machine(provider) as created:
        yield created


async def test_a_new_machine_is_isolated_and_runs_commands(
    provider: BoxdWorkspace, ref: WorkspaceRef
) -> None:
    backend = provider.backend(ref)
    try:
        machine = await backend.get_sandbox()
        assert machine.networking.isolated
        assert machine.name.startswith(provider.name_prefix)
        result = await backend.run(
            ["sh", "-c", 'printf %s "$GREETING"; echo oops >&2; exit 3'], env={"GREETING": "hi"}
        )
        assert (result.exit_code, result.stdout, result.stderr) == (3, "hi", "oops\n")
    finally:
        await backend.aclose()


async def test_files_survive_a_new_attach_by_ref(
    provider: BoxdWorkspace, ref: WorkspaceRef
) -> None:
    first = provider.backend(ref)
    try:
        await first.write_bytes("/home/boxd/kept.txt", b"kept between turns")
    finally:
        await first.aclose()
    second = provider.backend(ref)
    try:
        assert await second.read_bytes("/home/boxd/kept.txt") == b"kept between turns"
    finally:
        await second.aclose()


async def test_destroy_deletes_the_machine_and_a_later_attach_is_refused(
    provider: BoxdWorkspace, ref: WorkspaceRef
) -> None:
    await provider.destroy(ref)
    client = boxd.AsyncBoxd(api_key=provider.api_key.get_secret_value())
    try:
        assert await _deleted(client, ref.id)
    finally:
        await client.close()
    # Deleting it again is quiet: the destroy queue may retry one already gone.
    await provider.destroy(ref)
    backend = provider.backend(ref)
    try:
        with pytest.raises(WorkspaceUnavailableError):
            await backend.run(["true"])
    finally:
        await backend.aclose()
