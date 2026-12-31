"""Sandbox sessions and durable dispatches for workflow script steps."""

import os
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch
from uuid import uuid4

import anyio
import httpx
import pytest
from opensandbox import Sandbox, SandboxManager
from opensandbox.adapters.filesystem_adapter import FilesystemAdapter
from opensandbox.exceptions import SandboxApiException, SandboxException
from opensandbox.models.sandboxes import SandboxEndpoint
from pydantic import SecretStr
from pydantic_ai.workspaces import (
    CommandResult,
    FileEntry,
    WorkspaceError,
    WorkspaceUnavailableError,
)

from app.agents.capabilities.sandbox._opensandbox import OpenSandboxWorkspace
from app.db.models.sandbox_connection import SandboxConnection
from app.services.authz.types import Credential, Execution, Principal
from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
from app.services.workflow_execution.context import DispatchContext, dispatching_as
from app.services.workflow_execution.exceptions import WorkflowFileQuotaError
from app.workflows.contracts.io import FileRef
from app.workflows.contracts.results import Completed, Failed, Waiting
from app.workflows.nodes import _sandbox_job as job
from app.workflows.nodes.code_javascript_sandbox import _handler as javascript
from app.workflows.nodes.code_python_sandbox import _handler as python
from app.workflows.nodes.code_python_sandbox._handler import PYTHON

pytestmark = pytest.mark.anyio


@pytest.fixture
def session() -> tuple[job._Sandbox, MagicMock, MagicMock]:
    backend = MagicMock(purge=AsyncMock())
    files = MagicMock(
        exists=AsyncMock(return_value=True),
        write_bytes=AsyncMock(),
        read_bytes=AsyncMock(return_value=b"data"),
        list_dir=AsyncMock(return_value=[FileEntry(name="a", path="/a", is_dir=False, size=1)]),
        run=AsyncMock(return_value=CommandResult(exit_code=3, stdout="out ", stderr="err")),
    )
    with patch.object(job, "Workspace", return_value=files):
        return (
            job._Sandbox(
                backend,
                job._CappedTransport(httpx.MockTransport(lambda _: httpx.Response(200))),
                close=AsyncMock(),
                purge=backend.purge,
            ),
            files,
            backend,
        )


async def test_files_and_commands_go_through_the_workspace(session) -> None:
    sandbox, files, _backend = session

    assert await sandbox.exists("/a") is True
    await sandbox.write("/t", "text")
    await sandbox.write("/b", b"\x00")
    assert await sandbox.read_bytes("/a") == b"data"
    assert [entry.path for entry in await sandbox.list_dir("/")] == ["/a"]

    assert [call.args for call in files.write_bytes.await_args_list] == [
        ("/t", b"text"),
        ("/b", b"\x00"),
    ]


async def test_a_line_runs_under_sh_and_answers_both_streams(session) -> None:
    """Under `sh -c` as an argument list: the line is this module's own, and no
    shell flag is needed to run it."""
    sandbox, files, _backend = session

    assert await sandbox.shell("echo hi") == (3, "out err")
    files.run.assert_awaited_once_with(["sh", "-c", "echo hi"])


async def test_purging_gives_the_session_back(session) -> None:
    sandbox, _files, backend = session

    await sandbox.purge()

    backend.purge.assert_awaited_once_with()


async def test_a_growing_native_read_stops_before_the_rest_of_the_stream_is_consumed() -> None:
    class Growing(httpx.AsyncByteStream):
        def __init__(self) -> None:
            self.chunks_read = 0
            self.closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(100):
                self.chunks_read += 1
                yield b"abcd"

        async def aclose(self) -> None:
            self.closed = True

    growing = Growing()
    transport = job._CappedTransport(
        httpx.MockTransport(lambda _: httpx.Response(200, stream=growing))
    )
    transport.read_limit = 6
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(job._TooLarge):
            await client.post("https://sandbox.example/sessions/job/files/read")
    assert growing.chunks_read == 2
    assert growing.closed


async def test_the_sandbox_client_is_closed_when_the_attempt_ends(session) -> None:
    sandbox, _files, _backend = session
    await sandbox.close()
    sandbox._close.assert_awaited_once()


