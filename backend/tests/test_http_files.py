"""The model only sees a receipt. Binary contents and request credentials stay out of it."""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from functools import partial
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2
import pytest
from pydantic import ValidationError
from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities._registry import CapabilityBinding, CapabilityBuildContext, get
from app.agents.capabilities.approval._policy import tool_needs_approval
from app.agents.capabilities.http_files import HttpFilesConfig, _build, _toolset
from app.agents.capabilities.http_files._capability import Download
from app.agents.capabilities.sandbox._project import PROJECT_WORKSPACE_RESOURCE
from app.agents.spec import CapabilityBindingSpec
from app.core.pinned_http import PinnedAsyncClient, PinnedTransport
from app.core.secret_kinds import HttpCredentialSecret
from app.services import workspace_upload

pytestmark = [pytest.mark.anyio, pytest.mark.security]
CONFIG = HttpFilesConfig(
    download_folder="https://files.example/downloads/",
    upload_url="https://files.example/receive?private=1",
    scheme="token",
)
SECRET = HttpCredentialSecret(token="test-secret", origins=("https://files.example",))
DATA = b"\x00\xffsheet"
DIGEST = sha256(DATA).hexdigest()


class Stream(httpx2.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield DATA[:1]
        yield DATA[1:]


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    def snapshot(_id, _name, target):
        target.write(DATA)
        target.seek(0)
        return DIGEST

    port = SimpleNamespace(
        project_id=uuid4(), save_http_chunk=AsyncMock(), http_output=AsyncMock(side_effect=snapshot)
    )
    state = SimpleNamespace(port=port, status=200, length=str(len(DATA)), sent=[])

    def respond(request: httpx2.Request) -> httpx2.Response:
        state.sent.append(request)
        return httpx2.Response(
            state.status,
            headers={"content-length": state.length, "location": "https://other.example/"},
            stream=Stream(),
        )

    monkeypatch.setattr(
        "app.core.sanitize.socket.getaddrinfo",
        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port))],
    )
    monkeypatch.setattr(
        _toolset,
        "PinnedAsyncClient",
        partial(PinnedAsyncClient, transport=httpx2.MockTransport(respond)),
    )
    for module in (_toolset, workspace_upload):
        monkeypatch.setattr(module, "PART_BYTES", 4)
    built = _build(
        CapabilityBuildContext(
            binding=CapabilityBinding("http_files"),
            config=CONFIG,
            resources={PROJECT_WORKSPACE_RESOURCE: port},
            secret=SECRET,
        )
    )
    assert built is not None
    toolset = built.get_toolset()
    assert isinstance(toolset, FunctionToolset)
    tools = toolset.tools
    state.download = tools["download_project_file"].function
    state.batch = tools["download_project_files"].function
    state.upload = tools["upload_project_file"].function
    return state


async def test_http_file_tools_are_documented_without_a_live_credential() -> None:
    from app.services.capability_contracts import _contracts_for

    contracts = await _contracts_for(get("http_files"))
    assert set(contracts) == {
        "download_project_file",
        "download_project_files",
        "upload_project_file",
    }
    assert "expected_sha256" in contracts["upload_project_file"].parameters["properties"]


def test_approval_and_credentials() -> None:
    binding = CapabilityBindingSpec(id="http_files", approval="never")
    upload = next(tool for tool in get("http_files").tools if tool.id == "upload_project_file")
    assert tool_needs_approval(tool=upload, binding=binding)
    assert (
        _build(CapabilityBuildContext(binding=CapabilityBinding("http_files"), config=None)) is None
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://files.example/",
        "https://user@files.example/",
        "https://files.example/unsafe",
        "https://files.example/?a=/",
    ],
)
def test_invalid_download_folders(url: str) -> None:
    with pytest.raises(ValidationError):
        HttpFilesConfig(download_folder=url)


