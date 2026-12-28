"""Skills that follow a public GitHub folder: finding, importing, checking, publishing.

**A link makes GitHub the writer of main.** Every folder a person picks becomes one
private skill whose main line then takes its text from there alone; a fork of it is
edited here as any other. Unlinking gives main back.

**An update waits for a person.** A check stores the branch's newest change to a skill
whole, and publishing it is approving that commit: what was read is what goes live, and
a later commit is a new update to read. An owner or administrator may let a skill's
updates publish by themselves, and then only one whose every change is to a visible
`.md` or `.txt` does - and only while that person may still publish the skill.

**A check never makes a skill worse.** One that cannot read the folder says why and
leaves main as it is. A check goes to GitHub before it takes any lock, so what it
writes is refused when another check of the skill finished first.
"""

import hashlib
import json
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any, Literal
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.skills import SkillBody
from app.core.audit import record_audit
from app.core.blocking import run_blocking
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.github_public import (
    GitHubProblem,
    GitHubReadError,
    Head,
    TreeEntry,
    reading_github,
)
from app.core.hidden_text import holds_refused, unix_newlines_in
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.core.skill_files import MAX_SKILL_PACKAGE_BYTES, MAX_SKILL_PACKAGE_FILES
from app.db.models.skill import Skill
from app.db.models.skill_github import (
    AutoPublish,
    CandidateFile,
    SkillCandidate,
    SkillGitHubSource,
)
from app.db.models.skill_version import SkillVersion, VersionOrigin
from app.repositories import skill_github_repo, skill_repo, skill_version_repo
from app.schemas.skill_github import (
    GitHubAttention,
    GitHubFile,
    GitHubFileChange,
    GitHubFileDiff,
    GitHubSkillPreview,
    GitHubSkillsLink,
    GitHubSkillsLinked,
    GitHubSkillsPreview,
    GitHubSkillsRead,
    GitHubUpdate,
    LinkedSkill,
    SkillGitHubRead,
    SkillNeedingAttention,
)
from app.services import proposal_reach
from app.services.access import SKILL, resolve_access, visible_resource_ids
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.notifications import NotificationService
from app.services.personal_policy import as_themselves
from app.services.skill_library import MANIFEST
from app.services.skill_package import SkillPackage, read_package_files
from app.services.skill_versions import SkillVersionService
from app.services.skill_workspace import render_body
from app.services.skills import SkillService, github_status
from app.worker.jobs import CHECK_GITHUB_SKILLS, CheckGitHubSkills

_CHECK_EVERY = timedelta(days=1)
_RETRY_AFTER = timedelta(hours=1)
"""After GitHub did not answer, which says nothing about the skill."""

BRANCHES_PER_SWEEP = 15
"""shortcut: GitHub answers 60 unauthenticated requests an hour for one address, and a
changed branch takes three. An hourly sweep of 15 leaves room for people importing, and
checks 360 branches a day; following more needs an authenticated client."""

_LISTED_SKILLS = 200
"""shortcut: a repository's first 200 skill folders are offered; one with more needs a
folder to look in."""

_ATTENTION_LISTED = 50
"""How many skills the dashboard is given; it is told how many more there are."""

_MANIFEST_BYTES = 256 * 1024
"""The largest `SKILL.md` imported: the preview reads every one of a repository."""

_COMPARED_BYTES = 1024 * 1024
"""The largest file whose text is sent to be compared on screen."""

_TEXT_SUFFIXES = (".md", ".txt")

_REFUSALS: dict[GitHubProblem, str] = {
    GitHubProblem.NOT_FOUND: (
        "GitHub has no public repository by that name. Private repositories are not supported."
    ),
    GitHubProblem.MOVED: (
        "This repository was renamed or moved on GitHub. Use the address it has now."
    ),
    GitHubProblem.BRANCH_MISSING: "The repository has no such branch, or no commit on it yet.",
    GitHubProblem.SKILL_MISSING: "The folder has no SKILL.md at that commit.",
    GitHubProblem.UNSUPPORTED_FILES: (
        "The folder holds a symlink or a submodule, which a skill cannot carry."
    ),
    GitHubProblem.TOO_LARGE: "This is larger than a skill import may be.",
    GitHubProblem.RATE_LIMITED: (
        "GitHub is refusing more requests from this server for now. Try again in an hour."
    ),
    GitHubProblem.UNAVAILABLE: "GitHub did not give a usable answer. Try again in a moment.",
}