@pytest.mark.security
async def test_a_native_file_at_the_exact_byte_limit_is_returned_and_other_requests_keep_their_budget() -> (
    None
):
    transport = job._CappedTransport(
        httpx.MockTransport(lambda _: httpx.Response(200, content=b"data"))
    )
    transport.read_limit = 4
    async with httpx.AsyncClient(transport=transport) as client:
        response = await client.post("https://sandbox.example/sessions/job/files/read")
        assert response.content == b"data"
        transport.read_limit = 0
        metadata = await client.post("https://sandbox.example/sessions/job/files/stat")
        assert metadata.content == b"data"


@pytest.mark.security
async def test_a_compressed_sandbox_download_is_rejected_and_closed() -> None:
    response = httpx.Response(
        200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"")
    )
    transport = job._CappedTransport(httpx.MockTransport(lambda _: response))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(WorkspaceError, match="must use identity encoding"):
            await client.get("https://sandbox.example/proxy/files/download")
        assert response.is_closed


@pytest.mark.security
async def test_a_shell_fallback_read_still_obeys_the_remaining_file_budget(session) -> None:
    sandbox, _files, _backend = session
    with pytest.raises(job._TooLarge):
        await sandbox.read_bytes("/a", max_bytes=3)


@pytest.mark.security
@pytest.mark.parametrize("cause", [job._TooLarge(), OSError("download failed")])
async def test_a_wrapped_download_error_preserves_the_size_limit(session, cause: Exception) -> None:
    sandbox, workspace, _backend = session
    sdk_error = SandboxException("SDK download failed")
    sdk_error.__cause__ = cause
    workspace_error = WorkspaceUnavailableError("Workspace download failed")
    workspace_error.__cause__ = sdk_error
    workspace.read_bytes.side_effect = workspace_error
    expected = job._TooLarge if isinstance(cause, job._TooLarge) else WorkspaceUnavailableError
    with pytest.raises(expected):
        await sandbox.read_bytes("/output")
    assert sandbox._transport.shell_read_budget is None


async def test_outputs_added_after_measurement_are_refused_before_their_bytes_are_read(
    session, monkeypatch
) -> None:
    sandbox, files, _backend = session
    files.read_bytes.side_effect = lambda path: (
        b'{"ok":true}' if path.endswith("result.json") else b""
    )
    monkeypatch.setattr(job, "MAX_OUTPUT_FILES", 0)
    with patch.object(job, "_measure", new=AsyncMock()), pytest.raises(job._TooLarge):
        await job._collect(sandbox)
    assert [call.args[0] for call in files.read_bytes.await_args_list] == [
        f"{job.ROOT}/result.json",
        f"{job.ROOT}/log.txt",
    ]


def _answered(status: int, body: bytes, path: str = "/sessions") -> httpx.HTTPStatusError:
    request = httpx.Request("POST", f"http://sandboxd:8080{path}")
    response = httpx.Response(status, content=body, request=request)
    return httpx.HTTPStatusError("refused", request=request, response=response)


async def _run_against(error: Exception) -> Failed:
    current = MagicMock(idempotency_key="key", node_run_id="run", organization_id="org")
    with (
        patch.object(job.context, "current", return_value=current),
        patch.object(job, "_connection", new=AsyncMock(return_value=MagicMock(kind="docker"))),
        patch.object(job, "_open", side_effect=error),
    ):
        failed = await job.run_job(
            PYTHON,
            code="1",
            timeout_seconds=1,
            connection_id=None,
            runtime=None,
            args={},
            input_files=(),
        )
    assert isinstance(failed, Failed)
    return failed


async def test_a_host_start_failure_has_a_safe_diagnosis(caplog) -> None:
    """A 502 from opening a session carries the cause; reporting it as unreachable hid it."""
    cause = "Could not start sandbox: [Errno 13] Permission denied: '/tmp/ws/key'"
    failed = await _run_against(_answered(502, f'{{"detail": "{cause}"}}'.encode()))
    assert failed.error.code == "SANDBOX_START_FAILED"
    assert "workspace directory permissions" in failed.error.message
    assert cause not in failed.error.message
    assert cause.split("'")[1] not in caplog.text
    assert failed.error.retryable


async def test_a_long_refusal_uses_a_controlled_message() -> None:
    failed = await _run_against(_answered(502, b'{"detail": "' + b"x" * 5000 + b'"}'))
    assert "Check the sandbox host's logs" in failed.error.message
    assert "x" * 50 not in failed.error.message


@pytest.mark.parametrize(
    "error",
    [
        _answered(503, b'{"detail": "draining"}'),
        _answered(502, b'{"detail": "gone"}', path="/sessions/abc/run"),
        httpx.ConnectError("refused"),
    ],
)
async def test_anything_else_is_still_a_host_that_could_not_be_reached(error: Exception) -> None:
    failed = await _run_against(error)
    assert failed.error.code == "SANDBOX_UNREACHABLE"
    assert failed.error.retryable


