"""boxd machines on an organization's own account.

The workspace backend is the harness's `BoxdSandboxBackend`; what this module adds
is the account. Without a client, the harness opens one from the process
environment (`BOXD_TOKEN`, `BOXD_API_KEY`), and inside a boxd machine from that
machine's own credential. On a multi-tenant deployment that would run every
organization's machines on whichever account the operator happened to set, so
every client here is opened with the connection's key, as the E2B and Daytona
connections do with theirs.

Each machine is isolated: no route to the organization's other machines and no
boxd credential inside it. The harness refuses to attach to or delete one that
is not, so a tampered ref cannot point an agent at another machine.
"""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field

import anyio
import boxd
from pydantic import SecretStr
from pydantic_ai.workspaces import WorkspaceRef, WorkspaceUnavailableError
from pydantic_ai_harness.boxd_sandbox import BoxdSandbox, BoxdSandboxBackend

PROVIDER = "boxd"

NAME_PREFIX = "agenticos-"
"""What a machine's name starts with, so an operator can tell this platform's
machines apart in their boxd console. A random suffix follows: names are unique
within an organization, and the scope key is not something to publish there."""


CLOSE_SECONDS = 30.0
"""How long closing an API client may take before it is left to the garbage collector."""

REFUSED_KEY = "boxd refused this organization's key. Check the sandbox connection's key."


@contextmanager
def _refused_key() -> Generator[None]:
    """Say which key boxd refused.

    The harness's own advice - set an environment variable, run inside a boxd
    machine - names the fallback this module exists to prevent.
    """
    try:
        yield
    except WorkspaceUnavailableError as exc:
        if isinstance(exc.__cause__, boxd.AuthenticationError | boxd.PermissionDeniedError):
            raise WorkspaceUnavailableError(REFUSED_KEY) from exc
        raise


class OrgBoxdBackend(BoxdSandboxBackend):
    """The harness's boxd backend, on one organization's key.

    The harness owns its client: it closes it in `aclose`, after any operation
    still in flight, and opens one again for the next operation. Where it would
    open one from the process environment, it is handed one on this key instead,
    so the harness's lifecycle stays and only the credential changes.
    """

    def __init__(
        self,
        *,
        api_key: SecretStr,
        ref: WorkspaceRef | None = None,
        snapshot: str | None = None,
        name_prefix: str = NAME_PREFIX,
    ) -> None:
        self._api_key = api_key
        self._org_client: boxd.AsyncBoxd | None = None
        super().__init__(ref=ref, snapshot=snapshot)
        # Kept across retries by the harness, so a create whose reply was lost
        # finds the machine it made under this name instead of making another.
        self._create_name = f"{name_prefix}{uuid.uuid4().hex}"

    @property
    def _client(self) -> boxd.AsyncBoxd:
        # Never `None`: the harness opens its own client whenever it reads `None`
        # here, also between `aclose` detaching one and an operation already
        # waiting for the next, and its own reads the process environment.
        if self._org_client is None:
            self._org_client = boxd.AsyncBoxd(api_key=self._api_key.get_secret_value())
        return self._org_client

    @_client.setter
    def _client(self, client: boxd.AsyncBoxd | None) -> None:
        self._org_client = client

    async def _acquire(self) -> tuple[boxd.AsyncBoxd, str]:
        with _refused_key():
            return await super()._acquire()

    async def aclose(self) -> None:
        if self._org_client is not None:
            await super().aclose()


@dataclass(frozen=True)
class BoxdWorkspace:
    """What supplies boxd machines on one connection, as the E2B capability does."""

    api_key: SecretStr = field(repr=False)
    snapshot: str | None = None
    name_prefix: str = NAME_PREFIX
    provider: str = PROVIDER

    def __post_init__(self) -> None:
        if not self.api_key.get_secret_value().strip():
            # The SDK reads an empty key as permission to use the process
            # environment or the host machine's credential, which must never
            # select a tenant's account.
            raise ValueError("A boxd connection needs its own API key")

    def backend(self, ref: WorkspaceRef | None) -> OrgBoxdBackend:
        """Attach to the machine `ref` names, or create one on first use."""
        return OrgBoxdBackend(
            api_key=self.api_key, ref=ref, snapshot=self.snapshot, name_prefix=self.name_prefix
        )

    async def destroy(self, ref: WorkspaceRef) -> None:
        """Delete a machine by id, whatever state it is in; one already gone returns quietly."""
        client = boxd.AsyncBoxd(api_key=self.api_key.get_secret_value())
        try:
            with _refused_key():
                await BoxdSandbox(client=client).destroy(ref)
        finally:
            # Bounded and shielded, as the harness closes its own: a destroy
            # cancelled by its caller still releases the channel.
            with anyio.move_on_after(CLOSE_SECONDS, shield=True):
                await client.close()
