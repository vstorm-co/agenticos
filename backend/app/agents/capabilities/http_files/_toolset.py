"""Keep credentials in the runner and move one file at a time, outside model messages."""

import asyncio
import hashlib
from tempfile import TemporaryFile
from typing import Annotated
from urllib.parse import quote, urlencode
from uuid import UUID, uuid4

import anyio
import httpx2
from pydantic import Field
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.workspaces import WorkspaceError
from pydantic_ai_backends.permissions import PermissionChecker

from app.agents.capabilities.http_files._capability import Download, HttpFilesConfig, ProjectFiles
from app.agents.capabilities.sandbox._permissions import workspace_ruleset
from app.core.exceptions import AppException
from app.core.pinned_http import PinnedAsyncClient
from app.core.sanitize import UrlRefusedError, allowlist_for
from app.core.secret_kinds import HttpCredentialSecret
from app.services.workspace_upload import HTTP_SLOTS, PART_BYTES, WorkspaceChunk

TRANSIENT = frozenset({408, 500, 502, 503, 504})
RETRYABLE = (
    httpx2.ConnectError,
    httpx2.ReadError,
    httpx2.RemoteProtocolError,
    httpx2.ConnectTimeout,
    httpx2.ReadTimeout,
)
FAILURES = (
    AppException,
    WorkspaceError,
    OSError,
    UrlRefusedError,
    httpx2.HTTPError,
    httpx2.InvalidURL,
)


def _allowed_name(name: str) -> bool:
    return (
        bool(name)
        and name == name.rstrip()
        and len(name.encode()) <= 200
        and not name.startswith(".")
        and not any(c in name for c in "/\\%?#")
        and name.isprintable()
        and PermissionChecker(workspace_ruleset()).check_sync("read", "/" + name) == "allow"
    )


async def _receive(
    response: httpx2.Response,
    port: ProjectFiles,
    project_id: UUID,
    filename: str,
    expected_sha256: str | None,
    *,
    temporary: bool = True,
    slot: int = 0,
) -> str:
    if response.status_code != 200:
        return f"Download refused (HTTP {response.status_code})."
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        return "Download requires the original file without transfer compression."
    length = response.headers.get("content-length", "")
    if (
        not length.isascii()
        or not length.isdigit()
        or len(length) > 16
        or not 0 < int(length) < 2**53
    ):
        return "Download requires a valid, positive Content-Length."
    size = int(length)
    transfer = uuid4()
    folder = "temporary" if temporary else "uploads"
    target = f"{folder}/{transfer.hex}_{filename}"
    digest = hashlib.sha256()
    offset = 0
    last = b""
    attempted = False
    try:
        async for data in response.aiter_raw(chunk_size=PART_BYTES):
            if last or offset + len(data) > size:
                return "Download exceeds the declared length."
            digest.update(data)
            # Publishing the final part makes the file visible. Wait for EOF and verification.
            if offset + len(data) == size:
                last = data
                continue
            attempted = True
            await port.save_http_chunk(
                project_id, WorkspaceChunk(transfer, target, size, offset, data, http_slot=slot)
            )
            offset += len(data)
        if not last or (expected_sha256 is not None and expected_sha256 != digest.hexdigest()):
            return "Incomplete download or checksum mismatch."
        # Even a one-part download can leave staging behind if publication fails.
        attempted = True
        await port.save_http_chunk(
            project_id, WorkspaceChunk(transfer, target, size, offset, last, http_slot=slot)
        )
        offset = size
    finally:
        if attempted and offset < size:
            with anyio.CancelScope(shield=True):
                await port.save_http_chunk(
                    project_id,
                    WorkspaceChunk(transfer, target, size, 0, b"", cancel=True, http_slot=slot),
                )
    return f"Saved {target} ({size} bytes, SHA-256 {digest.hexdigest()})."


