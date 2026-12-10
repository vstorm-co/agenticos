"""The agent templates this platform ships with, read off disk.

A template is what a skill folder is, one level up: `AGENT.md` carries the
name, description and the assembly in YAML frontmatter, and the body below it is
the agent's instructions. Same shape and the same parser as the
[skill gallery][app.services.skill_library], for the same reason - the format a
thing is stored in should be the format somebody reads it in.

**What a template cannot carry is the whole difficulty.** An `AgentSpec` names
its skills, collections, context files and MCP servers by UUID, and a folder
shipped in an image knows none of them. So a template names skills by their
*gallery key* - or, for one bundled with every organization, by its library
folder - MCP servers by their *catalog key*, and says which things a person has
to attach themselves. Installing resolves what it can and leaves the rest
visible rather than guessing.

Which is also why an installed template is a **draft**. An agent whose knowledge
collection has not been attached yet would answer its first question from the
model's own memory, confidently and from nowhere - so the last step is a person
reading the instructions and pressing Publish.
"""

import logging
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

from app.core.config import settings
from app.services.skill_library import split_frontmatter

logger = logging.getLogger(__name__)

TEMPLATES_ROOT = Path(__file__).resolve().parent.parent / "core" / "catalog" / "agent_templates"
APP_ENVIRONMENT_GUIDANCE = (
    (TEMPLATES_ROOT / "general/platform-assistant/APPS.md").read_text().strip()
)

MANIFEST = "AGENT.md"
AVATAR = "avatar.png"

# The general-purpose agent a fresh organization starts with, beside the
# Architect - and what it is, instructions and settings, is what a new agent
# starts with, so "what a good agent has" is written once (#2301).
STARTER_TEMPLATE = "general/agenticos"
AGENTICOS_ONLY = frozenset({"computer_use", "browser_use", "coding_agent"})


@dataclass(frozen=True, slots=True)
class AgentTemplate:
    """One folder under an industry - an agent somebody can start from."""

    key: str
    """`<industry>/<folder>`, how an install request names it."""

    name: str
    description: str
    instructions: str

    capabilities: tuple[dict[str, Any], ...]
    """Capability bindings, as the spec takes them. Ids only - code registered them."""

    skills: tuple[str, ...] = ()
    """Gallery keys this agent expects. Installed with it, if missing."""

    mcp: tuple[str, ...] = ()
    """Catalog keys worth connecting. Suggestions - a connection needs somebody to authorise it."""

    mcp_servers: tuple[dict[str, Any], ...] = ()
    """MCP bindings the agent is created with, as the spec takes them - for a
    server that needs nobody to authorise it, such as this platform's own."""

    attach: tuple[str, ...] = ()
    """What a person still has to provide: `collection`, `context`, `sandbox`."""

    budget_usd: float | None = None

    unattended_approval: Literal["wait", "continue"] = "continue"
    """What a gated call does when nobody follows the run. New agents carry on (#3959)."""

    starters: tuple[str, ...] = ()
    """First messages the chat offers, as the spec takes them."""

    avatar: Path | None = None
    """`avatar.png` beside the manifest, worn by every agent installed from it."""


@dataclass(frozen=True, slots=True)
class TemplateIndustry:
    """One directory under the templates root, and the templates in it."""

    id: str
    templates: tuple[AgentTemplate, ...] = field(default_factory=tuple)