@asynccontextmanager
async def _refusing() -> AsyncGenerator[None]:
    """Say to the person waiting why GitHub could not be read, on the input it is about."""
    try:
        yield
    except GitHubReadError as exc:
        message = _REFUSALS[exc.problem]
        if exc.problem.transient:
            raise ExternalServiceError(message=message, details={"reason": exc.problem}) from exc
        field = "branch" if exc.problem is GitHubProblem.BRANCH_MISSING else "repository"
        raise refused_field(field, message, reason=exc.problem) from exc


@dataclass(frozen=True, slots=True)
class SkillFolder:
    """One folder with a `SKILL.md`, and the files that are its own."""

    path: str
    manifest: TreeEntry
    files: tuple[TreeEntry, ...]
    """All of them, `SKILL.md` included, by their path in the repository."""

    @property
    def problem(self) -> GitHubProblem | None:
        if any(not file.regular for file in self.files):
            return GitHubProblem.UNSUPPORTED_FILES
        if (
            self.manifest.size > _MANIFEST_BYTES
            or len(self.files) > MAX_SKILL_PACKAGE_FILES
            or self.size_bytes > MAX_SKILL_PACKAGE_BYTES
        ):
            return GitHubProblem.TOO_LARGE
        return None

    @property
    def size_bytes(self) -> int:
        return sum(file.size for file in self.files)

    def name_of(self, file: TreeEntry) -> str:
        return file.path[len(self.path) + 1 :] if self.path else file.path


def _folder_of(path: str) -> str:
    return path.rpartition("/")[0]


def _hidden(path: str) -> bool:
    return any(part.startswith(".") for part in path.split("/"))


def skill_folders(tree: Sequence[TreeEntry]) -> dict[str, SkillFolder]:
    """The skills of a commit by folder: every visible folder holding a `SKILL.md`.

    A file belongs to the nearest folder above it that has one, so a skill nested in
    another is its own and no file is imported twice. Folders under a dot, where tools
    keep their copies of a skill, are not offered, and a skill at the root leaves out
    the repository's own dot files: they configure the repository, not the skill.
    """
    manifests = {
        _folder_of(entry.path): entry
        for entry in tree
        if entry.regular and PurePosixPath(entry.path).name == MANIFEST
    }
    owned: dict[str, list[TreeEntry]] = {folder: [] for folder in manifests}
    for entry in tree:
        if entry.type == "tree":
            continue
        folder = _folder_of(entry.path)
        while folder not in owned and folder:
            folder = _folder_of(folder)
        if folder not in owned or (not folder and entry.path.startswith(".")):
            continue
        owned[folder].append(entry)
    return {
        folder: SkillFolder(path=folder, manifest=manifests[folder], files=tuple(files))
        for folder, files in sorted(owned.items())
        if not _hidden(folder)
    }


async def _package(folder: SkillFolder, bodies: Sequence[bytes]) -> SkillPackage:
    """The folder as the package parser reads one, the same rules an uploaded folder meets."""
    return await run_blocking(
        read_package_files,
        [(folder.name_of(file), raw) for file, raw in zip(folder.files, bodies, strict=True)],
    )


def _read_manifests(bodies: Sequence[bytes]) -> list[SkillPackage | None]:
    """Each `SKILL.md` read on its own; null for one that is not a skill's."""
    read: list[SkillPackage | None] = []
    for body in bodies:
        try:
            read.append(read_package_files([(MANIFEST, body)]))
        except BadRequestError:
            read.append(None)
    return read


@dataclass(frozen=True, slots=True)
class Followed:
    """What a check reads for one skill, copied off its row before going to GitHub."""

    skill_id: UUID
    organization_id: UUID
    name: str
    repository: str
    repository_id: int
    branch: str
    path: str
    commit_sha: str
    failed: bool

    @classmethod
    def of(cls, source: SkillGitHubSource, name: str) -> Followed:
        return cls(
            skill_id=source.skill_id,
            organization_id=source.organization_id,
            name=name,
            repository=source.repository,
            repository_id=source.repository_id,
            branch=source.branch,
            path=source.path,
            commit_sha=source.commit_sha,
            failed=source.error is not None,
        )

    def read_at(self, head: Head) -> bool:
        """Whether this commit was read already, and gave a skill."""
        return self.commit_sha == head.commit_sha and not self.failed


