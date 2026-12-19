"""Files across a channel, in both directions.

Giving an agent a filesystem while the two surfaces where people actually share
files could not put anything into it was half a feature: `IncomingMessage` had no
attachment field at all, so a spreadsheet dropped into Slack was discarded and the
agent answered about a document it never received.

**Inbound is the web upload path, reached differently.** The bytes arrive from a
platform instead of a browser, and then go through exactly what
`FileUploadService.upload` applies: the MIME allowlist, `CHAT_MAX_UPLOAD_SIZE_MB`, the
parser, storage, and a `ChatFile` row. A bot is the most permissive edge this
platform has - anyone in a Slack channel can drop a file on it - so it must not
also become the lenient one.

The size is checked twice, deliberately. Once against what the platform *claims*
before anything is fetched, because downloading a gigabyte to then reject it is
the attack; and once against the bytes, because a claim is not a measurement.

**Outbound channel files are explicit actions.** Creating or editing a workspace
file does not post it. A per-binding tool reads only the requested workspace
file and submits it to the bound conversation, reporting provider failure.
The snapshot collector remains available for other surfaces.

"""

import logging
import mimetypes
import posixpath
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from pydantic_ai.workspaces import SupportsCommands, Workspace
from pydantic_ai_backends.permissions import PermissionChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.channel_tools import ChannelDirectory
from app.agents.capabilities.sandbox._permissions import workspace_ruleset
from app.agents.capabilities.tool_output_limits import OVERFLOW_PREFIX
from app.agents.prompt_variables import channel_name
from app.core.exceptions import BadRequestError
from app.db.models.chat_file import ChatFile
from app.services.attachment_reading import AttachmentReader, AttachmentReadingService
from app.services.channels.base import (
    ChannelAdapter,
    IncomingAttachment,
    OutgoingAttachment,
)
from app.services.device_hub import DeviceWorkspace
from app.services.file_upload import FileUploadService
from app.services.skill_workspace import RESERVED_SKILL_PREFIXES

logger = logging.getLogger(__name__)

MAX_OUTBOUND_FILES = 3
"""How many files one reply may carry.

A turn that writes twelve intermediate CSVs should not post twelve of them into a
channel. Three is enough for "the report, the chart and the log" and few enough
that the reply is still a reply; the rest stay in the workspace, which the reply
says.
"""

MAX_OUTBOUND_BYTES = 8 * 1024 * 1024
"""Below every one of these platforms' own limits, so the refusal is ours and can
be explained. Telegram's is 50 MB, Slack's depends on the workspace plan, and a
platform-side rejection arrives as an opaque API error the agent cannot act on."""

# Where the platform itself put things. None of it is the agent's work, and none
# of it should come back out: `/uploads` is the user's own file, `/skills` is
# organizational know-how materialised for the run, and `/tool_output` is a
# spilled tool return `tool_output_limits` parked for the model to page through -
# an internal artefact, not an answer (#803).
_NOT_THE_AGENTS = ("uploads/", *RESERVED_SKILL_PREFIXES, f"{OVERFLOW_PREFIX}/")
"""Prefixes a reply must not post back, matched after the leading slash is
stripped.

**One spelling, and the slash is stripped at the match**, because the two
backends disagree about it: a stored workspace's paths begin with `/`, a
container's come back from the host's `ls` relative - `uploads/8b1e-report.pdf` -
so a tuple written as `/uploads/` matched the first and let the second straight
through. The snapshot is taken before the attachment router
writes, so an upload looks like a file the turn produced, and this is the only
thing standing between that and a channel reply posting somebody's own PDF back
at them as the agent's work."""


UNTYPED = "application/octet-stream"
"""What a platform sends for a file it did not type, and what an adapter
falls back to when it sends nothing at all."""

_AUDIO_EXTENSIONS: dict[str, str] = {
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "opus": "audio/ogg",
    "webm": "audio/webm",
    "wav": "audio/wav",
}
"""Extensions that name a recording, read only when the platform did not type
the file. `.mp4` is not here: an untyped `.mp4` is far more often a video, and
transcribing one is a provider call billed for a soundtrack nobody asked about.
A file the platform itself marks as a recording may say `.mp4` (see
`routed_type`)."""