def build_tools(
    config: HttpFilesConfig, secret: HttpCredentialSecret, port: ProjectFiles | None
) -> FunctionToolset[object]:
    tools: FunctionToolset[object] = FunctionToolset()

    async def client_for(url: str) -> PinnedAsyncClient:
        if not secret.allows(str(httpx2.URL(url))):
            raise PermissionError
        allowlist = await asyncio.to_thread(allowlist_for, url)
        client = PinnedAsyncClient(timeout=httpx2.Timeout(60), private_allowlist=allowlist)
        client.headers["Authorization"] = f"{config.scheme} {secret.token.get_secret_value()}"
        client.headers["Accept-Encoding"] = "identity"
        return client

    async def fetch(project_id: UUID, item: Download, temporary: bool, slot: int) -> str:
        if (
            not config.download_folder
            or port is None
            or project_id != port.project_id
            or not _allowed_name(item.filename)
        ):
            return "Check the download folder, selected project and filename."
        url = config.download_folder + quote(item.filename, safe="")
        if item.query:
            url += "?" + urlencode(item.query)
        try:
            async with await client_for(url) as client:
                attempt = 0
                while True:
                    await port.save_http_chunk(project_id, None)
                    try:
                        async with client.stream("GET", url) as response:
                            if response.status_code not in TRANSIENT or attempt == 2:
                                return await _receive(
                                    response,
                                    port,
                                    project_id,
                                    item.filename,
                                    item.expected_sha256,
                                    temporary=temporary,
                                    slot=slot,
                                )
                    except RETRYABLE:
                        if attempt == 2:
                            raise
                    await asyncio.sleep(0.5 * 2**attempt)
                    attempt += 1
        except FAILURES:
            return "Download failed. Check project access, storage, credential and source."

    async def download_project_file(
        project_id: UUID,
        filename: str,
        query: dict[str, str] | None = None,
        expected_sha256: str | None = None,
        temporary: bool = True,
    ) -> str:
        """Download one file into the selected project sandbox. Project members can read the result.

        Args:
            project_id: The currently selected project.
            filename: Filename from an authorised listing, without folder or URL encoding.
            query: Non-secret lookup parameters, such as an exact file ID. Never pass credentials.
            expected_sha256: Lowercase SHA-256 from the source when available.
            temporary: Clear at run close, including a pause. Set false only for retained inputs.

        Returns:
            Project path, size and checksum, or a refusal.
        """
        return await fetch(
            project_id,
            Download(filename=filename, query=query, expected_sha256=expected_sha256),
            temporary,
            0,
        )

    async def download_project_files(
        project_id: UUID,
        files: Annotated[list[Download], Field(min_length=1, max_length=32)],
        temporary: bool = True,
    ) -> list[str]:
        """Download a batch of project files with independent results. Retry only failed entries.

        Args:
            project_id: The currently selected project.
            files: Up to 32 filenames with optional non-secret query parameters and checksums.
            temporary: Clear at run close, including a pause. Set false only for retained inputs.

        Returns:
            One result per file in the supplied order.
        """
        results = [""] * len(files)

        async def worker(slot: int) -> None:
            for index in range(slot, len(files), HTTP_SLOTS):
                results[index] = await fetch(project_id, files[index], temporary, slot)

        async with asyncio.TaskGroup() as group:
            for slot in range(min(len(files), HTTP_SLOTS)):
                group.create_task(worker(slot))
        return results

    async def upload_project_file(project_id: UUID, filename: str, expected_sha256: str) -> str:
        """Send one approved project file to the configured upload endpoint.

        Prepare the finished file under outputs/ in the project and calculate its SHA-256
        before requesting approval. Verify remote receipt independently before filing.

        Args:
            project_id: The currently selected project.
            filename: One filename inside outputs/ without the folder name.
            expected_sha256: Lowercase SHA-256 of the reviewed output.

        Returns:
            HTTP status and checksum, or a refusal. An uncertain upload must be checked before retry.
        """
        if (
            not config.upload_url
            or port is None
            or project_id != port.project_id
            or not _allowed_name(filename)
        ):
            return "Check the upload endpoint, selected project and output filename."
        try:
            # Hash a private snapshot before contacting the recipient. The multipart
            # encoder reads the same file incrementally, with a known length.
            with TemporaryFile("w+b") as snapshot:
                if await port.http_output(project_id, filename, snapshot) != expected_sha256:
                    return "Output changed. Review the file and request approval again."
                async with (
                    await client_for(config.upload_url) as client,
                    client.stream(
                        "POST",
                        config.upload_url,
                        files={"file": (filename, snapshot)},
                        extensions={"stream_once": True},
                    ) as response,
                ):
                    if response.is_success:
                        return f"HTTP {response.status_code} for {filename} (SHA-256 {expected_sha256}). Verify receipt."
                    return f"HTTP {response.status_code}. Check the destination before retrying."
        except FAILURES:
            return "Upload not confirmed. Check access and the destination before retrying."

    if config.download_folder:
        tools.add_function(download_project_file, sequential=True)
        tools.add_function(download_project_files, sequential=True)
    if config.upload_url:
        tools.add_function(upload_project_file, sequential=True)
    return tools