@dataclass(frozen=True, slots=True)
class Reading:
    """What a check found for one skill: a problem, or a commit and what it says there."""

    commit_sha: str | None = None
    package: SkillPackage | None = None
    """Null when the commit was read before."""
    executable: frozenset[str] = frozenset()
    """The package's files that git marks as executable, by name."""
    problem: GitHubProblem | None = None


class BranchCheck:
    """One look at a branch, for every skill that follows it."""

    def __init__(
        self,
        head: Head | GitHubProblem,
        folders: Mapping[str, SkillFolder],
    ) -> None:
        self._head = head
        self._folders = folders

    @classmethod
    async def start(cls, followers: Sequence[Followed]) -> BranchCheck:
        """Resolve the branch, and read its tree once when it moved for any of them.

        A branch that cannot be read is what every follower's :meth:`read` then says.
        """
        try:
            async with reading_github() as github:
                head = await github.head(followers[0].repository, followers[0].branch)
                seen = all(follower.read_at(head) for follower in followers)
                return cls(head, {} if seen else skill_folders(await github.tree(head)))
        except GitHubReadError as exc:
            return cls(exc.problem, {})

    async def read(self, follower: Followed) -> Reading:
        """The skill as the commit has it. Never raises for what GitHub or the folder says."""
        if isinstance(self._head, GitHubProblem):
            return Reading(problem=self._head)
        if follower.repository_id != self._head.repository_id:
            return Reading(problem=GitHubProblem.MOVED)
        if follower.read_at(self._head):
            return Reading(commit_sha=self._head.commit_sha)
        folder = self._folders.get(follower.path)
        if folder is None:
            return Reading(problem=GitHubProblem.SKILL_MISSING)
        if folder.problem is not None:
            return Reading(problem=folder.problem)
        try:
            async with reading_github() as github:
                bodies = await github.read(self._head, folder.files)
            package = await _package(folder, bodies)
        except GitHubReadError as exc:
            return Reading(problem=exc.problem)
        except BadRequestError:
            return Reading(problem=GitHubProblem.INVALID_SKILL)
        if package.metadata.name != follower.name:
            return Reading(problem=GitHubProblem.SKILL_RENAMED)
        return Reading(
            commit_sha=self._head.commit_sha,
            package=package,
            executable=frozenset(folder.name_of(file) for file in folder.files if file.executable),
        )


def _candidate_of(package: SkillPackage) -> SkillCandidate:
    return SkillCandidate(
        description=package.metadata.description,
        content=package.metadata.content,
        manifest_metadata=package.metadata.manifest_metadata,
        files=[
            CandidateFile(
                name=file.name,
                sha256=listed.sha256,
                size_bytes=listed.size_bytes,
                encoding=file.body.encoding,
                content=file.body.content,
            )
            for file, listed in zip(package.resources, package.files(), strict=True)
        ],
        executable=[],
    )


def _instructions(
    description: str, content: str, metadata: Mapping[str, JsonValue]
) -> tuple[str, str, str]:
    """What `SKILL.md` says, comparable: a boolean is not the number it equals."""
    return description, content, json.dumps(dict(metadata), sort_keys=True)


def _manifests(skill: Skill, update: SkillCandidate) -> tuple[str, str]:
    """`SKILL.md` as main has it and as the update would, each whole with its frontmatter."""
    body = SkillBody(
        description=update["description"],
        content=update["content"],
        manifest_metadata=update["manifest_metadata"],
    )
    return render_body(skill), render_body(skill, body)


def _changes(skill: Skill, version: SkillVersion, update: SkillCandidate) -> list[GitHubFileChange]:
    """What publishing the update would change, the instructions first and then by name.

    `version` is main's newest, which the `skill` row says too.
    """
    changes: list[GitHubFileChange] = []
    before = _instructions(version.description, version.content, version.manifest_metadata or {})
    after = _instructions(update["description"], update["content"], update["manifest_metadata"])
    if before != after:
        published, updated = _manifests(skill, update)
        changes.append(
            GitHubFileChange(
                name=MANIFEST,
                change="changed",
                size_bytes=len(updated.encode()),
                previous_size_bytes=len(published.encode()),
            )
        )
    new = {file["name"]: file for file in update["files"]}
    for name in sorted({*version.resources, *new}):
        was, now = version.resources.get(name), new.get(name)
        if was is not None and now is not None and was["sha256"] == now["sha256"]:
            continue
        change: Literal["added", "changed", "removed"] = (
            "added" if was is None else "removed" if now is None else "changed"
        )
        changes.append(
            GitHubFileChange(
                name=name,
                change=change,
                size_bytes=None if now is None else now["size_bytes"],
                previous_size_bytes=None if was is None else was["size_bytes"],
            )
        )
    return changes


