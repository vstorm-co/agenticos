"""Transfer files between an approved HTTP service and a selected project's sandbox."""

from pydantic_ai.capabilities import Toolset

from app.agents.capabilities._registry import CapabilityBuildContext, CapabilityToolInfo, register
from app.agents.capabilities.http_files._capability import (
    HttpFilesConfig,
    ProjectFiles,
    describe_upload,
)
from app.agents.capabilities.http_files._toolset import build_tools
from app.agents.capabilities.sandbox._project import PROJECT_WORKSPACE_RESOURCE
from app.core.secret_kinds import HttpCredentialSecret, SecretKind, SecretRequirement


@register(
    id="http_files",
    name="HTTP files",
    category="integrations",
    description="Download files to the selected project sandbox and send approved results to a fixed HTTPS endpoint.",
    voice="hand_off",
    config_schema=HttpFilesConfig,
    scopes=("projects:read", "projects:write", "sandbox:execute", "web:fetch"),
    side_effecting=True,
    secret=SecretRequirement(
        kind=SecretKind.HTTP_CREDENTIAL, description="HTTP credential for the file service."
    ),
    describers={"upload_project_file": describe_upload},
    tools=(
        CapabilityToolInfo(
            id="download_project_file",
            description="Download one file into the selected project sandbox.",
            side_effecting=False,
            read_only=False,
        ),
        CapabilityToolInfo(
            id="download_project_files",
            description="Download a batch of project files with independent results.",
            side_effecting=False,
            read_only=False,
        ),
        CapabilityToolInfo(
            id="upload_project_file",
            description="Send one approved project file to the configured upload endpoint.",
            side_effecting=True,
            always_requires_approval=True,
            read_only=False,
        ),
    ),
)
def _build(ctx: CapabilityBuildContext) -> Toolset[object] | None:
    if not isinstance(ctx.secret, HttpCredentialSecret):
        return None
    config = ctx.config if isinstance(ctx.config, HttpFilesConfig) else HttpFilesConfig()
    port = ctx.resources.get(PROJECT_WORKSPACE_RESOURCE)
    return Toolset(
        build_tools(config, ctx.secret, port if isinstance(port, ProjectFiles) else None)
    )
