"""A script run as a durable job on a sandbox host - what the sandbox code steps share.

For a script that needs packages or reads the run's files. It runs on the
organization's Docker (sandboxd) or OpenSandbox connection. Only the script,
bound arguments and input files are staged.

Dispatches use the step's stable operation key to find the same session. An
OpenSandbox retry can create a missing session only when the previous attempt
proved it never submitted creation. An atomic launch marker covers a lost
response before the PID is written.

`timeout_seconds` bounds the job's whole wall clock, measured from the launch
time the job keeps beside itself. Past it the session is purged and the step
fails. CPU, memory, processes and `/tmp` are the runtime's own per-sandbox
limits. The full log is stored as a file, and only its tail travels inline.

What differs between languages is a `ScriptLanguage`: the runner that executes
the script and writes its answer, the interpreter that starts it, and the
prefix of the step's own failure codes.
"""

import hashlib
import json
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import anyio
import httpx
from opensandbox import Sandbox, SandboxManager
from opensandbox.config import ConnectionConfig
from opensandbox.exceptions import SandboxException
from opensandbox.models.sandboxes import SandboxFilter
from pydantic import SecretStr
from pydantic_ai.workspaces import (
    FileEntry,
    Workspace,
    WorkspaceBackend,
    WorkspaceError,
    WorkspaceRef,
    WorkspaceUnavailableError,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.sandbox._opensandbox import OpenSandboxWorkspace
from app.core.exceptions import AppException
from app.core.permissions import AuthContext
from app.db.session import get_worker_db_context
from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
from app.services.workflow_execution import context
from app.services.workflow_execution.exceptions import WorkflowFileQuotaError
from app.workflows import files
from app.workflows.contracts.io import FileRef
from app.workflows.contracts.results import Failed, Waiting

logger = logging.getLogger(__name__)

ROOT = "/workspace/job"
MAX_INPUT_FILES = 20
MAX_INPUT_BYTES = 100_000_000
MAX_OUTPUT_FILES = 20
MAX_OUTPUT_BYTES = 100_000_000
MAX_LOG_BYTES = 10_000_000
LOG_TAIL_CHARS = 4000
# Startup diagnostics are untrusted and can contain host paths or credentials.
MAX_REFUSAL_BYTES = 16_384

SANDBOXD_KIND = "docker"
_SUPPORTED_KINDS = frozenset({SANDBOXD_KIND, "opensandbox"})
_UNSUPPORTED_HOST = "Workflow scripts run on a Docker (sandboxd) or OpenSandbox connection"
_GONE_STATES = frozenset({"stopping", "deleting", "terminated", "failed", "expired", "deleted"})
_OPEN_SANDBOX_READY_TIMEOUT = timedelta(seconds=120)

# What the job left, measured inside the sandbox before a byte of it is fetched:
# the output count, their total size, the answer's size and the log's, one per
# line. Only counts, never names - a script chooses its files' names.
_MEASURE = (
    f"cd {ROOT} && find -L outputs -maxdepth 1 -type f | wc -l"
    " && find -L outputs -maxdepth 1 -type f -exec sh -c "
    "'for path do wc -c < \"$path\"; done' sh {} + | awk '{n += $1} END {print n+0}'"
    " && { wc -c < result.json 2>/dev/null || echo 0; }"
    " && { wc -c < log.txt 2>/dev/null || echo 0; }"
)
_COMPLETED_AT = f"LC_ALL=C stat -c %y {ROOT}/done"


@dataclass(frozen=True)
class ScriptLanguage:
    """What one sandbox code step runs its script with.

    The runner reads `args.json`, runs `script`, and writes `result.json` -
    `{"ok": true, "result": ...}`, or `ok: false` with an `error` and, for an
    answer that is no JSON value, `not_json` - and then a `done` marker however
    the script ended.
    """

    code_prefix: str
    script: str
    runner_name: str
    runner: str
    interpreter: str


@dataclass(frozen=True)
class JobResult:
    """What a finished job answered, with its log and files already stored."""

    result: Any
    stdout_tail: str
    log_file: FileRef
    output_files: tuple[FileRef, ...]


def session_key(idempotency_key: str) -> str:
    """The sandbox session for one logical step - the same across every dispatch."""
    return "wf-" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:32]