async def test_exact_download(service: SimpleNamespace) -> None:
    project_id = service.port.project_id
    receipt = await service.download(project_id, "sheet 1.pdf", {"fid": "a+b"}, DIGEST)
    assert "Saved temporary/" in receipt and DIGEST in receipt and "test-secret" not in receipt
    [request] = service.sent
    assert request.url.raw_path == b"/downloads/sheet%201.pdf?fid=a%2Bb"
    assert request.headers["authorization"] == "token test-secret"
    pre, first, last = service.port.save_http_chunk.await_args_list
    assert pre.args == (project_id, None)
    assert first.args[1].data + last.args[1].data == DATA
    assert last.args[1].final and first.args[1].path == last.args[1].path


@pytest.mark.parametrize("length", ["", "0", "999999999", "3", "9", "7"])
async def test_no_partial_results(service: SimpleNamespace, length: str) -> None:
    service.length = length
    result = await service.download(service.port.project_id, "sheet.pdf", expected_sha256="0" * 64)
    assert "Saved" not in result
    parts = [call.args[1] for call in service.port.save_http_chunk.await_args_list[1:]]
    assert not any(part.final for part in parts)
    if parts:
        assert parts[-1].cancel


async def test_no_redirects_and_no_silent_upload_retries(service: SimpleNamespace) -> None:
    pid = service.port.project_id
    service.status = 302
    assert "302" in await service.download(pid, "sheet.pdf")
    assert "302" in await service.upload(pid, "sheet.pdf", DIGEST)
    assert len(service.sent) == 2


async def test_multipart_uses_the_approved_bytes(service: SimpleNamespace) -> None:
    pid = service.port.project_id
    assert "changed" in await service.upload(pid, "sheet.pdf", "0" * 64)
    assert not service.sent
    result = await service.upload(pid, "sheet.pdf", DIGEST)
    assert DIGEST in result and "test-secret" not in result
    [request] = service.sent
    assert request.method == "POST" and request.url.raw_path == b"/receive?private=1"
    assert request.headers["authorization"] == "token test-secret"
    assert request.headers["content-type"].startswith("multipart/form-data;")
    assert b'name="file"; filename="sheet.pdf"' in request.content and DATA in request.content


async def test_refuse_unconfigured_misdirected_or_changed_project(service: SimpleNamespace) -> None:
    pid = service.port.project_id
    assert "Check" in await service.download(uuid4(), "sheet.pdf")
    for name in ("../sheet", "key.pem", ".env", "folder%2Fsecret"):
        assert "Check" in await service.upload(pid, name, DIGEST)
    other = HttpFilesConfig(
        download_folder="https://other.example/", upload_url="https://other.example/receive"
    )
    tools = _toolset.build_tools(other, SECRET, service.port).tools
    assert "failed" in await tools["download_project_file"].function(pid, "sheet.pdf")
    assert "not confirmed" in await tools["upload_project_file"].function(pid, "sheet.pdf", DIGEST)
    assert not service.sent


async def test_upload_approval_names_the_destination() -> None:
    from app.agents.capabilities.http_files._capability import describe_upload

    assert await describe_upload(None, {}, CONFIG) == {
        "destination": "https://files.example/receive"
    }
    assert await describe_upload(None, {}, None) is None
    assert await describe_upload(None, {}, HttpFilesConfig()) is None


@pytest.mark.parametrize(
    ("filename", "shown"),
    [
        ("report.pdf", "report.pdf"),
        ("quarterly-report-for-the-board-2026-final.pdf", "quarterly-…-final.pdf"),
        ("a" * 196 + ".pdf", "aaaaaaaaaa…aaaaaa.pdf"),
        # Each of these is as wide as two Latin letters.
        ("第四季度销售报告以及董事会附件最终版本.pdf", "第四季度销…终版本.pdf"),
    ],
)
async def test_upload_approval_names_the_file_and_shortens_a_long_name(
    filename: str, shown: str
) -> None:
    from app.agents.capabilities.http_files._capability import describe_upload

    assert await describe_upload(None, {"filename": filename}, CONFIG) == {
        "destination": "https://files.example/receive",
        "file": shown,
    }