@pytest.mark.parametrize(
    "body", [b"<html>Bad Gateway</html>", b"[]", b'{"detail":""}', b"x" * 20000]
)
async def test_an_unstructured_start_failure_keeps_the_startup_code(body: bytes) -> None:
    failed = await _run_against(_answered(502, body))
    assert failed.error.code == "SANDBOX_START_FAILED"
    assert "Check the sandbox host's logs" in failed.error.message


@pytest.mark.parametrize(
    "detail", ["image build failed: token=secret", "password=secret /host/private\\file"]
)
async def test_host_diagnostics_stay_out_of_the_result_and_log(detail: str, caplog) -> None:
    import json

    failed = await _run_against(_answered(502, json.dumps({"detail": detail}).encode()))
    assert "secret" not in failed.error.message
    assert "secret" not in caplog.text


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
async def test_error_bodies_are_bounded_before_parsing_and_always_closed(encoding: str) -> None:
    class Growing(httpx.AsyncByteStream):
        chunks_read = 0
        closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(100):
                self.chunks_read += 1
                yield b"x" * 4096

        async def aclose(self) -> None:
            self.closed = True

    stream = Growing()
    transport = job._CappedTransport(
        httpx.MockTransport(
            lambda _: httpx.Response(
                502,
                headers={"content-encoding": encoding, "content-length": "409600"},
                stream=stream,
            )
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        response = await client.post("http://sandboxd:8080/sessions")
    assert response.status_code == 502
    assert response.content == b""
    assert stream.chunks_read <= 5
    assert stream.closed


async def test_a_small_error_body_is_available_for_classification() -> None:
    transport = job._CappedTransport(
        httpx.MockTransport(
            lambda _: httpx.Response(
                502, json={"detail": "Permission denied"}, headers={"retry-after": "5"}
            )
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        response = await client.post("http://sandboxd:8080/sessions")
    assert response.json() == {"detail": "Permission denied"}
    assert response.headers["retry-after"] == "5"


@pytest.mark.security
async def test_opensandbox_missing_path_keeps_its_code_without_provider_diagnostics() -> None:
    transport = job._CappedTransport(
        httpx.MockTransport(
            lambda _: httpx.Response(
                404, json={"code": "FILE_NOT_FOUND", "message": "sensitive diagnostic"}
            )
        ),
        redact_errors=True,
    )
    workspace = OpenSandboxWorkspace(
        server_url="https://sandbox.example", api_key=SecretStr("host-bound-key"), image="script"
    )
    adapter = FilesystemAdapter(
        workspace.connection(transport=transport),
        SandboxEndpoint(endpoint="sandbox.example/proxy"),
    )
    try:
        with pytest.raises(SandboxApiException) as error:
            await adapter.get_file_info([f"{job.ROOT}/job.pid"])
        assert error.value.error.code == "FILE_NOT_FOUND"
        assert "sensitive diagnostic" not in str(error.value)
    finally:
        await transport.aclose()


@pytest.mark.security
@pytest.mark.parametrize(
    "body", [b"private host details", b'{"code":"OTHER","message":"private host details"}']
)
async def test_opensandbox_strips_unrecognized_not_found_diagnostics(body: bytes) -> None:
    transport = job._CappedTransport(
        httpx.MockTransport(lambda _: httpx.Response(404, content=body)), redact_errors=True
    )
    async with httpx.AsyncClient(transport=transport) as client:
        response = await client.get("https://sandbox.example/proxy/files/info")
    assert response.status_code == 404
    assert response.content == b""


@pytest.fixture(params=["python", "javascript"])
def script(request):
    if request.param == "python":
        return python, python.PythonSandboxConfig, python.PythonSandboxInput, python.PYTHON
    return (
        javascript,
        javascript.JavaScriptSandboxConfig,
        javascript.JavaScriptSandboxInput,
        javascript.JAVASCRIPT,
    )


@pytest.fixture
def open_job(monkeypatch, tmp_path):
    tenant, host = uuid4(), uuid4()
    auth = Principal(
        user_id=uuid4(),
        organization_id=tenant,
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    current = DispatchContext(
        organization_id=tenant,
        workflow_run_id=uuid4(),
        node_run_id=uuid4(),
        node_instance_id=uuid4(),
        attempt_no=1,
        auth=auth,
        resumed_agent_run_id=None,
        idempotency_key="stable-operation-key",
    )
    resolved = ResolvedConnection(
        SandboxConnection(
            id=host,
            organization_id=tenant,
            kind="opensandbox",
            base_url="https://sandbox.example",
            default_runtime="script-default",
            secure_access=True,
        ),
        "host-bound-key",
    )
    resolve = AsyncMock(return_value=resolved)
    monkeypatch.setattr(SandboxConnectionService, "resolve", resolve)
    monkeypatch.setattr(job, "get_worker_db_context", MagicMock())
    remote_files: dict[str, bytes] = {}
    records = []
    handles = []
    launches = []

    def page(_filter):
        return SimpleNamespace(
            sandbox_infos=list(records), pagination=SimpleNamespace(has_next_page=False)
        )

    manager = MagicMock(list_sandbox_infos=AsyncMock(side_effect=page), kill_sandbox=AsyncMock())
    manager.close = AsyncMock()
    monkeypatch.setattr(SandboxManager, "create", AsyncMock(return_value=manager))

    async def create(_image, *, metadata, **_kwargs):
        records.append(
            SimpleNamespace(
                id="remote-id", metadata=metadata, status=SimpleNamespace(state="Running")
            )
        )
        return MagicMock(id="remote-id", close=AsyncMock())

    create_sandbox = AsyncMock(side_effect=create)
    monkeypatch.setattr(Sandbox, "create", create_sandbox)

    async def shell(command: list[str], **_options: object) -> CommandResult:
        line: str = command[-1]
        if line == job._COMPLETED_AT:
            stat = await anyio.run_process(["sh", "-c", line.replace(job.ROOT, ".")], cwd=tmp_path)
            return CommandResult(exit_code=0, stdout=stat.stdout.decode(), stderr="")
        if "nohup" in line:
            launches.append(line)
            if "mkdir launch" in line:
                remote_files[f"{job.ROOT}/launch"] = b""
            remote_files[f"{job.ROOT}/job.pid"] = b"123"
        stdout = "1 8 36 10" if line == job._MEASURE else ""
        return CommandResult(exit_code=0, stdout=stdout, stderr="")

    real_backend = OpenSandboxWorkspace.backend

    def backend(workspace, ref, *, transport):
        async def read(path):
            if path == f"{job.ROOT}/outputs/growing.txt":
                adapter = FilesystemAdapter(
                    workspace.connection(transport=transport),
                    SandboxEndpoint(endpoint="sandbox.example/proxy"),
                )
                return await adapter.read_bytes(path)
            return remote_files[path]

        handle = real_backend(workspace, ref, transport=transport)
        monkeypatch.setattr(handle, "exists", AsyncMock(side_effect=remote_files.__contains__))
        monkeypatch.setattr(handle, "write_bytes", AsyncMock(side_effect=remote_files.__setitem__))
        monkeypatch.setattr(handle, "read_bytes", AsyncMock(side_effect=read))
        monkeypatch.setattr(
            handle,
            "list_dir",
            AsyncMock(
                return_value=[
                    FileEntry(
                        name="out.txt", path=f"{job.ROOT}/outputs/out.txt", is_dir=False, size=8
                    )
                ]
            ),
        )
        monkeypatch.setattr(handle, "run", AsyncMock(side_effect=shell))
        monkeypatch.setattr(handle, "aclose", AsyncMock())
        handles.append(handle)
        return handle

    monkeypatch.setattr(OpenSandboxWorkspace, "backend", backend)
    input_ref = FileRef(file_id=uuid4(), content_type="text/plain", byte_size=2)
    load = AsyncMock(return_value=job.files.StoredFile(b"in", "text/plain", "named.txt"))
    monkeypatch.setattr(job.files, "load", load)

    async def save(data, *, content_type, filename):
        return FileRef(file_id=uuid4(), content_type=content_type, byte_size=len(data))

    save_file = AsyncMock(side_effect=save)
    monkeypatch.setattr(job.files, "save", save_file)
    return SimpleNamespace(
        current=current,
        connection_id=host,
        remote_files=remote_files,
        records=records,
        handles=handles,
        launches=launches,
        manager=manager,
        resolve=resolve,
        create=create_sandbox,
        input_ref=input_ref,
        load=load,
        save=save_file,
    )


async def _dispatch(
    open_job, script, attempt, *, resuming_wait=False, previous_effect_not_started=False
):
    module, config_model, input_model, _ = script
    config = config_model(
        code="script",
        connection_id=open_job.connection_id,
        timeout_seconds=301.25,
        runtime="bare-image" if module is javascript else None,
    )
    with dispatching_as(
        replace(
            open_job.current,
            attempt_no=attempt,
            resuming_wait=resuming_wait,
            previous_effect_not_started=previous_effect_not_started,
        )
    ):
        return await module.handle(config, input_model(args={"a": 1}, files=(open_job.input_ref,)))


@pytest.mark.parametrize("use_default", [False, True])
async def test_opensandbox_scripts_publish_with_an_org_connection(
    open_job, script, use_default: bool
) -> None:
    module, config_model, _, _ = script
    connection_id = None if use_default else open_job.connection_id
    assert (
        await module.check_resources(
            MagicMock(),
            open_job.current.auth,
            config_model(code="script", connection_id=connection_id),
        )
        == []
    )
    open_job.resolve.assert_awaited_once_with(open_job.current.auth, connection_id)


@pytest.mark.parametrize("lose_delete_response", [False, True])
async def test_opensandbox_script_reattaches_across_dispatches(
    open_job, script, lose_delete_response: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, _, _, language = script
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    first = open_job.handles[0]
    assert open_job.remote_files[f"{job.ROOT}/{language.runner_name}"] == language.runner.encode()
    assert open_job.remote_files[f"{job.ROOT}/inputs/00-named.txt"] == b"in"
    assert "< /dev/null" in open_job.launches[0]
    assert len(open_job.records[0].metadata) == 3
    assert set(open_job.records[0].metadata.values()) == {
        job.session_key(open_job.current.idempotency_key),
        str(open_job.current.organization_id),
        str(open_job.connection_id),
    }
    create = open_job.create.await_args
    assert create.args == (("bare-image" if module is javascript else "script-default"),)
    assert create.kwargs["timeout"] == timedelta(seconds=602)
    assert create.kwargs["ready_timeout"] == timedelta(seconds=120)
    assert create.kwargs["secure_access"] is True
    connection = create.kwargs["connection_config"]
    assert connection.api_key == "host-bound-key"
    assert connection.use_server_proxy
    assert connection.request_timeout == timedelta(seconds=120)
    first.aclose.assert_awaited_once()

    lookup = open_job.manager.list_sandbox_infos
    get_page = lookup.side_effect
    lookup.reset_mock()
    first_page = SimpleNamespace(sandbox_infos=[], pagination=SimpleNamespace(has_next_page=True))
    lookup.side_effect = [first_page, get_page(None)]
    assert isinstance(await _dispatch(open_job, script, 2, resuming_wait=True), Waiting)
    assert [request.args[0].page for request in lookup.await_args_list] == [1, 2]
    assert all(
        request.args[0].metadata == open_job.records[0].metadata
        for request in lookup.await_args_list
    )
    lookup.side_effect = get_page
    assert open_job.handles[1] is not first
    assert open_job.handles[1].ref == first.ref
    open_job.handles[1].aclose.assert_awaited_once()
    open_job.manager.kill_sandbox.assert_not_awaited()

    open_job.remote_files.update(
        {
            f"{job.ROOT}/done": b"done",
            f"{job.ROOT}/result.json": b'{"ok":true,"result":{"answer":42}}',
            f"{job.ROOT}/log.txt": b"script log",
            f"{job.ROOT}/outputs/out.txt": b"artifact",
        }
    )
    discard = AsyncMock()
    monkeypatch.setattr(job.files.SavedFileBatch, "discard", discard)
    if lose_delete_response:

        async def delete_without_reply(_sandbox_id: str) -> None:
            open_job.records.clear()
            open_job.remote_files.clear()
            raise httpx.ReadTimeout("delete response lost")

        open_job.manager.kill_sandbox.side_effect = delete_without_reply

    result = await _dispatch(open_job, script, 3, resuming_wait=True)
    assert isinstance(result, Completed)
    discard.assert_not_awaited()
    if lose_delete_response:
        assert not open_job.records
    assert result.output.result == {"answer": 42}
    assert result.output.stdout_tail == "script log"
    assert result.output.log_file.byte_size == 10
    assert result.output.output_files[0].byte_size == 8
    assert open_job.save.await_args_list == [
        call(b"script log", content_type="text/plain", filename="log.txt"),
        call(b"artifact", content_type="text/plain", filename="out.txt"),
    ]
    assert len(open_job.launches) == 1
    open_job.load.assert_awaited_once()
    open_job.create.assert_awaited_once()
    open_job.handles[2].aclose.assert_awaited_once()
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")


@pytest.mark.security
@pytest.mark.parametrize(
    "lookup", ["missing", "wrong_tenant", "wrong_connection", "deleting", "multiple", "exception"]
)
async def test_opensandbox_poll_refuses_unverified_sandboxes(
    open_job, script, lookup, caplog
) -> None:
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    record = open_job.records.pop()
    if lookup in {"wrong_tenant", "wrong_connection"}:
        value = (
            open_job.current.organization_id if lookup == "wrong_tenant" else open_job.connection_id
        )
        record.metadata = {
            key: str(uuid4()) if tag == str(value) else tag for key, tag in record.metadata.items()
        }
        open_job.records.append(record)
    elif lookup == "deleting":
        record.status.state = "Deleting"
        open_job.records.append(record)
    elif lookup == "multiple":
        open_job.records.extend(
            [
                record,
                SimpleNamespace(id="another-id", metadata=record.metadata, status=record.status),
            ]
        )
    elif lookup == "exception":
        open_job.manager.list_sandbox_infos.side_effect = SandboxException("sensitive diagnostic")

    failed = await _dispatch(open_job, script, 2, resuming_wait=True)
    assert isinstance(failed, Failed)
    assert failed.error.code == "SANDBOX_UNREACHABLE"
    assert failed.error.retryable
    assert "sensitive diagnostic" not in failed.error.message
    assert "sensitive diagnostic" not in caplog.text
    assert len(open_job.handles) == 1
    open_job.create.assert_awaited_once()
    open_job.manager.kill_sandbox.assert_not_awaited()


async def test_opensandbox_marker_without_pid_waits_until_timeout(open_job, script) -> None:
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    del open_job.remote_files[f"{job.ROOT}/job.pid"]
    assert f"{job.ROOT}/launch" in open_job.remote_files
    assert isinstance(await _dispatch(open_job, script, 2, resuming_wait=True), Waiting)

    open_job.remote_files[f"{job.ROOT}/started_at"] = (
        (datetime.now(UTC) - timedelta(minutes=10)).isoformat().encode()
    )
    failed = await _dispatch(open_job, script, 3, resuming_wait=True)
    assert isinstance(failed, Failed)
    assert failed.error.code == f"{script[3].code_prefix}_SANDBOX_TIMEOUT"
    assert len(open_job.launches) == 1
    open_job.create.assert_awaited_once()
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")


@pytest.mark.parametrize("initially_visible", [False, True])
async def test_opensandbox_recovers_a_created_session_after_losing_the_create_response(
    open_job, script, initially_visible: bool
) -> None:
    create = open_job.create.side_effect

    async def lose_response(image: str, **kwargs: object) -> None:
        await create(image, **kwargs)
        raise httpx.ReadTimeout("response lost after creation")

    open_job.create.side_effect = lose_response
    failed = await _dispatch(open_job, script, 1)
    assert isinstance(failed, Failed)
    assert failed.error.code == "SANDBOX_UNREACHABLE"
    assert failed.error.retryable
    assert not failed.effect_not_started
    assert not open_job.handles

    attempt = 2
    if not initially_visible:
        record = open_job.records.pop()
        failed = await _dispatch(open_job, script, attempt)
        assert isinstance(failed, Failed)
        assert failed.error.retryable
        assert not failed.effect_not_started
        open_job.create.assert_awaited_once()
        open_job.records.append(record)
        attempt += 1

    assert isinstance(await _dispatch(open_job, script, attempt), Waiting)
    assert open_job.handles[0].ref.id == "remote-id"
    assert len(open_job.launches) == 1
    open_job.create.assert_awaited_once()


async def test_opensandbox_retry_creates_after_a_failed_lookup_before_creation(
    open_job, script
) -> None:
    lookup = open_job.manager.list_sandbox_infos
    page = lookup.side_effect
    lookup.side_effect = SandboxException("list response lost")
    failed = await _dispatch(open_job, script, 1)
    assert isinstance(failed, Failed)
    assert failed.error.retryable
    assert failed.effect_not_started
    open_job.create.assert_not_awaited()

    lookup.side_effect = page
    assert isinstance(
        await _dispatch(open_job, script, 2, previous_effect_not_started=failed.effect_not_started),
        Waiting,
    )
    assert len(open_job.records) == len(open_job.launches) == 1


async def test_opensandbox_incomplete_connection_fails_before_creating_a_session(
    open_job, script
) -> None:
    open_job.resolve.return_value.row.base_url = None

    failed = await _dispatch(open_job, script, 1)

    assert isinstance(failed, Failed)
    assert failed.error.code == "SANDBOX_UNREACHABLE"
    open_job.manager.list_sandbox_infos.assert_not_awaited()
    open_job.create.assert_not_awaited()


async def test_opensandbox_discards_the_session_when_an_input_cannot_be_staged(
    open_job, script
) -> None:
    failure = job.files.failed(job.files.FILE_TOO_LARGE, "The input file is too large")
    open_job.load.return_value = failure

    assert await _dispatch(open_job, script, 1) is failure

    assert open_job.launches == []
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")
    open_job.handles[0].aclose.assert_awaited_once()


@pytest.mark.parametrize(("exit_code", "stdout"), [(1, ""), (0, "invalid timestamp")])
async def test_an_unreadable_completion_time_cannot_confirm_the_job_met_its_deadline(
    session, exit_code: int, stdout: str
) -> None:
    sandbox, workspace, _backend = session
    workspace.run.return_value = CommandResult(exit_code=exit_code, stdout=stdout, stderr="")

    with pytest.raises(RuntimeError, match="Could not read the script's completion time"):
        await job._finished(sandbox)


@pytest.mark.parametrize("late", [False, True])
async def test_opensandbox_checks_the_completion_time_when_polled_after_the_deadline(
    open_job, script, late: bool, tmp_path: Path
) -> None:
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    started = datetime.now(UTC) - timedelta(minutes=10)
    deadline = started + timedelta(seconds=301.25)
    finished = deadline + timedelta(milliseconds=1 if late else -1)
    marker = tmp_path / "done"
    marker.write_text("done")
    # Run the actual stat command against the same marker as the remote job.
    os.utime(marker, (finished.timestamp(), finished.timestamp()))
    open_job.remote_files.update(
        {
            f"{job.ROOT}/started_at": started.isoformat().encode(),
            f"{job.ROOT}/done": b"done",
            f"{job.ROOT}/result.json": b'{"ok":true,"result":42}',
            f"{job.ROOT}/outputs/out.txt": b"artifact",
        }
    )
    result = await _dispatch(open_job, script, 2, resuming_wait=True)
    if late:
        assert isinstance(result, Failed)
        assert result.error.code == f"{script[3].code_prefix}_SANDBOX_TIMEOUT"
        open_job.save.assert_not_awaited()
    else:
        assert isinstance(result, Completed)
        assert result.output.result == 42
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")


async def test_opensandbox_script_failure_saves_the_log_and_destroys_the_session(
    open_job, script
) -> None:
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    open_job.remote_files.update(
        {
            f"{job.ROOT}/done": b"done",
            f"{job.ROOT}/result.json": b'{"ok":false,"error":"script failed"}',
            f"{job.ROOT}/log.txt": b"script log",
            f"{job.ROOT}/outputs/out.txt": b"artifact",
        }
    )
    failed = await _dispatch(open_job, script, 2)
    assert isinstance(failed, Failed)
    assert failed.error.code == f"{script[3].code_prefix}_ERROR"
    open_job.save.assert_awaited_once_with(
        b"script log", content_type="text/plain", filename="log.txt"
    )
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")
    open_job.handles[1].aclose.assert_awaited_once()


@pytest.mark.parametrize(
    ("ok", "rejected_file", "cleanup_fails"),
    [(False, "log.txt", False), (True, "out.txt", False), (True, "log.txt", True)],
)
async def test_opensandbox_purges_a_finished_job_when_a_file_exceeds_storage_quota(
    open_job, script, ok, rejected_file, cleanup_fails, monkeypatch
) -> None:
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    open_job.remote_files.update(
        {
            f"{job.ROOT}/done": b"done",
            f"{job.ROOT}/result.json": b'{"ok":true,"result":42}' if ok else b'{"ok":false}',
            f"{job.ROOT}/log.txt": b"script log",
            f"{job.ROOT}/outputs/out.txt": b"artifact",
        }
    )
    quota = WorkflowFileQuotaError(scope="run", limit=10, stored=10, requested=8)
    save = open_job.save.side_effect

    async def save_with_quota(data: bytes, *, content_type: str, filename: str) -> FileRef:
        if filename == rejected_file:
            raise quota
        return await save(data, content_type=content_type, filename=filename)

    open_job.save.side_effect = save_with_quota
    if cleanup_fails:
        open_job.manager.kill_sandbox.side_effect = SandboxException("cleanup failed")
    discard = AsyncMock()
    monkeypatch.setattr(job.files.SavedFileBatch, "discard", discard)

    with pytest.raises(WorkflowFileQuotaError) as raised:
        await _dispatch(open_job, script, 2, resuming_wait=True)
    assert raised.value is quota
    discard.assert_awaited_once()
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")
    open_job.handles[1].aclose.assert_awaited_once()


@pytest.mark.security
async def test_output_measurement_counts_symlink_targets(
    tmp_path: Path, session, monkeypatch
) -> None:
    sandbox, workspace, _backend = session
    (tmp_path / "outputs").mkdir()
    (tmp_path / "target").write_bytes(b"0123456789")
    (tmp_path / "outputs" / "link").symlink_to("../target")
    (tmp_path / "result.json").write_text("{}")
    (tmp_path / "log.txt").touch()
    measured = await anyio.run_process(
        ["/bin/sh", "-c", job._MEASURE.replace(job.ROOT, str(tmp_path))]
    )
    workspace.run.return_value = CommandResult(
        exit_code=measured.returncode,
        stdout=measured.stdout.decode(),
        stderr=measured.stderr.decode(),
    )
    monkeypatch.setattr(job, "MAX_OUTPUT_BYTES", 11)

    with pytest.raises(job._TooLarge):
        await job._collect(sandbox)
    workspace.read_bytes.assert_not_awaited()


@pytest.mark.security
async def test_opensandbox_shell_fallback_has_one_budget_across_commands(session) -> None:
    sandbox, workspace, _backend = session
    requests = 0

    async def command(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, stream=httpx.ByteStream(b"x" * (64 * 1024)))

    transport = job._CappedTransport(httpx.MockTransport(command), redact_errors=True)
    sandbox._transport = transport

    async def shell_read(_path: str) -> bytes:
        async with httpx.AsyncClient(transport=transport) as client:
            try:
                for _ in range(100):
                    await client.post("https://sandbox.example/proxy/command")
            except job._TooLarge:
                # The harness reports a workspace error if a fallback command fails.
                raise WorkspaceUnavailableError("Shell read failed") from None
        return b""

    workspace.read_bytes.side_effect = shell_read
    with pytest.raises(job._TooLarge):
        await sandbox.read_bytes("/output", max_bytes=10)
    assert requests == 3
    assert transport.shell_read_budget is None


@pytest.mark.security
async def test_opensandbox_download_refuses_a_file_that_grows_after_measurement(
    open_job, script, monkeypatch
) -> None:
    class Growing(httpx.AsyncByteStream):
        chunks_read = 0
        closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(100):
                self.chunks_read += 1
                yield b"01234567"

        async def aclose(self) -> None:
            self.closed = True

    stream = Growing()

    async def download(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/proxy/files/download"
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, stream=stream)

    transport = httpx.MockTransport(download)
    monkeypatch.setattr(job.httpx, "AsyncHTTPTransport", lambda: transport)
    monkeypatch.setattr(job, "MAX_OUTPUT_BYTES", 47)
    assert isinstance(await _dispatch(open_job, script, 1), Waiting)
    open_job.remote_files.update(
        {
            f"{job.ROOT}/done": b"done",
            f"{job.ROOT}/result.json": b'{"ok":true,"result":{"answer":42}}',
            f"{job.ROOT}/log.txt": b"script log",
        }
    )
    original_backend = OpenSandboxWorkspace.backend

    def with_growing_output(workspace, ref, *, transport):
        handle = original_backend(workspace, ref, transport=transport)
        monkeypatch.setattr(
            handle,
            "list_dir",
            AsyncMock(
                return_value=[
                    FileEntry(
                        name="growing.txt",
                        path=f"{job.ROOT}/outputs/growing.txt",
                        is_dir=False,
                        size=8,
                    )
                ]
            ),
        )
        return handle

    monkeypatch.setattr(OpenSandboxWorkspace, "backend", with_growing_output)
    failed = await _dispatch(open_job, script, 2)
    assert isinstance(failed, Failed)
    assert failed.error.code == f"{script[3].code_prefix}_OUTPUT_TOO_LARGE"
    assert stream.chunks_read == 2
    assert stream.closed
    open_job.save.assert_not_awaited()
    open_job.manager.kill_sandbox.assert_awaited_once_with("remote-id")
    open_job.create.assert_awaited_once()
