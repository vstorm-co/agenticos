"""git against GitHub - clone, fetch and push with the person's own GitHub account."""

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.capabilities._registry import (
    CapabilityBuildContext,
    CapabilityToolInfo,
    register,
)
from app.agents.capabilities.github_git._capability import GithubGit
from app.agents.capabilities.github_git._credentials import GITHUB_CREDENTIALS, GithubCredentials
from app.agents.capabilities.sandbox import WORKSPACE_SHARED_RESOURCE
from app.agents.deps import AgentDeps

__all__ = [
    "GITHUB_CREDENTIALS",
    "GITHUB_GIT_CAPABILITY_ID",
    "GithubCredentials",
    "GithubGit",
    "GithubGitConfig",
]

GITHUB_GIT_CAPABILITY_ID = "github_git"


class GithubGitConfig(BaseModel):
    """When a push waits for a person."""

    push_approval: Literal["every_push", "protected_branches"] = Field(
        default="every_push",
        title="Which pushes ask first",
        description=(
            "With Human approval on for git_push: every push asks, or only a push to a "
            "protected branch, and every force push, asks while other branches go "
            "ahead."
        ),
        json_schema_extra={
            "x-enum-labels": {
                "every_push": "Every push asks",
                "protected_branches": "Only protected branches and force pushes ask",
            }
        },
    )
    protected_branches: list[str] = Field(
        default_factory=lambda: ["main", "master"],
        max_length=20,
        title="Protected branches",
        description=(
            "Exact branch names whose pushes always ask when only protected branches ask. "
            "The repository's default branch is not detected, so list it if it is not "
            "main or master."
        ),
    )


async def _unprotected_push(
    deps: AgentDeps, args: Mapping[str, Any], config: BaseModel | None
) -> bool:
    """A push of an ordinary branch, on a binding that lets those go unasked.

    A force push and a push to a protected branch still ask: those are the two
    that can lose somebody's work.
    """
    if not isinstance(config, GithubGitConfig) or config.push_approval != "protected_branches":
        return False
    branch = args.get("branch")
    if not isinstance(branch, str) or args.get("force") is True:
        return False
    return branch not in config.protected_branches


@register(
    id=GITHUB_GIT_CAPABILITY_ID,
    name="Git for GitHub",
    category="analysis",
    description=(
        "Clone, fetch and push GitHub repositories with git in the agent's sandbox, as "
        "the person talking to it, through their own GitHub connection. A whole branch "
        "moves in one call and the code never passes through the model."
    ),
    tools=(
        CapabilityToolInfo(
            id="git_clone",
            description=(
                "Clone a GitHub repository into the workspace with the person's own GitHub account."
            ),
            side_effecting=False,
        ),
        CapabilityToolInfo(
            id="git_fetch",
            description=(
                "Fetch every branch of a cloned repository's GitHub `origin`, "
                "with the person's account."
            ),
            side_effecting=False,
        ),
        CapabilityToolInfo(
            id="git_push",
            description=(
                "Push a local branch to the repository's GitHub `origin`, "
                "with the person's account."
            ),
        ),
    ),
    config_schema=GithubGitConfig,
    # It runs git in the workspace's shell, which is what this scope gates.
    scopes=("sandbox:execute",),
    side_effecting=True,
    released_when={"git_push": _unprotected_push},
)
def _build(ctx: CapabilityBuildContext) -> GithubGit[Any]:
    credentials = ctx.resources.get(GITHUB_CREDENTIALS)
    return GithubGit(
        credentials=credentials if isinstance(credentials, GithubCredentials) else None,
        shared=ctx.resources.get(WORKSPACE_SHARED_RESOURCE) is True,
    )