@cache
def catalog() -> tuple[TemplateIndustry, ...]:
    """Every shipped template, grouped by the industry directory holding it.

    Cached for the process, like the skill library: the directory ships with the
    image and changes on redeploy rather than between requests. A folder that
    cannot be read is logged and skipped - one malformed manifest must not cost
    the industry it sits in.
    """
    if not TEMPLATES_ROOT.is_dir():
        logger.warning("Agent template directory is missing: %s", TEMPLATES_ROOT)
        return ()

    industries: list[TemplateIndustry] = []
    for folder in sorted(TEMPLATES_ROOT.iterdir()):
        if not folder.is_dir() or folder.name.startswith((".", "_")):
            continue
        templates: list[AgentTemplate] = []
        for entry in sorted(folder.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue
            try:
                templates.append(_read(entry, industry=folder.name))
            except Exception:
                logger.exception("Could not read the agent template in %s", entry)
        if templates:
            industries.append(TemplateIndustry(id=folder.name, templates=tuple(templates)))
    return tuple(industries)


ARCHITECT_KEY = "general/platform-assistant"
"""The template the organization's AI Architect is installed from."""


def get(key: str) -> AgentTemplate | None:
    """One template by its `<industry>/<folder>` key."""
    return next(
        (t for industry in catalog() for t in industry.templates if t.key == key),
        None,
    )


def starter_capabilities(*, container_workspace: bool | None = None) -> dict[str, dict[str, Any]]:
    """The common capability bindings inherited from the starter template, keyed by ID.

    New console agents can opt into conversation search.
    Empty where the template is missing from this image, which recommends
    nothing rather than failing the catalog that asks. `container_workspace` is
    whether the organization asking can run one; omitted, use the deployment
    default - see `for_this_deployment`.
    """
    starter = get(STARTER_TEMPLATE)
    if starter is None:
        return {}
    bindings = {
        binding["id"]: binding
        for binding in for_this_deployment(
            starter.capabilities, container_workspace=container_workspace
        )
        if binding["id"] not in AGENTICOS_ONLY and binding["id"] != "conversation_search"
    }
    # Ordinary new agents do not inherit Computer use, so keep their lighter
    # default workspace instead of provisioning a desktop they cannot drive.
    sandbox = bindings.get("sandbox")
    if sandbox is not None and sandbox.get("config", {}).get("runtime") == "desktop":
        sandbox["config"] = {
            key: value for key, value in sandbox["config"].items() if key != "runtime"
        }
    return bindings


BROWSER = "browser_use"
SANDBOX = "sandbox"


def for_this_deployment(
    bindings: tuple[dict[str, Any], ...], *, container_workspace: bool | None = None
) -> list[dict[str, Any]]:
    """A template's bindings as this deployment and organization can publish them.

    A container workspace needs a sandbox connection - the organization's default,
    or the one the first publish sets up on the service this deployment runs
    (`SandboxConnectionService.can_provide` says which). Without one,
    `container_workspace` is false and the binding falls back to the files-only
    workspace rather than refusing every new agent at publish; anything that
    delegates the workspace keeps it, since it is still bound.

    The web browser is the one a template cannot finish: its `cdp_url` names the
    browser service this deployment runs, which a folder in the image cannot know
    at runtime. The deployment's own browser - the one people
    sign in to sites with, `BROWSER_SIGN_IN_CDP_URL` - fills a binding that names
    none. Without that endpoint the capability stays available; its tools report
    the missing browser instead of preventing the agent from running.
    """
    if container_workspace is None:
        container_workspace = bool(settings.SANDBOXD_TOKEN)
    resolved = []
    for original in bindings:
        binding = dict(original)
        if (
            binding["id"] == "coding_agent"
            and (binding.get("config") or {}).get("runs_on") == "personal_sandbox"
            and not container_workspace
        ):
            # Keep the chosen execution policy visible without offering an unusable
            # cloud task or falling back to somebody else's credential.
            binding["enabled"] = False
        if (
            binding["id"] == "computer_use"
            and (binding.get("config") or {}).get("desktop") == "sandbox"
            and not container_workspace
        ):
            binding["enabled"] = False
        if binding["id"] == SANDBOX and not container_workspace:
            config = {**(binding.get("config") or {}), "backend": "state"}
            config.pop("include_execute", None)
            config.pop("runtime", None)
            binding = {**binding, "config": config}
        if (
            binding["id"] == BROWSER
            and (binding.get("config") or {}).get("connection") != "local"
            and not (binding.get("config") or {}).get("cdp_url")
            and not (
                settings.BROWSER_SANDBOX_ENABLED
                and (binding.get("config") or {}).get("connection", "built_in") == "built_in"
            )
        ):
            binding = {
                **binding,
                "config": {
                    **(binding.get("config") or {}),
                    "cdp_url": settings.BROWSER_SIGN_IN_CDP_URL,
                },
            }
        resolved.append(binding)
    return resolved


def _read(folder: Path, *, industry: str) -> AgentTemplate:
    manifest = folder / MANIFEST
    metadata, body = split_frontmatter(manifest.read_text(encoding="utf-8"))

    instructions = body.strip()
    if not instructions:
        raise ValueError(f"{manifest} has no instructions, which is the whole of the agent")
    description = str(metadata.get("description") or "").strip()
    if not description:
        raise ValueError(f"{manifest} has no description, which is what the picker shows")

    capabilities = metadata.get("capabilities") or []
    if not isinstance(capabilities, list):
        raise TypeError(f"{manifest} has a `capabilities` that is not a list")

    budget = metadata.get("budget_usd")
    match metadata.get("unattended_approval", "continue"):
        case "wait":
            unattended: Literal["wait", "continue"] = "wait"
        case "continue":
            unattended = "continue"
        case other:
            raise ValueError(f"{manifest} has an `unattended_approval` of {other!r}")
    return AgentTemplate(
        key=f"{industry}/{folder.name}",
        name=str(metadata.get("name") or folder.name),
        description=description,
        instructions=instructions,
        capabilities=tuple(_binding(item) for item in capabilities),
        skills=_strings(metadata.get("skills")),
        mcp=_strings(metadata.get("mcp")),
        mcp_servers=_bindings(metadata.get("mcp_servers")),
        attach=_strings(metadata.get("attach")),
        budget_usd=float(budget) if isinstance(budget, int | float) else None,
        unattended_approval=unattended,
        starters=_strings(metadata.get("starters")),
        avatar=avatar if (avatar := folder / AVATAR).is_file() else None,
    )


def _strings(value: Any) -> tuple[str, ...]:
    """A YAML list of names, or nothing. Anything else is a manifest to fix."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise TypeError(f"Expected a list of names, got {value!r}")
    return tuple(str(item) for item in value)


def _bindings(value: Any) -> tuple[dict[str, Any], ...]:
    """MCP bindings as the manifest wrote them; the spec validates each at install."""
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise TypeError(f"`mcp_servers` must be a list of bindings, got {value!r}")
    return tuple(dict(item) for item in value)


def _binding(item: Any) -> dict[str, Any]:
    """One capability binding, however the manifest wrote it.

    A bare string is the common case and the readable one, so `- clock` and
    `- {id: clock}` both mean the same thing. Validation of the id itself belongs
    to the spec, which refuses one the registry does not know at publish.
    """
    if isinstance(item, str):
        return {"id": item}
    if isinstance(item, dict) and "id" in item:
        return dict(item)
    raise TypeError(f"A capability binding must be an id or carry one: {item!r}")