@pytest.mark.parametrize("filename", ["../sheet", "key.pem", ".env", "a\u202efdp.exe", "", 7, None])
async def test_upload_approval_leaves_out_a_name_the_tool_refuses(filename: object) -> None:
    from app.agents.capabilities.http_files._capability import describe_upload

    assert await describe_upload(None, {"filename": filename}, CONFIG) == {
        "destination": "https://files.example/receive"
    }


async def test_refuse_compressed_file_and_cleanup_interrupted_first_chunk(
    service: SimpleNamespace,
) -> None:
    port = service.port
    response = httpx2.Response(200, headers={"content-encoding": "gzip"}, stream=Stream())
    result = await _toolset._receive(response, port, port.project_id, "plans.pdf", None)
    assert "compression" in result
    port.save_http_chunk.assert_not_awaited()
    port.save_http_chunk.side_effect = [None, OSError("interrupted"), None]
    assert "failed" in await service.download(port.project_id, "sheet.pdf")
    assert port.save_http_chunk.await_args_list[-1].args[1].cancel


async def test_failed_single_part_cancels_its_own_staging_file(
    service: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_toolset, "PART_BYTES", len(DATA))
    monkeypatch.setattr(workspace_upload, "PART_BYTES", len(DATA))
    port = service.port
    port.save_http_chunk.side_effect = [None, OSError("failed to publish"), None]
    assert "failed" in await service.download(port.project_id, "sheet.pdf")
    _, write, cancel = port.save_http_chunk.await_args_list
    final = write.args[1]
    staged = cancel.args[1]
    assert final.final and final.offset == 0
    assert staged.cancel and staged.upload_id == final.upload_id
    assert staged.path == final.path and staged.http_slot == final.http_slot


async def test_batch_limits_parallel_requests_and_only_retries_transient_errors(
    service: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: Counter[str] = Counter()
    peak = active = 0

    async def get_response(request: httpx2.Request) -> httpx2.Response:
        nonlocal peak, active
        name = request.url.path.split("/")[-1]
        calls[name] += 1
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0.01)
        active -= 1
        if name == "a.pdf" and calls[name] == 1:
            return httpx2.Response(503)
        if name == "c.pdf":
            return httpx2.Response(403)
        if name == "d.pdf":
            raise httpx2.ReadTimeout("timeout")
        return httpx2.Response(200, headers={"content-length": str(len(DATA))}, stream=Stream())

    monkeypatch.setattr(
        _toolset,
        "PinnedAsyncClient",
        partial(PinnedAsyncClient, transport=httpx2.MockTransport(get_response)),
    )
    batch = [Download(filename=f"{n}.pdf") for n in "abcdef"]
    results = await service.batch(service.port.project_id, batch)
    assert peak == 4
    assert [calls[name.filename] for name in batch] == [2, 1, 1, 3, 1, 1]
    assert all(f"_{batch[i].filename}" in results[i] for i in (0, 1, 4, 5))
    assert "403" in results[2] and "failed" in results[3]


async def test_persistent_download_is_explicit(service: SimpleNamespace) -> None:
    result = await service.download(service.port.project_id, "keep.dwg", temporary=False)
    assert "Saved uploads/" in result