def routed_type(
    mime_type: str | None,
    filename: str,
    *,
    extension: str | None = None,
    recording: bool = False,
) -> str:
    """The MIME type a Slack or Mattermost file is routed on.

    The router sends anything `audio/*` to transcription and everything else to
    storage, so this type decides whether a voice note is heard or turned away as
    a file the agent cannot open. The platform's own type wins when it gave one.
    Only an untyped file - no type, or `application/octet-stream` - is typed here,
    from the name's extension or, failing that, the platform's own `extension`
    field (Slack's `filetype`, Mattermost's `extension`). Anything else stays
    untyped and goes the way it always went.

    `recording` is the platform saying outright that this is a recording - a
    Slack audio clip. That signal outranks the type, because a clip recorded on a
    phone can arrive as `video/mp4` with an `.mp4` name: a `video/*` claim
    becomes the same container as `audio/*`, and an untyped one may take `.mp4`
    as audio, which the plain extension table refuses.
    """
    claimed = (mime_type or "").split(";", 1)[0].strip().lower()
    if recording:
        if claimed.startswith("audio/"):
            return str(mime_type)
        if claimed.startswith("video/"):
            return "audio/" + claimed.removeprefix("video/")
    elif claimed and claimed != UNTYPED:
        return str(mime_type)

    known = {**_AUDIO_EXTENSIONS, "mp4": "audio/mp4"} if recording else _AUDIO_EXTENSIONS
    suffix = posixpath.splitext(filename)[1].lower().lstrip(".")
    for candidate in (suffix, (extension or "").lower().lstrip(".")):
        if candidate in known:
            return known[candidate]
    return str(mime_type) if claimed else UNTYPED


@dataclass(frozen=True)
class DeliveredFiles:
    """What a reply can carry, and what it has to explain instead."""

    attachments: list[OutgoingAttachment]
    refused: list[str]
    """Files named in the reply because they could not be posted - too large, or
    past the per-reply cap. Named rather than dropped: an agent told its file was
    delivered will tell the user the same."""

    def note(self) -> str:
        """One line for the reply about what did not make it, or nothing."""
        if not self.refused:
            return ""
        names = ", ".join(self.refused)
        return (
            f"({names} stayed in the workspace - too large to post here, "
            "or past the file limit for one reply.)"
        )