def _text_only(
    skill: Skill,
    version: SkillVersion,
    update: SkillCandidate,
    changes: Sequence[GitHubFileChange],
) -> bool:
    """Whether every change is from and to text a person can read, and hides nothing.

    What is taken away counts as much as what comes: a binary or a script may be called
    `notes.md`, and removing one or writing text over it is no change of text. A change
    whose file is not found on the side that should have it is never one of text.
    """
    changed = {change.name for change in changes}
    names = changed - {MANIFEST}
    if any(_hidden(name) or not name.lower().endswith(_TEXT_SUFFIXES) for name in names):
        return False
    if changed & set(update["executable"]):
        return False
    was, now = version.resources, {file["name"]: file for file in update["files"]}
    published = {file.name: file.content for file in skill.resources}
    if not names <= was.keys() | now.keys() or not names & was.keys() <= published.keys():
        return False
    if any(
        side[name].get("encoding", "utf8") != "utf8"
        for side in (was, now)
        for name in names & side.keys()
    ):
        return False
    contents = [published[name] for name in names & was.keys()]
    contents += [now[name]["content"] for name in names & now.keys()]
    if any(content.lstrip("\ufeff").startswith("#!") for content in contents):
        return False
    texts: list[JsonValue] = [*names, *contents]
    if MANIFEST in changed:
        texts += [skill.description, skill.content, skill.manifest_metadata]
        texts += [update["description"], update["content"], update["manifest_metadata"]]
    return not holds_refused(unix_newlines_in(texts))


def _comparable(encoding: str, size_bytes: int) -> bool:
    return encoding == "utf8" and size_bytes <= _COMPARED_BYTES