async def test_interrupted_response_cancels_unpublished_parts(service: SimpleNamespace) -> None:
    class Broken(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield DATA[:4]
            raise asyncio.CancelledError()

    response = httpx2.Response(200, headers={"content-length": "7"}, stream=Broken())
    with pytest.raises(asyncio.CancelledError):
        await _toolset._receive(
            response, service.port, service.port.project_id, "plans.pdf", None, slot=3
        )
    first, last = service.port.save_http_chunk.await_args_list
    assert not first.args[1].final and last.args[1].cancel
    assert first.args[1].http_slot == last.args[1].http_slot == 3


async def test_filename_preserves_internal_spaces_and_rejects_trailing_space(
    service: SimpleNamespace,
) -> None:
    pid = service.port.project_id
    assert "Check" in await service.download(pid, "sheet 1.pdf ")
    assert "Check" in await service.upload(pid, "sheet 1.pdf ", DIGEST)
    assert not service.sent
    service.port.save_http_chunk.assert_not_awaited()
    assert "sheet 1.pdf" in await service.download(pid, "sheet 1.pdf")


@pytest.mark.parametrize("interrupt", [False, True])
async def test_pinned_upload_streams_verified_bytes_once(
    service: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, interrupt: bool
) -> None:
    block = b"x" * (64 * 1024)
    expected = sha256()
    for _ in range(17 * 16):
        expected.update(block)

    def snapshot(_id, _name, target):
        for _ in range(17 * 16):
            target.write(block)
        target.seek(0)
        return expected.hexdigest()

    attempts = []
    received = sha256()

    class Receiver(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            attempts.append(request.url.host)
            assert request.headers["host"] == "files.example"
            assert request.extensions["sni_hostname"] == "files.example"
            with pytest.raises(httpx2.RequestNotRead):
                _ = request.content
            total = 0
            assert isinstance(request.stream, httpx2.AsyncByteStream)
            async for chunk in request.stream:
                assert len(chunk) <= len(block)
                total += len(chunk)
                if chunk.startswith(b"x"):
                    received.update(chunk)
                    if interrupt:
                        raise httpx2.ConnectError("connection dropped after the first block")
            assert total == int(request.headers["content-length"])
            return httpx2.Response(201)

    service.port.http_output.side_effect = snapshot
    monkeypatch.setattr(
        "app.core.sanitize.socket.getaddrinfo",
        lambda host, port, **kw: [
            (2, 1, 6, "", (ip, port)) for ip in ("93.184.216.34", "93.184.216.35")
        ],
    )
    monkeypatch.setattr(
        _toolset, "PinnedAsyncClient", partial(PinnedAsyncClient, transport=Receiver())
    )
    result = await service.upload(service.port.project_id, "sheet.pdf", expected.hexdigest())
    assert len(attempts) == 1
    assert attempts[0] in ("93.184.216.34", "93.184.216.35")
    if interrupt:
        assert "not confirmed" in result
        assert received.digest() == sha256(block).digest()
    else:
        assert "201" in result
        assert received.digest() == expected.digest()


async def test_an_upload_tries_the_next_address_while_nothing_was_sent(
    service: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[str] = []

    class Receiver(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            attempts.append(request.url.host)
            if len(attempts) == 1:
                raise httpx2.ConnectError("no route")
            assert isinstance(request.stream, httpx2.AsyncByteStream)
            assert DATA in b"".join([chunk async for chunk in request.stream])
            return httpx2.Response(201)

    def snapshot(_id, _name, target):
        target.write(DATA)
        target.seek(0)
        return DIGEST

    service.port.http_output.side_effect = snapshot
    monkeypatch.setattr(
        "app.core.sanitize.socket.getaddrinfo",
        lambda host, port, **kw: [
            (2, 1, 6, "", (ip, port)) for ip in ("93.184.216.34", "93.184.216.35")
        ],
    )
    monkeypatch.setattr(
        _toolset, "PinnedAsyncClient", partial(PinnedAsyncClient, transport=Receiver())
    )
    assert "201" in await service.upload(service.port.project_id, "sheet.pdf", DIGEST)
    assert len(set(attempts)) == 2


async def test_a_single_use_body_must_be_asynchronous() -> None:
    transport = PinnedTransport(httpx2.MockTransport(lambda _request: httpx2.Response(200)))
    request = httpx2.Request(
        "POST",
        "https://93.184.216.34/",
        content=iter([b"x"]),
        extensions={"stream_once": True},
    )
    with pytest.raises(TypeError, match="asynchronous"):
        await transport.handle_async_request(request)


@pytest.mark.parametrize(
    ("config", "offered"),
    [
        (
            HttpFilesConfig(download_folder="https://files.example/downloads/"),
            {"download_project_file", "download_project_files"},
        ),
        (HttpFilesConfig(upload_url="https://files.example/upload"), {"upload_project_file"}),
    ],
)
def test_only_configured_tools_are_offered(config: HttpFilesConfig, offered: set[str]) -> None:
    assert set(_toolset.build_tools(config, SECRET, None).tools) == offered