class ChannelAttachmentService:
    """Fetches what somebody sent, and picks what to send back."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.uploads = FileUploadService(db)

    async def receive(
        self,
        adapter: ChannelAdapter,
        bot_token: str,
        attachments: list[IncomingAttachment],
        *,
        user_id: UUID,
        organization_id: UUID | None = None,
        max_bytes: int | None = None,
    ) -> tuple[list[ChatFile], list[str]]:
        """Fetch, validate and store what arrived with a message.

        `max_bytes` holds the files to a smaller size than a member's upload, both
        as claimed and as received; a file over it is refused by name.

        Returns the rows that made it and a message per file that did not, for the
        reply to carry. A refusal is reported rather than raised: one unsupported
        file among three should not lose the other two or the question that came
        with them.

        `user_id` is the sender's **linked account**, which a channel run already
        requires - the mention router refuses an unlinked sender before this is
        reached - so a stored file belongs to the person who sent it rather than
        to nobody.
        """
        stored: list[ChatFile] = []
        refusals: list[str] = []
        reader: AttachmentReader | None = None

        for attachment in attachments:
            # Checked against the claim first: fetching a gigabyte in order to
            # reject it is the thing worth not doing. The filename carries the
            # extension, so an `application/octet-stream` `.odt`/`.msg` (which
            # platforms routinely send) is accepted on the extension it names.
            valid, error = self.uploads.validate_upload(
                attachment.mime_type, attachment.size, attachment.filename
            )
            if not valid:
                refusals.append(f"{attachment.filename}: {_why(attachment, error)}")
                continue
            if max_bytes is not None and attachment.size > max_bytes:
                refusals.append(f"{attachment.filename}: {_over(max_bytes)}")
                continue
            try:
                data = await adapter.download_attachment(bot_token, attachment, max_bytes=max_bytes)
            except NotImplementedError:
                refusals.append(
                    f"{attachment.filename}: this build cannot fetch files from "
                    f"{channel_name(adapter.platform)} yet."
                )
                continue
            except Exception:
                logger.warning(
                    "channel_attachment_download_failed",
                    # `attachment_name`, not `filename`: that key belongs to
                    # `LogRecord` and overwriting it renames the source file in
                    # every formatter that prints one.
                    extra={"platform": adapter.platform, "attachment_name": attachment.filename},
                    exc_info=True,
                )
                refusals.append(f"{attachment.filename}: could not be downloaded.")
                continue

            # Again, against the bytes. A platform that under-reported the size,
            # or a handle that resolved to something else, gets caught here.
            valid, error = self.uploads.validate_upload(
                attachment.mime_type, len(data), attachment.filename
            )
            if not valid:
                refusals.append(f"{attachment.filename}: {_why(attachment, error)}")
                continue
            if max_bytes is not None and len(data) > max_bytes:
                refusals.append(f"{attachment.filename}: {_over(max_bytes)}")
                continue

            # And against the content, now the bytes are in hand: a forged
            # signature or a MIME/extension conflict the header hid is caught here
            # rather than reaching a parser. The channel user sees a concise,
            # non-leaking refusal distinct from the size message.
            valid, error = self.uploads.validate_bytes(
                data, attachment.mime_type, attachment.filename
            )
            if not valid:
                refusals.append(f"{attachment.filename}: {error}")
                continue

            # An archive is read whole only here, at upload, so its refusal - a
            # `../` member, a link, a bomb - arrives as an exception rather than
            # from the checks above. It is one file refused, not a failed turn.
            if reader is None:
                reader = await self._reader(organization_id)
            try:
                chat_file = await self.uploads.upload(
                    user_id=user_id,
                    file_data=data,
                    filename=attachment.filename,
                    content_type=attachment.mime_type,
                    organization_id=organization_id,
                    reader=reader,
                )
            except BadRequestError as refused:
                refusals.append(f"{attachment.filename}: {refused.message}")
                continue
            stored.append(chat_file)

        return stored, refusals

    async def _reader(self, organization_id: UUID | None) -> AttachmentReader:
        """How a file is read as it arrives: as the organization reads, except that a
        parser connection waits for the turn.

        The agent a message reaches is resolved after its files are stored, and may
        read differently; a connection is an outside service it may never have chosen,
        and a stored file's read cannot be called back. The turn reads it the agent's
        way (Codex on #3991). The built-in reader stays in this process, and the turn
        reads again whatever its agent reads differently.
        """
        organization = await AttachmentReadingService(self.db).organization_reader(organization_id)
        return AttachmentReader(kind="none") if organization.kind == "connection" else organization

    async def discard(self, files: list[ChatFile]) -> None:
        """Delete what was stored for a turn that was refused before it ran.

        A `ChatFile` is written before the agent is resolved, so a refusal - an
        unlinked sender, no agent exposed on this bot - used to leave the row and
        the bytes behind with no message that will ever link them and nothing that
        collects them. `chat_files` carries no organization, so an unlinked row is
        scoped by `user_id` alone (#661).

        Never raises. The sender is owed the refusal, and a file that could not be
        deleted is worth a log line rather than a second failure on top of the
        first.
        """
        for stored in files:
            try:
                await self.uploads.discard(stored)
            except Exception:
                logger.warning(
                    "channel_attachment_discard_failed",
                    extra={"chat_file_id": str(stored.id)},
                    exc_info=True,
                )


def _over(max_bytes: int) -> str:
    return f"File too large. Maximum size is {max_bytes // (1024 * 1024)}MB."


def _why(attachment: IncomingAttachment, error: str | None) -> str:
    """Why a file was turned away, in terms of what somebody actually sent.

    "File type 'audio/ogg' is not supported" reads as a platform that cannot
    handle files, when the truth is narrower and more useful - so a recording
    is refused by what it is.

    A voice note on the message itself never reaches this: the router takes it
    out and transcribes it. One that does arrive here was posted earlier in a
    thread, read when the bot first joined it, and is not transcribed on
    purpose - one mention must not bill a whole thread's audio. The sender is
    told how to have it heard. A video is a plain refusal: nothing here watches
    one.
    """
    if attachment.mime_type.startswith("audio/"):
        return (
            "Voice messages sent before I joined this thread are not transcribed - "
            "send it again here."
        )
    if attachment.mime_type.startswith("video/"):
        return "I cannot watch videos - type it out, or send a file."
    return error or "not supported."


@dataclass
class ChannelFileBudget:
    """Attempts consumed across every approval segment of one turn."""

    attempts: int = 0


def channel_file_sender(
    workspace: Workspace | None,
    directory: ChannelDirectory,
    budget: ChannelFileBudget | None = None,
) -> Callable[[str], Awaitable[str]]:
    """A run-local send action; the destination and workspace are server-bound."""
    budget = ChannelFileBudget() if budget is None else budget

    async def send(path: str) -> str:
        if workspace is None:
            return "File delivery is unavailable: this run has no workspace."
        if budget.attempts >= MAX_OUTBOUND_FILES:
            return "File delivery refused: the per-turn attachment limit was reached."
        # Reserve before awaiting: parallel calls cannot exceed the limit.
        budget.attempts += 1
        pending: list[OutgoingAttachment] = []
        try:
            result = await queue_channel_file(workspace, pending, path)
            if not pending:
                return result
            attachment = pending[0]
            return await directory.send_file(
                filename=attachment.filename,
                content=attachment.content,
                mime_type=attachment.mime_type,
            )
        except Exception:
            logger.exception("requested_channel_file_delivery_failed")
            return "File delivery failed: the platform did not confirm the attachment. Do not claim it was sent."

    return send


async def queue_channel_file(
    workspace: Workspace, outbound: list[OutgoingAttachment], path: str
) -> str:
    """Queue one explicitly requested workspace file, bounded like other attachments."""
    root = (await workspace.working_dir()).rstrip("/")
    relative = path.removeprefix(root + "/") if path.startswith(root + "/") else path
    if relative.startswith("/") or ".." in relative.split("/"):
        return "File delivery refused: choose a file inside the workspace."
    normalized = posixpath.normpath(relative)
    checker = PermissionChecker(workspace_ruleset())
    if checker.check_sync("read", "/" + normalized) != "allow":
        return "File delivery refused: workspace permissions protect this file."
    if normalized in (".", "") or normalized.startswith(_NOT_THE_AGENTS):
        return "File delivery refused: this path is reserved for internal or uploaded files."
    if len(outbound) >= MAX_OUTBOUND_FILES:
        return f"File delivery refused: at most {MAX_OUTBOUND_FILES} files per reply."
    try:
        # Inventory excludes symlinks on command workspaces and binds the lookup
        # to the working directory, rather than a model-chosen filesystem root.
        paths = await _workspace_paths(workspace)
        candidates = {posixpath.normpath(item.removeprefix(root + "/")): item for item in paths}
        actual = candidates.get(normalized)
        if actual is None:
            return "File delivery refused: that file is not in the workspace."
        size = (await workspace.stat(actual)).size
        if size is None or size > MAX_OUTBOUND_BYTES:
            return "File delivery refused: the file is too large or its size could not be verified."
        data = await workspace.read_bytes(actual)
    except Exception:
        logger.warning("requested_channel_file_unreadable", exc_info=True)
        return "File delivery failed: the workspace file could not be read."
    if len(data) > MAX_OUTBOUND_BYTES:
        return "File delivery refused: the file exceeds the attachment size limit."
    filename = posixpath.basename(normalized)
    outbound.append(
        OutgoingAttachment(
            filename=filename,
            content=data,
            mime_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
        )
    )
    return f"Queued {filename!r} for attachment with the final reply; delivery is pending."


async def files_written(workspace: Workspace, before: set[str] | None) -> DeliveredFiles:
    """What the agent produced this turn, ready to post.

    `before` is the set of paths the workspace held when the turn started, so this
    is what the turn *added*. Compared against a snapshot rather than against
    modification times: a state backend has none, and a container's clock is not
    ours to trust.

    `None` means the snapshot could not be taken, and nothing is posted. It cannot
    be treated as "the workspace was empty": this function answers
    `paths - before`, so an empty `before` makes *every file in the workspace* read
    as this turn's output - and under `agent` or `channel` scope those are
    somebody else's files, on their way into a shared channel. Posting nothing is
    the failure worth having.

    A file the agent overwrote is deliberately not included. Rewriting a file it
    already had is ordinary work - a script it is iterating on - and posting it on
    every turn would fill the channel with the same attachment.

    Never raises. This runs after an answer somebody is waiting for; a workspace
    that cannot be listed means a reply with no attachments, not a lost reply.
    """
    if before is None:
        return DeliveredFiles(attachments=[], refused=[])
    try:
        paths = await _workspace_paths(workspace)
    except Exception:
        logger.warning("outbound_attachment_scan_failed", exc_info=True)
        return DeliveredFiles(attachments=[], refused=[])

    new = sorted(paths - before)
    attachments: list[OutgoingAttachment] = []
    refused: list[str] = []

    for path in new:
        # Normalized first: a container's `find` answers `./tool_output/...`, which
        # stripping the slash alone left looking like an agent's file.
        if posixpath.normpath(path).lstrip("/").startswith(_NOT_THE_AGENTS):
            continue
        if len(attachments) >= MAX_OUTBOUND_FILES:
            refused.append(path)
            continue
        try:
            data = await workspace.read_bytes(path)
        except Exception:
            logger.info("outbound_attachment_unreadable", extra={"path": path})
            continue
        if len(data) > MAX_OUTBOUND_BYTES:
            refused.append(path)
            continue
        attachments.append(
            OutgoingAttachment(
                filename=path.rsplit("/", 1)[-1],
                content=data,
                # Guessed from the name, not fixed at `application/octet-stream`.
                # A chart is the commonest thing an agent produces, and a PNG
                # posted as an opaque blob is a file somebody has to download to
                # find out it was the picture they asked for. Guessing from the
                # extension rather than sniffing the bytes: the name is what the
                # agent chose, and a wrong guess here costs a preview rather than
                # anything a platform acts on.
                mime_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
            )
        )

    return DeliveredFiles(attachments=attachments, refused=refused)


async def workspace_snapshot(workspace: Workspace) -> set[str] | None:
    """Every path the workspace holds right now, or `None` if it could not be read.

    Taken before the turn so what it added can be told from what it already had.

    `None` rather than an empty set, which is the whole point of the return type.
    An empty set does not mean "nothing to compare against" - it means "the
    workspace was empty", and `files_written` answers `paths - before`, so every
    file already in the workspace would read as this turn's output. Under `agent`
    or `channel` scope those files belong to other people, and up to
    `MAX_OUTBOUND_FILES` of them would be posted into a shared channel.

    This needs only a *transient* failure to happen: both functions call
    `_workspace_paths`, so a persistently broken listing fails both and posts
    nothing. A remote host reached over HTTP is exactly what supplies a transient
    one.
    """
    if isinstance(workspace.backend, DeviceWorkspace) and workspace.backend.whole_computer:
        # A home directory is not an output folder. Never crawl or upload its
        # contents implicitly when the person grants access to their computer.
        return None
    try:
        return await _workspace_paths(workspace)
    except Exception:
        logger.warning("workspace_snapshot_failed", exc_info=True)
        return None


async def _workspace_paths(workspace: Workspace) -> set[str]:
    """Every file in the workspace's working directory, dotfiles included.

    One `find` where the workspace runs commands, so a container answers in a
    single round trip rather than one per directory; a walk of its listings where
    it does not, which for a stored document is a walk of memory. Either way a
    dotfile is in it - a `.env` the agent wrote before the turn and wrote again
    during it must not read as new and get posted into the channel.

    **The root is the working directory, `.`.** `/` is the top of a document's
    namespace and, to a shell, the machine: on a container a snapshot rooted
    there was 2540 paths of `/proc` and `/usr`, taken twice per turn, so "what
    did the agent write" was decided by whether `/proc` had changed (#1039).

    Raises:
        RuntimeError: The `find` failed - the callers turn that into "no snapshot".
    """
    # The person's computer prompts for every full-access shell command. A
    # platform-owned snapshot must use its file API, never ask to run `find`.
    if isinstance(workspace.backend, SupportsCommands) and not isinstance(
        workspace.backend, DeviceWorkspace
    ):
        result = await workspace.run(["find", ".", "-type", "f"])
        if result.exit_code != 0:
            raise RuntimeError(f"listing the workspace exited {result.exit_code}")
        return {line for line in result.stdout.splitlines() if line}
    return await _walk(workspace, await workspace.working_dir())


async def _walk(workspace: Workspace, directory: str) -> set[str]:
    paths: set[str] = set()
    for entry in await workspace.list_dir(directory):
        if entry.is_dir:
            paths |= await _walk(workspace, entry.path)
        else:
            paths.add(entry.path)
    return paths