class SkillGitHubService:
    """Import an organization's skills from public GitHub folders, and keep them checked."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.skills = SkillService(db)
        self.versions = SkillVersionService(db)

    async def preview(self, ctx: AuthContext, data: GitHubSkillsRead) -> GitHubSkillsPreview:
        """The skills a repository holds, each with its files, read at one commit.

        Only every `SKILL.md` is downloaded; the other files are listed by the commit.

        Raises:
            BadRequestError: The repository or branch cannot be read, and why.
            ExternalServiceError: GitHub did not answer, or refuses more requests for now.
        """
        async with _refusing(), reading_github() as github:
            head = await github.head(data.repository, data.branch)
            folders = list(skill_folders(await github.tree(head)).values())
            listed = folders[:_LISTED_SKILLS]
            readable = [folder for folder in listed if folder.problem is None]
            bodies = await github.read(head, [folder.manifest for folder in readable])
        manifests = dict(
            zip(
                (folder.path for folder in readable),
                await run_blocking(_read_manifests, bodies),
                strict=True,
            )
        )
        taken = await skill_repo.get_by_names(
            self.db,
            {package.metadata.name for package in manifests.values() if package is not None},
            organization_id=ctx.organization_id,
        )
        return GitHubSkillsPreview(
            repository=head.repository,
            branch=head.branch,
            commit_sha=head.commit_sha,
            skills=[self._listed(folder, manifests.get(folder.path), taken) for folder in listed],
            total=len(folders),
        )

    @staticmethod
    def _listed(
        folder: SkillFolder, package: SkillPackage | None, taken: Mapping[str, Skill]
    ) -> GitHubSkillPreview:
        metadata = None if package is None else package.metadata
        problem = folder.problem or (GitHubProblem.INVALID_SKILL if metadata is None else None)
        return GitHubSkillPreview(
            path=folder.path,
            name=None if metadata is None else metadata.name,
            description=None if metadata is None else metadata.description,
            files=[
                GitHubFile(name=folder.name_of(file), size_bytes=file.size) for file in folder.files
            ],
            problem=problem
            or ("name_taken" if metadata is not None and metadata.name in taken else None),
        )

    async def link(self, ctx: AuthContext, data: GitHubSkillsLink) -> GitHubSkillsLinked:
        """Import the chosen folders as private skills that follow the branch, all or none.

        The commit is the one previewed: GitHub serves any commit of any copy of a
        repository under its name, so only the branch's own newest one is taken.

        Raises:
            BadRequestError: A folder cannot be imported, and why.
            ConcurrentChangeError: The branch has a newer commit than the one previewed.
            AlreadyExistsError: A name is taken, by a skill here or by another chosen folder.
            ExternalServiceError: GitHub did not answer, or refuses more requests for now.
        """
        async with _refusing(), reading_github() as github:
            head = await github.head(data.repository, data.branch)
            if head.commit_sha != data.commit_sha:
                raise ConcurrentChangeError(
                    message=(
                        "The branch has a newer commit than the one you looked at. Look at the "
                        "repository again before importing."
                    ),
                    details={"commit_sha": head.commit_sha},
                )
            folders = skill_folders(await github.tree(head))
            chosen = [self._importable(folders, path) for path in dict.fromkeys(data.paths)]
            if (
                sum(len(folder.files) for folder in chosen) > MAX_SKILL_PACKAGE_FILES
                or sum(folder.size_bytes for folder in chosen) > MAX_SKILL_PACKAGE_BYTES
            ):
                raise refused_field(
                    "paths", "Together these are too large for one import. Choose fewer skills."
                )
            bodies = [await github.read(head, folder.files) for folder in chosen]
        packages: list[tuple[SkillFolder, SkillPackage]] = []
        for folder, read in zip(chosen, bodies, strict=True):
            try:
                packages.append((folder, await _package(folder, read)))
            except BadRequestError as exc:
                raise refused_field(
                    "paths", f"{folder.path or head.repository}: {exc.message}"
                ) from exc
        await self._refuse_taken(ctx, [package.metadata.name for _, package in packages])
        linked: list[LinkedSkill] = []
        try:
            async with self.db.begin_nested():
                for folder, package in packages:
                    linked.append(await self._create(ctx, head, folder, package))
        except IntegrityError as exc:
            raise AlreadyExistsError(
                message="Somebody just added a skill by one of these names. Nothing was imported."
            ) from exc
        return GitHubSkillsLinked(skills=linked)

    @staticmethod
    def _importable(folders: Mapping[str, SkillFolder], path: str) -> SkillFolder:
        folder = folders.get(path)
        if folder is not None and folder.problem is None:
            return folder
        problem = None if folder is None else folder.problem
        problem = problem or GitHubProblem.SKILL_MISSING
        raise refused_field("paths", f"{path}: {_REFUSALS[problem]}", reason=problem)

    async def _refuse_taken(self, ctx: AuthContext, names: Sequence[str]) -> None:
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise AlreadyExistsError(
                message=(
                    f"More than one of these folders calls its skill {', '.join(repeated)}. "
                    "Choose one of them."
                ),
                details={"names": repeated},
            )
        taken = sorted(
            await skill_repo.get_by_names(self.db, set(names), organization_id=ctx.organization_id)
        )
        if taken:
            raise AlreadyExistsError(
                message=(
                    f"The organization already has a skill called {', '.join(taken)}. An import "
                    "never replaces a skill, so nothing was imported."
                ),
                details={"names": taken},
            )

    async def _create(
        self, ctx: AuthContext, head: Head, folder: SkillFolder, package: SkillPackage
    ) -> LinkedSkill:
        metadata = package.metadata
        skill = await self.skills.create(
            ctx,
            name=metadata.name,
            description=metadata.description,
            content=metadata.content,
            category=metadata.category,
            manifest_metadata=metadata.manifest_metadata,
            source=None,
        )
        origin = VersionOrigin(
            repository=head.repository,
            branch=head.branch,
            path=folder.path,
            commit_sha=head.commit_sha,
        )
        await self.skills.publish_github(ctx, skill, _candidate_of(package), origin=origin)
        now = datetime.now(UTC)
        await skill_github_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            skill_id=skill.id,
            repository=head.repository,
            repository_id=head.repository_id,
            branch=head.branch,
            path=folder.path,
            commit_sha=head.commit_sha,
            last_checked_at=now,
            next_check_at=now + _CHECK_EVERY,
        )
        await self._audit(ctx, skill, "skill.github_linked", {**origin})
        return LinkedSkill(id=skill.id, name=skill.name)

    async def _audit(
        self, ctx: AuthContext | None, skill: Skill, action: str, details: dict[str, Any]
    ) -> None:
        await record_audit(
            self.db,
            actor_user_id=None if ctx is None else ctx.subject_id,
            organization_id=skill.organization_id,
            action=action,
            target_type="skill",
            target_id=str(skill.id),
            details={"name": skill.name, **details},
        )

    async def _source(self, skill: Skill, *, with_candidate: bool = True) -> SkillGitHubSource:
        source = await skill_github_repo.get(
            self.db,
            skill.id,
            organization_id=skill.organization_id,
            with_candidate=with_candidate,
        )
        if source is None:
            raise NotFoundError(
                message="This skill does not follow a GitHub repository",
                details={"skill_id": skill.id},
            )
        return source

    async def _locked(self, ctx: AuthContext, skill_id: UUID) -> tuple[Skill, SkillGitHubSource]:
        """The skill, locked, for a caller who may edit it, with what it follows."""
        skill = await self.skills.get(ctx, skill_id, perm=Perm.SKILLS_EDIT)
        locked = await skill_repo.lock(self.db, skill.id)
        if locked is None:
            raise NotFoundError(message="Skill not found", details={"skill_id": skill_id})
        return locked, await self._source(locked)

    async def _main(self, skill: Skill) -> SkillVersion:
        assert skill.latest_version_id is not None, "a linked skill has its imported version"
        version = await skill_version_repo.get_version(
            self.db,
            skill.latest_version_id,
            organization_id=skill.organization_id,
            skill_id=skill.id,
        )
        assert version is not None, "main's newest version goes with the skill"
        return version

    async def attention(self, ctx: AuthContext) -> GitHubAttention:
        """The followed skills the caller may see that wait for somebody, for the dashboard."""
        shared = await visible_resource_ids(
            self.db, ctx, resource_type=SKILL, perm=Perm.SKILLS_VIEW
        )
        found, total = await skill_github_repo.needing_attention(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            view_scope=PrincipalService.scope_for(ctx, Perm.SKILLS_VIEW),
            shared_ids=shared or [],
            limit=_ATTENTION_LISTED,
        )
        return GitHubAttention(
            items=[
                SkillNeedingAttention(id=source.skill_id, name=name, github=github_status(source))
                for source, name in found
            ],
            total=total,
        )

    async def read(self, ctx: AuthContext, skill_id: UUID) -> SkillGitHubRead:
        """What the skill follows and the update waiting on it, for whoever may view it."""
        skill = await self.skills.get(ctx, skill_id)
        source = await self._source(skill)
        version = await self._main(skill)
        assert version.origin is not None, "a linked main is written from GitHub alone"
        update = None
        if (
            source.candidate is not None
            and source.candidate_sha is not None
            and source.candidate_found_at is not None
        ):
            changes = _changes(skill, version, source.candidate)
            update = GitHubUpdate(
                commit_sha=source.candidate_sha,
                found_at=source.candidate_found_at,
                files=changes,
                text_only=_text_only(skill, version, source.candidate, changes),
            )
        return SkillGitHubRead(
            repository=source.repository,
            branch=source.branch,
            path=source.path,
            published_commit_sha=version.origin["commit_sha"],
            last_checked_at=source.last_checked_at,
            problem=None if source.error is None else GitHubProblem(source.error),
            auto_publish=AutoPublish(source.auto_publish),
            can_enable_auto_publish=await self._may_enable(ctx, skill),
            update=update,
        )

    @staticmethod
    def _reviewed(source: SkillGitHubSource, commit_sha: str) -> SkillCandidate:
        """The waiting update, only as the commit the caller read."""
        if source.candidate is None or source.candidate_sha != commit_sha:
            raise ConcurrentChangeError(
                message=(
                    "This update was replaced by a newer one, or is published already. Review "
                    "what waits now."
                ),
                details={"commit_sha": source.candidate_sha},
            )
        return source.candidate

    async def compare(
        self, ctx: AuthContext, skill_id: UUID, *, name: str, commit_sha: str
    ) -> GitHubFileDiff:
        """One file of the waiting update beside main's, as text."""
        skill = await self.skills.get(ctx, skill_id)
        update = self._reviewed(await self._source(skill), commit_sha)
        if name == MANIFEST:
            before, after = _manifests(skill, update)
            comparable = all(_comparable("utf8", len(text.encode())) for text in (before, after))
            return GitHubFileDiff(
                name=name,
                comparable=comparable,
                before=before if comparable else None,
                after=after if comparable else None,
            )
        was = (await self._main(skill)).resources.get(name)
        now = next((file for file in update["files"] if file["name"] == name), None)
        if was is None and now is None:
            raise NotFoundError(message="File not found", details={"name": name})
        comparable = (
            was is None or _comparable(was.get("encoding", "utf8"), was["size_bytes"])
        ) and (now is None or _comparable(now["encoding"], now["size_bytes"]))
        if not comparable:
            return GitHubFileDiff(name=name, comparable=False, before=None, after=None)
        stored = (
            {}
            if was is None
            else await skill_version_repo.get_files(
                self.db,
                organization_id=skill.organization_id,
                skill_id=skill.id,
                hashes=[was["sha256"]],
            )
        )
        return GitHubFileDiff(
            name=name,
            comparable=True,
            before=None if was is None else stored[was["sha256"]],
            after=None if now is None else now["content"],
        )

    async def check(self, ctx: AuthContext, skill_id: UUID) -> SkillGitHubRead:
        """Look at GitHub now for this skill alone; what went wrong is on what it answers."""
        skill = await self.skills.get(ctx, skill_id, perm=Perm.SKILLS_EDIT)
        follower = Followed.of(await self._source(skill, with_candidate=False), skill.name)
        branch = await BranchCheck.start([follower])
        await self.record(follower, await branch.read(follower))
        return await self.read(ctx, skill_id)

    async def publish(self, ctx: AuthContext, skill_id: UUID, commit_sha: str) -> SkillGitHubRead:
        """Make the reviewed update main's newest version, for every agent that follows it.

        Raises:
            ConcurrentChangeError: Another commit waits than the one reviewed, or none does.
        """
        skill, source = await self._locked(ctx, skill_id)
        await self._publish(ctx, skill, source, self._reviewed(source, commit_sha), automatic=False)
        return await self.read(ctx, skill_id)

    async def _publish(
        self,
        ctx: AuthContext,
        skill: Skill,
        source: SkillGitHubSource,
        update: SkillCandidate,
        *,
        automatic: bool,
    ) -> None:
        assert source.candidate_sha is not None, "an update waits as a commit"
        version = await self.skills.publish_github(
            ctx,
            skill,
            update,
            origin=VersionOrigin(
                repository=source.repository,
                branch=source.branch,
                path=source.path,
                commit_sha=source.candidate_sha,
            ),
            automatic=automatic,
        )
        await skill_github_repo.update(self.db, source=source, values=_NO_UPDATE)
        reached = await proposal_reach.reach(
            self.db,
            organization_id=skill.organization_id,
            kind="skill",
            resource_ids=[skill.id],
            fork_id=None,
        )
        for item in reached[skill.id]:
            await NotificationService(self.db).shared_change_applied(
                agent=item.agent,
                kind="skill",
                resource=skill,
                occurrence=str(version.id),
                actor_user_id=None if automatic else ctx.user_id,
            )

    async def _administers(self, ctx: AuthContext, skill: Skill) -> bool:
        """An owner or administrator who may edit the skill, as they are now."""
        return ctx.role in (OrgRoleName.OWNER, OrgRoleName.ADMIN) and await resolve_access(
            self.db, ctx, skill, Perm.SKILLS_EDIT, resource_type=SKILL
        )

    async def _may_enable(self, ctx: AuthContext, skill: Skill) -> bool:
        """Consent that stands after the request is a person's own, never a key's.

        Nobody gives it for an archived skill, which is read-only.
        """
        return (
            skill.archived_at is None and as_themselves(ctx) and await self._administers(ctx, skill)
        )

    async def set_auto_publish(
        self, ctx: AuthContext, skill_id: UUID, *, enabled: bool
    ) -> SkillGitHubRead:
        """Let text-only updates publish by themselves, on the caller's authority, or stop it.

        Raises:
            AuthorizationError: Turning it on, by anybody but an owner or administrator.
        """
        skill, source = await self._locked(ctx, skill_id)
        if enabled and not await self._may_enable(ctx, skill):
            raise AuthorizationError(
                message=(
                    "Only an owner or administrator of the organization who may edit this "
                    "skill can let its updates publish by themselves"
                )
            )
        await skill_github_repo.update(
            self.db,
            source=source,
            values={
                "auto_publish": (AutoPublish.ON if enabled else AutoPublish.OFF).value,
                "auto_publish_by_user_id": ctx.user_id if enabled else None,
            },
        )
        await self._audit(ctx, skill, "skill.github_auto_publish", {"enabled": enabled})
        return await self.read(ctx, skill_id)

    async def unlink(self, ctx: AuthContext, skill_id: UUID) -> None:
        """Stop following GitHub. The skill, its versions and the agents using it stay."""
        skill, source = await self._locked(ctx, skill_id)
        repository = source.repository
        await skill_github_repo.delete(self.db, source)
        await self._audit(ctx, skill, "skill.github_unlinked", {"repository": repository})

    async def followers(self, repository: str, branch: str) -> list[Followed]:
        """Every skill a check of the branch reads, in every organization."""
        return [
            Followed.of(source, name)
            for source, name in await skill_github_repo.followers(
                self.db, repository=repository, branch=branch
            )
        ]

    async def sweep(self) -> int:
        """Queue a check of each branch that is due, one for all the skills following it."""
        branches = await skill_github_repo.due_branches(
            self.db, now=datetime.now(UTC), limit=BRANCHES_PER_SWEEP
        )
        for repository, branch in branches:
            named = hashlib.sha256(f"{repository}\n{branch}".encode()).hexdigest()
            await enqueue(
                self.db,
                CHECK_GITHUB_SKILLS,
                CheckGitHubSkills(repository=repository, branch=branch),
                dedupe_key=f"github-skills:{named}",
                dedupe_active=True,
            )
        return len(branches)

    async def record(self, follower: Followed, reading: Reading) -> None:
        """Write what a check found, and publish it when it may go by itself.

        Nothing is written for a skill that was unlinked or archived meanwhile, or
        whose branch another check read further: this one is about a commit already
        behind.
        """
        skill = await skill_repo.lock(self.db, follower.skill_id)
        source = await skill_github_repo.get(
            self.db,
            follower.skill_id,
            organization_id=follower.organization_id,
            with_candidate=True,
        )
        if (
            skill is None
            or skill.archived_at is not None
            or source is None
            or source.commit_sha != follower.commit_sha
        ):
            return
        now = datetime.now(UTC)
        problem = reading.problem
        values: dict[str, Any]
        if problem is not None:
            values = {
                "error": problem.value,
                "next_check_at": now + (_RETRY_AFTER if problem.transient else _CHECK_EVERY),
            }
            if not problem.transient:
                # What waited is no longer what the branch says; main stays as it is.
                values |= {"last_checked_at": now, **_NO_UPDATE}
            await skill_github_repo.update(self.db, source=source, values=values)
            return
        values = {
            "error": None,
            "commit_sha": reading.commit_sha,
            "last_checked_at": now,
            "next_check_at": now + _CHECK_EVERY,
        }
        if reading.package is not None:
            update = _candidate_of(reading.package)
            changes = _changes(skill, await self._main(skill), update)
            update["executable"] = [
                change.name for change in changes if change.name in reading.executable
            ]
            if not changes:
                values |= _NO_UPDATE
            elif update != source.candidate:
                values |= {
                    "candidate": update,
                    "candidate_sha": reading.commit_sha,
                    "candidate_found_at": now,
                }
        await skill_github_repo.update(self.db, source=source, values=values)
        if source.auto_publish == AutoPublish.ON:
            await self._publish_unattended(skill, source)

    async def _publish_unattended(self, skill: Skill, source: SkillGitHubSource) -> None:
        """Publish a text-only update as whoever allowed it, if they still could themselves."""
        ctx = (
            None
            if source.auto_publish_by_user_id is None
            else await PrincipalService(self.db).for_deferred_member(
                organization_id=skill.organization_id, user_id=source.auto_publish_by_user_id
            )
        )
        if ctx is None or not await self._administers(ctx, skill):
            await skill_github_repo.update(
                self.db, source=source, values={"auto_publish": AutoPublish.PAUSED.value}
            )
            await self._audit(ctx, skill, "skill.github_auto_publish_paused", {})
            return
        update = source.candidate
        if update is None:
            return
        version = await self._main(skill)
        if _text_only(skill, version, update, _changes(skill, version, update)):
            await self._publish(ctx, skill, source, update, automatic=True)


_NO_UPDATE: dict[str, Any] = {
    "candidate": None,
    "candidate_sha": None,
    "candidate_found_at": None,
}
