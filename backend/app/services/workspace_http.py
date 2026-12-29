"""Bounded reads and run-owned cleanup in an existing project container."""

from hashlib import sha256
from typing import BinaryIO
from uuid import uuid4

import anyio
from pydantic_ai.workspaces import Workspace

from app.core.exceptions import BadRequestError
from app.services.file_limits import MIB
from app.services.workspace_upload import PART_BYTES

# The snapshot takes real space on the worker, and the project stays locked while
# it is copied, whatever a sparse file costs inside the sandbox.
MAX_OUTPUT_BYTES = 100 * MIB


async def snapshot_output(workspace: Workspace, name: str, target: BinaryIO) -> str:
    """Keep the checked bytes stable until POST, even if the project file changes."""
    if not name.strip() or name.startswith(".") or "/" in name or "\\" in name:
        raise BadRequestError(message="Select a file in the outputs folder.", details={})
    path = f"outputs/{name}"
    absolute = await workspace.resolve(path)
    if await workspace.realpath(absolute) != absolute:
        raise BadRequestError(message="Select a regular output file.", details={})
    metadata = await workspace.stat(path)
    if metadata.is_dir or metadata.size is None or metadata.size <= 0:
        raise BadRequestError(message="Choose a non-empty file of known size.", details={})
    if metadata.size > MAX_OUTPUT_BYTES:
        raise BadRequestError(
            message=f"Choose a file of at most {MAX_OUTPUT_BYTES // MIB} MB.", details={}
        )
    digest = sha256()
    root = await workspace.working_dir()
    for offset in range(0, metadata.size, PART_BYTES):
        length = min(PART_BYTES, metadata.size - offset)
        chunk = uuid4().hex + ".chunk"
        scratch = f".agenticos/uploads/{chunk}"
        try:
            result = await workspace.run(
                [
                    "python3",
                    "-I",
                    "-c",
                    _READ,
                    root,
                    name,
                    chunk,
                    str(metadata.size),
                    str(offset),
                    str(length),
                ],
                timeout=60,
            )
            if result.exit_code:
                raise BadRequestError(message="Could not read the approved output.", details={})
            data = await workspace.read_bytes(scratch)
            if len(data) != length:
                raise BadRequestError(message="Incomplete output.", details={})
            digest.update(data)
            await anyio.to_thread.run_sync(target.write, data)
        finally:
            with anyio.CancelScope(shield=True):
                if await workspace.exists(scratch):
                    await workspace.remove(scratch)
    await anyio.to_thread.run_sync(target.seek, 0)
    return digest.hexdigest()


async def remove_downloads(workspace: Workspace, paths: set[str]) -> None:
    """Unlink only the generated names, never a directory or anything under a link."""
    root = await workspace.working_dir()
    names = [p.removeprefix("temporary/") for p in paths]
    for start in range(0, len(names), 128):
        result = await workspace.run(
            ["python3", "-I", "-c", _REMOVE, root, *names[start : start + 128]], timeout=60
        )
        if result.exit_code:
            raise BadRequestError(message="Could not clean up temporary downloads.", details={})


# Workspace.read_bytes has no byte-range option. Read through the same bounded
# staging area as the project uploader and pass every filename as a separate arg.
_READ = r"""
import os, stat, sys
root, name, scratch, size, offset, length = sys.argv[1:]
directory = os.O_DIRECTORY | os.O_NOFOLLOW
parent = os.open(root, directory)
outputs = os.open("outputs", directory, dir_fd=parent)
source = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=outputs)
info = os.fstat(source)
if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != int(size):
    raise ValueError("invalid output")
for folder in (".agenticos", "uploads"):
    try:
        os.mkdir(folder, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    parent = os.open(folder, directory, dir_fd=parent)
fd = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
with os.fdopen(fd, "wb") as stream:
    stream.write(os.pread(source, int(length), int(offset)))
"""

_REMOVE = r"""
import os, sys
directory = os.O_DIRECTORY | os.O_NOFOLLOW
root = os.open(sys.argv[1], directory)
try:
    folder = os.open("temporary", directory, dir_fd=root)
except FileNotFoundError:
    sys.exit(0)
for name in sys.argv[2:]:
    if "/" in name or name in ("", ".", ".."):
        raise ValueError("invalid path")
    try:
        os.unlink(name, dir_fd=folder)
    except FileNotFoundError:
        pass
"""
