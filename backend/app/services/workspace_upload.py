"""Bounded transfers to an attached sandboxd workspace.

The browser never joins slices. Each request carries a single piece, including
the final request that publishes the file. The container owns all staging.
"""

import hashlib
from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic_ai.workspaces import Workspace

from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.schemas.workspace import WorkspaceUploadProgress
from app.services.file_limits import MIB

HTTP_SLOTS = 4
PART_BYTES = 8 * MIB
DIRECT_BYTES = 100 * MIB


@dataclass(frozen=True, slots=True)
class WorkspaceChunk:
    upload_id: UUID
    path: str
    size: int
    offset: int
    data: bytes
    cancel: bool = False
    http_slot: int | None = None

    def __post_init__(self) -> None:
        expected = 0 if self.cancel else min(PART_BYTES, self.size - self.offset)
        if (
            not 0 < self.size < 2**53
            or not 0 <= self.offset < self.size
            or self.offset % PART_BYTES
            or len(self.data) != expected
            or not 0 < len(self.path) <= 1024
        ):
            raise BadRequestError(message="Invalid file size or upload part", details={})

    @property
    def final(self) -> bool:
        return not self.cancel and self.offset + len(self.data) == self.size

    @property
    def check_quota(self) -> bool:
        return not self.cancel and (self.offset == 0 or self.final)


class WorkspacePart(WorkspaceChunk):
    """The browser uses this route only for files above its direct upload limit."""

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.size <= DIRECT_BYTES:
            raise BadRequestError(message="Invalid file size or upload part", details={})


async def write_workspace_part(
    workspace: Workspace, ctx: AuthContext, *, binding: str, target: str, part: WorkspaceChunk
) -> WorkspaceUploadProgress:
    """Bind the staging name to the actor, resource, destination and total size."""
    # Distinguish the member's web session from each API key by its public row UUID.
    principal = ctx.api_key_id.hex if ctx.api_key_id is not None else "web"
    # Worker numbers are local to each batch. Share a single bounded pool
    # across all runs for this principal and workspace generation.
    if part.http_slot is not None:
        if isinstance(part, WorkspacePart) or not 0 <= part.http_slot < HTTP_SLOTS:
            raise BadRequestError(message="Invalid HTTP transfer slot.", details={})
        binding += ":http"
    owner = hashlib.sha256(
        f"{ctx.organization_id}:{ctx.user_id}:{principal}:{binding}".encode()
    ).hexdigest()
    digest = hashlib.sha256(f"{part.upload_id}:{part.size}:{target}".encode()).hexdigest()
    name = f"{owner}-{digest}"
    scratch = f".agenticos/uploads/{uuid4().hex}.chunk"
    root = await workspace.working_dir()
    if not part.cancel:
        await workspace.write_bytes(scratch, part.data)
    try:
        result = await workspace.run(
            [
                "python3",
                "-I",
                "-c",
                _ASSEMBLE,
                root,
                name,
                scratch.rsplit("/", 1)[1],
                target,
                str(part.offset),
                str(len(part.data)),
                str(part.size),
                str(HTTP_SLOTS if part.http_slot is not None else 1),
            ],
            timeout=60,
        )
    finally:
        if not part.cancel:
            await workspace.remove(scratch)
    received = 0 if part.cancel else part.offset + len(part.data)
    if result.exit_code != 0 or result.stdout.strip() != str(received):
        raise BadRequestError(
            message="Could not save this upload. Check the file name, free space and connection, then retry.",
            details={"path": target, "offset": part.offset},
        )
    return WorkspaceUploadProgress(path=target, received=received)


# The same directory-relative operations as the project filesystem worker.
# Run fixed code in the container. Neither a filename nor file bytes become code.
_ASSEMBLE = r"""
import fcntl, os, stat, sys, time
root, name, chunk, target, offset, length, size, limit = sys.argv[1:]
offset, length, size = int(offset), int(length), int(size)
directory = os.O_DIRECTORY | os.O_NOFOLLOW
ordinary = os.O_NOFOLLOW | os.O_NONBLOCK

def child(parent, name):
    if name in ("", ".", ".."):
        raise ValueError("invalid path")
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    return os.open(name, directory, dir_fd=parent)

def regular(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected an ordinary file")
    return info.st_size

parent = os.open(root, directory)
stage = child(child(parent, ".agenticos"), "uploads")
fcntl.flock(stage, fcntl.LOCK_EX)
if not length:
    try:
        os.unlink(name, dir_fd=stage)
    except FileNotFoundError:
        pass
    print(0)
    sys.exit(0)

if offset == 0:
    active = 0
    for old in os.listdir(stage):
        if old.startswith(name[:65]) and old != name:
            if time.time() - os.stat(old, dir_fd=stage, follow_symlinks=False).st_mtime < 1800:
                active += 1
            else:
                os.unlink(old, dir_fd=stage)
    if active >= int(limit):
        raise ValueError("no upload slot available")

parts = target.split("/")
for folder in parts[:-1]:
    inner = child(parent, folder)
    os.close(parent)
    parent = inner
leaf = parts[-1]
try:
    os.stat(leaf, dir_fd=parent, follow_symlinks=False)
except FileNotFoundError:
    pass
else:
    raise FileExistsError(leaf)

source = os.open(chunk, os.O_RDONLY | ordinary, dir_fd=stage)
if regular(source) != length:
    raise ValueError("incomplete part")
with os.fdopen(source, "rb") as stream:
    data = stream.read(length)
if len(data) != length:
    raise ValueError("short read")
flags = ordinary | os.O_RDWR | (0 if offset else os.O_CREAT)
fd = os.open(name, flags, 0o600, dir_fd=stage)
end = offset + length
with os.fdopen(fd, "r+b") as output:
    current = regular(fd)
    output.seek(offset)
    if current == offset:
        output.write(data)
        output.flush()
    elif current != end or output.read(length) != data:
        raise ValueError("out of order or mismatched replay")
    if regular(fd) != end:
        raise ValueError("short write")
    if end == size:
        os.fsync(fd)
        os.link(name,leaf,src_dir_fd=stage,dst_dir_fd=parent,follow_symlinks=False)
        os.unlink(name,dir_fd=stage)
print(end)
"""
