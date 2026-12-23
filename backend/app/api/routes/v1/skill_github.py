"""Skills imported from a public GitHub repository, and the updates it brings them.

The two routes that find and import skills ask for `skills:create`. The routes on
one skill carry no role gate, as the other skill routes do not: `SkillGitHubService`
resolves the caller's access to that skill, grants included.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Auth, SkillGitHubSvc, require
from app.core.permissions import Perm
from app.schemas.skill_github import (
    CommitSha,
    GitHubAttention,
    GitHubAutoPublish,
    GitHubFileDiff,
    GitHubPublish,
    GitHubSkillsLink,
    GitHubSkillsLinked,
    GitHubSkillsPreview,
    GitHubSkillsRead,
    SkillGitHubRead,
)

router = APIRouter()


@router.post(
    "/github/preview",
    response_model=GitHubSkillsPreview,
    dependencies=[Depends(require(Perm.SKILLS_CREATE))],
)
async def preview_github_skills(data: GitHubSkillsRead, service: SkillGitHubSvc, ctx: Auth) -> Any:
    """The skills a public repository holds at the newest commit of a branch. Creates nothing."""
    return await service.preview(ctx, data)


@router.post(
    "/github/import",
    response_model=GitHubSkillsLinked,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Perm.SKILLS_CREATE))],
)
async def import_github_skills(data: GitHubSkillsLink, service: SkillGitHubSvc, ctx: Auth) -> Any:
    """Import the chosen folders at the previewed commit as private skills that follow the branch.

    All of them or none: a name already taken is refused and never replaced. Scripts are
    stored as files, never run.
    """
    return await service.link(ctx, data)


@router.get(
    "/github/attention",
    response_model=GitHubAttention,
    dependencies=[Depends(require(Perm.SKILLS_VIEW))],
)
async def list_github_attention(service: SkillGitHubSvc, ctx: Auth) -> Any:
    """The followed skills with an update to review, a failed check or automatic publishing paused.

    Of every skill the caller may see, by name, with `total` when there are more than are
    listed. Without any text.
    """
    return await service.attention(ctx)


@router.get("/{skill_id}/github", response_model=SkillGitHubRead)
async def get_skill_github(skill_id: UUID, service: SkillGitHubSvc, ctx: Auth) -> Any:
    """What the skill follows, how the last check went, and the update waiting for approval."""
    return await service.read(ctx, skill_id)


@router.get("/{skill_id}/github/update/file", response_model=GitHubFileDiff)
async def compare_skill_github_file(
    skill_id: UUID,
    service: SkillGitHubSvc,
    ctx: Auth,
    name: str = Query(max_length=128, description="A file of the update, by name"),
    commit_sha: CommitSha = Query(description="The waiting update's commit"),
) -> Any:
    """One file of the waiting update beside the one published now."""
    return await service.compare(ctx, skill_id, name=name, commit_sha=commit_sha)


@router.post("/{skill_id}/github/check", response_model=SkillGitHubRead)
async def check_skill_github(skill_id: UUID, service: SkillGitHubSvc, ctx: Auth) -> Any:
    """Look at GitHub now. What could not be read is answered as `problem`, not refused."""
    return await service.check(ctx, skill_id)


@router.post("/{skill_id}/github/publish", response_model=SkillGitHubRead)
async def publish_skill_github(
    skill_id: UUID, data: GitHubPublish, service: SkillGitHubSvc, ctx: Auth
) -> Any:
    """Approve the reviewed commit: it becomes main's newest version, live for its followers."""
    return await service.publish(ctx, skill_id, data.commit_sha)


@router.put("/{skill_id}/github/auto-publish", response_model=SkillGitHubRead)
async def set_skill_github_auto_publish(
    skill_id: UUID, data: GitHubAutoPublish, service: SkillGitHubSvc, ctx: Auth
) -> Any:
    """Let updates that change only visible `.md` and `.txt` files publish by themselves.

    Turning it on takes an owner or administrator who may edit the skill, signed in
    themselves; it runs on their authority and pauses once they lose it.
    """
    return await service.set_auto_publish(ctx, skill_id, enabled=data.enabled)


@router.delete("/{skill_id}/github", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def unlink_skill_github(skill_id: UUID, service: SkillGitHubSvc, ctx: Auth) -> None:
    """Stop following GitHub. The skill, its versions and their commits stay, editable here."""
    await service.unlink(ctx, skill_id)