async def _connection(ctx: AuthContext, connection_id: UUID | None) -> ResolvedConnection:
    async with get_worker_db_context() as db:
        return await SandboxConnectionService(db).resolve(ctx, connection_id)


async def check_connection(
    db: AsyncSession, ctx: AuthContext, connection_id: UUID | None
) -> list[tuple[str, str]]:
    """Check that the graph can use the selected host for workflow scripts."""
    try:
        resolved = await SandboxConnectionService(db).resolve(ctx, connection_id)
    except AppException as exc:
        return [("connection_id", exc.message)]
    if resolved.kind not in _SUPPORTED_KINDS:
        return [("connection_id", _UNSUPPORTED_HOST)]
    return []


@dataclass
class _ReadBudget:
    remaining: int


class _CappedStream(httpx.AsyncByteStream):
    """Reject oversized responses while HTTPX is still reading their chunks."""

    def __init__(self, stream: httpx.AsyncByteStream, budget: _ReadBudget) -> None:
        self._stream = stream
        self._budget = budget

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._stream:
            self._budget.remaining -= len(chunk)
            if self._budget.remaining < 0:
                raise _TooLarge
            yield chunk

    async def aclose(self) -> None:
        await self._stream.aclose()


class _CappedTransport(httpx.AsyncBaseTransport):
    """One attempt's SDK transport; reads have a per-file remaining byte budget."""

    def __init__(self, inner: httpx.AsyncBaseTransport, *, redact_errors: bool = False) -> None:
        self._inner = inner
        self._redact_errors = redact_errors
        self.read_limit = MAX_OUTPUT_BYTES
        self.shell_read_budget: _ReadBudget | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        file_read = request.url.path.endswith(("/files/read", "/files/download"))
        shell_budget = self.shell_read_budget if request.url.path.endswith("/command") else None
        if file_read or shell_budget is not None:
            request.headers["Accept-Encoding"] = "identity"
        response = await self._inner.handle_async_request(request)
        assert isinstance(response.stream, httpx.AsyncByteStream)
        if response.is_error:
            body = bytearray()
            try:
                # Error diagnostics are optional; never decode compressed errors or
                # buffer a build log using the much larger output-file allowance.
                if (
                    not self._redact_errors or response.status_code == 404
                ) and response.headers.get("content-encoding", "identity") == "identity":
                    async for chunk in response.stream:
                        if len(body) + len(chunk) > MAX_REFUSAL_BYTES:
                            body.clear()
                            break
                        body.extend(chunk)
            finally:
                await response.aclose()
            if self._redact_errors:
                # Execd's file API signals ordinary missing paths with this code.
                # Keep the code the harness needs and discard provider diagnostics.
                body[:] = _missing_file_body(body)
            headers = response.headers.copy()
            for name in ("content-length", "content-encoding", "transfer-encoding"):
                headers.pop(name, None)
            return httpx.Response(response.status_code, headers=headers, content=bytes(body))
        if (file_read or shell_budget is not None) and response.headers.get(
            "content-encoding", "identity"
        ) != "identity":
            await response.aclose()
            raise WorkspaceError("Sandbox file reads must use identity encoding")
        budget = shell_budget or _ReadBudget(self.read_limit if file_read else MAX_OUTPUT_BYTES)
        return httpx.Response(
            response.status_code,
            headers=response.headers,
            stream=_CappedStream(response.stream, budget),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


def _missing_file_body(body: bytearray) -> bytes:
    try:
        payload = json.loads(body)
    except ValueError:
        return b""
    if isinstance(payload, dict) and payload.get("code") == "FILE_NOT_FOUND":
        return b'{"code":"FILE_NOT_FOUND","message":"File not found"}'
    return b""


class _Sandbox:
    """One dispatch's workspace, transport, and cleanup for the job's sandbox."""

    def __init__(
        self,
        backend: WorkspaceBackend,
        transport: _CappedTransport,
        *,
        close: Callable[[], Awaitable[None]],
        purge: Callable[[], Awaitable[None]],
    ) -> None:
        self._files = Workspace(backend)
        self._transport = transport
        self._close = close
        self._purge = purge

    async def exists(self, path: str) -> bool:
        return await self._files.exists(path)

    async def write(self, path: str, content: str | bytes) -> None:
        await self._files.write_bytes(
            path, content.encode() if isinstance(content, str) else content
        )

    async def read_bytes(self, path: str, *, max_bytes: int = MAX_OUTPUT_BYTES) -> bytes:
        self._transport.read_limit = max_bytes
        # OpenSandbox's fallback makes multiple command requests for base64 chunks.
        # Share one budget across them, with room for encoding and command frames.
        shell_budget = _ReadBudget(2 * max_bytes + 128 * 1024)
        self._transport.shell_read_budget = shell_budget
        try:
            data = await self._files.read_bytes(path)
        except (OSError, WorkspaceError, SandboxException) as exc:
            if shell_budget.remaining < 0:
                raise _TooLarge from None
            # The OpenSandbox SDK wraps transport errors. Keep an oversized stream
            # on the terminal cleanup path even when it crosses those wrappers.
            cause = exc.__cause__
            while cause is not None:
                if isinstance(cause, _TooLarge):
                    raise _TooLarge from None
                cause = cause.__cause__
            raise
        finally:
            self._transport.read_limit = MAX_OUTPUT_BYTES
            self._transport.shell_read_budget = None
        if len(data) > max_bytes:
            raise _TooLarge
        return data

    async def close(self) -> None:
        await self._close()

    async def list_dir(self, path: str) -> Sequence[FileEntry]:
        return await self._files.list_dir(path)

    async def shell(self, command: str) -> tuple[int, str]:
        """Run one line of this module's own shell; its exit code and what it printed.

        Every line is built here from constants and the language's interpreter -
        the script itself is staged as a file, never interpolated.
        """
        result = await self._files.run(["sh", "-c", command])
        return result.exit_code, result.stdout + result.stderr

    async def purge(self) -> None:
        await self._purge()


def _open(resolved: ResolvedConnection, key: str, runtime: str | None, tenant: str) -> _Sandbox:
    from pydantic_ai_backends.workspaces import SandboxdWorkspace

    transport = _CappedTransport(httpx.AsyncHTTPTransport())
    client = httpx.AsyncClient(transport=transport, headers={"Accept-Encoding": "identity"})
    sandbox = SandboxdWorkspace(
        client=client,
        service_url=resolved.row.base_url or "",
        token=resolved.token,
        # One provider name per connection, as an agent's workspace uses, so a
        # session on one host is never read as one on another.
        provider=f"sandboxd:{resolved.row.id}",
        runtime=runtime or resolved.row.default_runtime,
        tenant=tenant,
        session_name=key,
    )
    backend = sandbox.backend()
    return _Sandbox(backend, transport, close=client.aclose, purge=backend.purge)


async def _find_open_sandbox(
    config: ConnectionConfig, metadata: dict[str, str], *, required: bool
) -> str | None:
    match: str | None = None
    gone = False
    manager = await SandboxManager.create(connection_config=config)
    try:
        page = 1
        while True:
            found = await manager.list_sandbox_infos(SandboxFilter(metadata=metadata, page=page))
            for info in found.sandbox_infos:
                tags = info.metadata or {}
                if any(tags.get(key) != value for key, value in metadata.items()):
                    continue
                if info.status.state.lower() in _GONE_STATES:
                    gone = True
                    continue
                if match is not None:
                    raise WorkspaceUnavailableError("Multiple OpenSandbox sessions match this job")
                match = info.id
            if not found.pagination.has_next_page:
                break
            page += 1
    finally:
        await manager.close()
    if match is None and (required or gone):
        raise WorkspaceUnavailableError("No live OpenSandbox session matches this job")
    return match


class _OpenSandboxLookupError(Exception):
    """A lookup failed before an eligible attempt submitted a create request."""


async def _open_opensandbox(
    resolved: ResolvedConnection,
    key: str,
    runtime: str | None,
    current: context.DispatchContext,
    timeout_seconds: float,
) -> _Sandbox:
    try:
        workspace = OpenSandboxWorkspace(
            server_url=resolved.row.base_url or "",
            api_key=SecretStr(resolved.token),
            image=runtime or resolved.row.default_runtime or "",
            secure_access=resolved.row.secure_access,
        )
    except ValueError:
        raise WorkspaceUnavailableError("The OpenSandbox connection is incomplete") from None
    metadata = {
        "agenticos-workflow-session": key,
        "agenticos-organization": str(current.organization_id),
        "agenticos-connection": str(resolved.row.id),
    }

    stack = AsyncExitStack()
    try:
        transport = _CappedTransport(httpx.AsyncHTTPTransport(), redact_errors=True)
        stack.push_async_callback(transport.aclose)
        config = workspace.connection(transport=transport)
        can_create = not current.resuming_wait and (
            current.attempt_no == 1 or current.previous_effect_not_started
        )
        try:
            sandbox_id = await _find_open_sandbox(config, metadata, required=not can_create)
        except OSError, httpx.HTTPError, SandboxException:
            if can_create:
                raise _OpenSandboxLookupError from None
            raise
        if sandbox_id is None:
            # An empty list cannot rule out a create that is still becoming visible.
            create_config = config.model_copy(
                update={"request_timeout": _OPEN_SANDBOX_READY_TIMEOUT}
            )
            created = await Sandbox.create(
                workspace.image,
                metadata=metadata,
                timeout=timedelta(seconds=max(600, math.ceil(timeout_seconds) + 300)),
                ready_timeout=_OPEN_SANDBOX_READY_TIMEOUT,
                secure_access=workspace.secure_access,
                connection_config=create_config,
            )
            sandbox_id = created.id
            await created.close()
        ref = WorkspaceRef(provider="opensandbox", id=sandbox_id)
        backend = workspace.backend(ref, transport=transport)
        stack.push_async_callback(backend.aclose)
    except BaseException:
        with anyio.CancelScope(shield=True):
            await stack.aclose()
        raise

    async def purge() -> None:
        try:
            await workspace.destroy(ref, transport=transport)
        except OSError, WorkspaceError, SandboxException, httpx.HTTPError:
            # The delete may have landed. Preserve the job outcome and let any
            # remaining sandbox expire under its provider TTL.
            logger.warning("Could not confirm removal of the OpenSandbox session")

    return _Sandbox(backend, transport, close=stack.aclose, purge=purge)


async def _launch(
    sandbox: _Sandbox,
    language: ScriptLanguage,
    code: str,
    args: dict[str, Any],
    inputs: list[tuple[str, bytes]],
    *,
    atomic_marker: bool,
) -> None:
    """Stage the job and claim its launch before starting the process."""
    await sandbox.write(f"{ROOT}/args.json", json.dumps(args))
    await sandbox.write(f"{ROOT}/{language.script}", code)
    await sandbox.write(f"{ROOT}/{language.runner_name}", language.runner)
    for name, data in inputs:
        await sandbox.write(f"{ROOT}/inputs/{name}", data)
    await sandbox.write(f"{ROOT}/started_at", datetime.now(UTC).isoformat())
    start = (
        f"nohup {language.interpreter} {language.runner_name} "
        "< /dev/null > log.txt 2>&1 & echo $! > job.pid"
    )
    if atomic_marker:
        # The atomic mkdir lets a later dispatch wait even if no PID was recorded.
        launch = f"if mkdir launch 2>/dev/null; then {start}; elif [ ! -d launch ]; then exit 1; fi"
    else:
        launch = f"{{ [ -f job.pid ] || ({start}); }}"
    exit_code, output = await sandbox.shell(f"cd {ROOT} && mkdir -p outputs && {launch}")
    if exit_code != 0:
        raise RuntimeError(f"Could not start the job: {output[:500]}")


class _TooLarge(Exception):
    """What the job left is over the bounds, measured before any of it was fetched."""


async def _measure(sandbox: _Sandbox) -> None:
    """Refuse a job's leftovers that are over the bounds before any of them is
    fetched into this worker's memory.

    Raises:
        _TooLarge: Too many outputs, too many bytes of them with the answer, or
            too long a log.
        RuntimeError: The sandbox could not measure them.
    """
    _exit, output = await sandbox.shell(_MEASURE)
    try:
        count, total, answer, log = (int(line) for line in output.split())
    except ValueError:
        raise RuntimeError(f"Could not measure the job's files: {output[:200]}") from None
    if count > MAX_OUTPUT_FILES or total + answer > MAX_OUTPUT_BYTES or log > MAX_LOG_BYTES:
        raise _TooLarge


async def _collect(sandbox: _Sandbox) -> tuple[dict[str, Any], bytes, list[tuple[str, bytes]]]:
    await _measure(sandbox)
    raw_answer = await sandbox.read_bytes(f"{ROOT}/result.json", max_bytes=MAX_OUTPUT_BYTES)
    answer = json.loads(raw_answer)
    total = len(raw_answer)
    log = (
        await sandbox.read_bytes(f"{ROOT}/log.txt", max_bytes=MAX_LOG_BYTES)
        if await sandbox.exists(f"{ROOT}/log.txt")
        else b""
    )
    produced: list[tuple[str, bytes]] = []
    for entry in await sandbox.list_dir(f"{ROOT}/outputs"):
        if entry.is_dir:
            continue
        if len(produced) >= MAX_OUTPUT_FILES or (
            entry.size is not None and entry.size > MAX_OUTPUT_BYTES - total
        ):
            raise _TooLarge
        data = await sandbox.read_bytes(entry.path, max_bytes=MAX_OUTPUT_BYTES - total)
        total += len(data)
        produced.append((entry.path.rsplit("/", 1)[-1], data))
    return answer, log, produced


def _too_large(language: ScriptLanguage) -> Failed:
    return files.failed(
        f"{language.code_prefix}_OUTPUT_TOO_LARGE",
        f"The script wrote more than {MAX_OUTPUT_FILES} files or {MAX_OUTPUT_BYTES} bytes, "
        f"or printed more than {MAX_LOG_BYTES} bytes",
    )


async def _started(sandbox: _Sandbox) -> datetime:
    return datetime.fromisoformat(
        (await sandbox.read_bytes(f"{ROOT}/started_at", max_bytes=128)).decode().strip()
    )


async def _finished(sandbox: _Sandbox) -> datetime:
    # The marker's modification time also works for jobs launched by older workers.
    exit_code, output = await sandbox.shell(_COMPLETED_AT)
    if exit_code == 0:
        try:
            timestamp, offset = output.strip().rsplit(" ", 1)
            return datetime.fromisoformat(timestamp + offset)
        except ValueError:
            pass
    raise RuntimeError("Could not read the script's completion time")


async def _inputs(refs: tuple[FileRef, ...]) -> list[tuple[str, bytes]] | Failed:
    staged: list[tuple[str, bytes]] = []
    total = 0
    for index, ref in enumerate(refs):
        stored = await files.load(ref, max_bytes=MAX_INPUT_BYTES)
        if isinstance(stored, Failed):
            return stored
        total += len(stored.data)
        if total > MAX_INPUT_BYTES:
            return files.failed(
                files.FILE_TOO_LARGE,
                f"The input files come to more than {MAX_INPUT_BYTES} bytes",
                max_bytes=MAX_INPUT_BYTES,
            )
        name = (stored.filename or f"input-{index}").replace("/", "_")
        staged.append((f"{index:02d}-{name}", stored.data))
    return staged


def _start_refusal(exc: httpx.HTTPStatusError) -> str | None:
    """A controlled diagnosis for a failed session start; never expose host output."""
    if exc.response.status_code != 502 or not exc.request.url.path.endswith("/sessions"):
        return None
    detail = ""
    if len(exc.response.content) <= MAX_REFUSAL_BYTES:
        try:
            body = exc.response.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and isinstance(body.get("detail"), str):
            detail = body["detail"].lower()
    if "permission denied" in detail or "eacces" in detail:
        return "Check the sandbox host's workspace directory permissions."
    if "build" in detail and ("failed" in detail or "could not" in detail):
        return "Check the sandbox host's runtime image build."
    return "Check the sandbox host's logs for the startup failure."


def _unreachable(*, effect_not_started: bool = False) -> Failed:
    failure = files.failed(
        "SANDBOX_UNREACHABLE", "The sandbox host could not be reached", retryable=True
    )
    return Failed(error=failure.error, effect_not_started=effect_not_started)


async def run_job(
    language: ScriptLanguage,
    *,
    code: str,
    timeout_seconds: float,
    connection_id: UUID | None,
    runtime: str | None,
    args: dict[str, Any],
    input_files: tuple[FileRef, ...],
) -> JobResult | Waiting | Failed:
    """Launch the step's job, check on it, or collect what it finished with."""
    current = context.current()
    try:
        resolved = await _connection(current.auth, connection_id)
    except AppException as exc:
        return files.failed("SANDBOX_UNAVAILABLE", exc.message)
    if resolved.kind not in _SUPPORTED_KINDS:
        return files.failed("SANDBOX_UNAVAILABLE", _UNSUPPORTED_HOST)
    key = session_key(current.idempotency_key)
    waiting = Waiting(reason="retry_backoff", resume_token=str(current.node_run_id))
    sandbox: _Sandbox | None = None
    opensandbox = resolved.kind == "opensandbox"
    try:
        try:
            if opensandbox:
                sandbox = await _open_opensandbox(resolved, key, runtime, current, timeout_seconds)
            else:
                sandbox = _open(resolved, key, runtime, str(current.organization_id))
            launched = await sandbox.exists(f"{ROOT}/job.pid") or (
                opensandbox and await sandbox.exists(f"{ROOT}/launch")
            )
            if not launched:
                inputs = await _inputs(input_files)
                if isinstance(inputs, Failed):
                    if opensandbox:
                        await sandbox.purge()
                    return inputs
                await _launch(sandbox, language, code, args, inputs, atomic_marker=opensandbox)
                return waiting
            deadline = await _started(sandbox) + timedelta(seconds=timeout_seconds)
            checked_at = datetime.now(UTC)
            done = await sandbox.exists(f"{ROOT}/done")
            if done:
                expired = datetime.now(UTC) > deadline and await _finished(sandbox) > deadline
            else:
                expired = checked_at > deadline
            if expired:
                await sandbox.purge()
                return files.failed(
                    f"{language.code_prefix}_SANDBOX_TIMEOUT",
                    f"The script ran longer than {timeout_seconds:g} seconds and was stopped",
                )
            if not done:
                return waiting
            answer, log, produced = await _collect(sandbox)
        except _OpenSandboxLookupError:
            return _unreachable(effect_not_started=True)
        except _TooLarge:
            assert sandbox is not None
            await sandbox.purge()
            return _too_large(language)
        except (OSError, RuntimeError, WorkspaceError, httpx.HTTPError, SandboxException) as exc:
            refusal = (
                _start_refusal(exc)
                if not opensandbox and isinstance(exc, httpx.HTTPStatusError)
                else None
            )
            if refusal is not None:
                logger.warning(
                    "The sandbox host could not start a script step's sandbox: %s", refusal
                )
                return files.failed(
                    "SANDBOX_START_FAILED",
                    f"The sandbox host answered but could not start the sandbox: {refusal}",
                    retryable=True,
                )
            # The host went away mid-conversation, or refused a write: nothing about
            # the job is known to have changed, and the next dispatch checks again.
            if opensandbox:
                return _unreachable()
            logger.warning("A sandbox script step could not reach its host: %s", exc)
            return _unreachable()

        ok = answer.get("ok")
        async with files.saved_batch() as batch:
            try:
                log_file = await batch.save(log, content_type="text/plain", filename="log.txt")
                outputs = (
                    [
                        await batch.save(data, content_type=files.sniff(data), filename=name)
                        for name, data in produced
                    ]
                    if ok
                    else []
                )
            except WorkflowFileQuotaError:
                if opensandbox:
                    await sandbox.purge()
                raise
            await sandbox.purge()
        if not ok:
            if answer.get("not_json"):
                return files.failed(
                    f"{language.code_prefix}_OUTPUT_NOT_JSON",
                    f"The script's result is a {answer.get('error')}, which is not a JSON value",
                )
            return files.failed(
                f"{language.code_prefix}_ERROR", f"The script failed: {answer.get('error')}"
            )
        return JobResult(
            result=answer.get("result"),
            stdout_tail=log.decode("utf-8", errors="replace")[-LOG_TAIL_CHARS:],
            log_file=log_file,
            output_files=tuple(outputs),
        )
    finally:
        if sandbox is not None:
            with anyio.CancelScope(shield=True):
                await sandbox.close()
