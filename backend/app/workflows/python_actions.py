"""Versioned workflow actions callable by name from a Python actions step."""

import builtins
import keyword
import re
from collections import Counter
from copy import copy
from functools import cache
from hashlib import sha256
from typing import TYPE_CHECKING, Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationInfo,
    field_validator,
)
from pydantic.fields import FieldInfo
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import Perm
from app.services.authz import Principal
from app.workflows import _registry
from app.workflows.contracts.definition import TRIGGER_CATEGORY, NodeDefinition
from app.workflows.contracts.payload import PayloadTooLarge, json_byte_size
from app.workflows.contracts.script import MAX_ACTION_CALLS
from app.workflows.graph.errors import GraphValidationError
from app.workflows.nodes.code_python_simple._handler import PythonSimpleConfig

if TYPE_CHECKING:
    from app.workflows.graph.model import WorkflowGraph

PYTHON_ACTIONS = "code.python.actions"


def python_callable(definition: NodeDefinition) -> bool:
    """Expose work and decisions with their own result, not entry, graph wiring or response."""
    return (
        (definition.kind == "action" or definition.exclusive_branches)
        and definition.handler is not None
        and definition.category not in {TRIGGER_CATEGORY, "logic"}
        and not definition.loop_body_only
        and definition.id
        not in {
            PYTHON_ACTIONS,
            "core.output",
            "webhook.respond",
            "error.handle",  # Reads an arriving graph error rather than its own input.
        }
    )


_ALIAS_PATTERN = r"^[A-Za-z][A-Za-z0-9_]*$"
_RESERVED_NAMES = frozenset(
    [*keyword.kwlist, "args", *(n for n in dir(builtins) if not n.startswith("_"))]
)


def _alias(name: str) -> str:
    if not re.fullmatch(_ALIAS_PATTERN, name) or name in _RESERVED_NAMES:
        raise ValueError("Choose a Python function name that is not reserved or a builtin")
    return name


ActionAlias = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(_alias)]


def action_definition(action_type: str, version: int) -> NodeDefinition:
    """Resolve a registered action version that can be called outside graph wiring."""
    try:
        definition = _registry.get(action_type, version)
    except BadRequestError as exc:
        raise ValueError(exc.message) from exc
    if not python_callable(definition):
        raise ValueError(f"'{action_type}' is not callable from a Python step")
    return definition


def _bindable(field: FieldInfo | None) -> bool:
    metadata = field.json_schema_extra if field is not None else None
    return (
        isinstance(metadata, dict)
        and metadata.get("x-bindable") is True
        and "x-resource" not in metadata
    )


@cache
def _binding_schema(
    schema: type[BaseModel], input_schema: type[BaseModel] | None
) -> type[BaseModel]:
    """Validate every fixed setting without requiring data supplied by the script.

    The subclass retains the node's field and model validators, and its type for
    the node's resource checker. Only omission gets a default: an explicit bad
    value (including null) is checked just as in the native schema. This model
    is never handed to the handler; resolve_call validates the original schema.
    """
    overrides: dict[str, FieldInfo] = {}
    for name, field in schema.model_fields.items():
        if (
            field.is_required()
            and _bindable(field)
            and not (input_schema and name in input_schema.model_fields)
        ):
            optional = copy(field)
            optional.default = None
            optional.validate_default = False
            overrides[name] = optional
    if not overrides:
        return schema
    namespace = {
        "__annotations__": {name: field.annotation for name, field in overrides.items()},
        "__module__": schema.__module__,
        **overrides,
    }
    return type(f"{schema.__name__}Binding", (schema,), namespace)


def _typed_config(
    definition: NodeDefinition, values: dict[str, JsonValue], *, for_binding: bool = False
) -> BaseModel | None:
    schema = definition.config_schema
    if schema is None:
        if values:
            raise ValueError(f"'{definition.id}' declares no configuration")
        return None
    if for_binding:
        schema = _binding_schema(schema, definition.input_schema)
    return schema.model_validate(values)


class ActionBinding(BaseModel):
    """A pinned action, with fixed settings or configuration supplied by the script."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: str = Field(min_length=1)
    version: int = Field(default=1, ge=1, strict=True)
    direct: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    publisher_key_scopes: frozenset[Perm] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    config: dict[str, JsonValue] = Field(default_factory=dict, validate_default=True)

    @field_validator("config")
    @classmethod
    def _check_config(
        cls, values: dict[str, JsonValue], info: ValidationInfo
    ) -> dict[str, JsonValue]:
        # Invalid type or version has its own field error. Put action-specific
        # errors under config, so the editor highlights the bound action's field.
        if "type" in info.data and "version" in info.data:
            definition = action_definition(info.data["type"], info.data["version"])
            if info.data.get("direct"):
                if values:
                    raise ValueError("A direct action receives its configuration in each call")
            else:
                _typed_config(definition, values, for_binding=True)
        return values

    def definition(self) -> NodeDefinition:
        return action_definition(self.type, self.version)

    def binding_config(self) -> BaseModel | None:
        return (
            None if self.direct else _typed_config(self.definition(), self.config, for_binding=True)
        )

    def resolve_call(
        self, arguments: dict[str, JsonValue]
    ) -> tuple[BaseModel | None, BaseModel | None]:
        """Split and validate keywords against the action's input and configuration schemas."""
        definition = self.definition()
        input_schema, config_schema = definition.input_schema, definition.config_schema
        values: dict[str, JsonValue] = {}
        config = self.config.copy()
        for name, value in arguments.items():
            if input_schema is not None and name in input_schema.model_fields:
                values[name] = value
                continue
            field = config_schema.model_fields.get(name) if config_schema is not None else None
            if not (_public_config(field) if self.direct else _bindable(field)):
                raise ValueError(f"'{self.type}' has no callable data field '{name}'")
            config[name] = value
        if self.direct and definition.id == "mcp.call" and config.get("approval") == "none":
            raise ValueError("Direct MCP calls require approval for writes")
        inputs = None
        if input_schema is not None and (values or input_schema is not config_schema):
            # debug.echo uses the same defaultable schema for config and input.
            # With no explicit input its handler reads the configured default.
            inputs = input_schema.model_validate(values)
        return _typed_config(definition, config), inputs


def _public_config(field: FieldInfo | None) -> bool:
    return field is not None and not (
        isinstance(field.json_schema_extra, dict) and field.json_schema_extra.get("x-internal")
    )


class PythonActionsConfig(PythonSimpleConfig):
    use_workflow_tools: bool = Field(
        default=False,
        strict=True,
        description="Accepted for older workflows. Draft tests and publishing always include tools.",
        json_schema_extra={"x-internal": True, "deprecated": True},
    )
    actions: dict[ActionAlias, ActionBinding] = Field(
        default_factory=dict,
        max_length=MAX_ACTION_CALLS,
        description="Python function names and the versioned workflow actions they call.",
        json_schema_extra={
            "x-python-actions": True,
            "propertyNames": {
                "pattern": _ALIAS_PATTERN,
                "maxLength": 64,
                "not": {"enum": [*sorted(_RESERVED_NAMES)]},
            },
        },
    )
    resolved_tools: dict[str, ActionBinding] = Field(
        default_factory=dict,
        json_schema_extra={"x-internal": True, "x-server-derived": True},
    )

    @field_validator("actions")
    @classmethod
    def _fixed_bindings(cls, actions: dict[str, ActionBinding]) -> dict[str, ActionBinding]:
        if any(
            binding.direct or binding.publisher_key_scopes is not None
            for binding in actions.values()
        ):
            raise ValueError("Direct workflow actions are generated by the server")
        return actions

    def action(self, alias: str) -> ActionBinding | None:
        return self.actions.get(alias) or self.resolved_tools.get(alias)


def without_resolved_tools(graph: WorkflowGraph) -> WorkflowGraph:
    """Discard generated names before accepting or validating a draft."""
    nodes = tuple(
        node.model_copy(
            update={"config": {k: v for k, v in node.config.items() if k != "resolved_tools"}}
        )
        if node.definition_id == PYTHON_ACTIONS and "resolved_tools" in node.config
        else node
        for node in graph.nodes
    )
    return graph.model_copy(update={"nodes": nodes})


def _namespace_part(name: str) -> str:
    # Double underscores delimit namespace segments, including collision suffixes.
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "tool"


def catalog_call_names(
    definitions: list[NodeDefinition], scopes: frozenset[str]
) -> dict[tuple[str, int], str]:
    """Name the latest callable version directly and give older versions explicit names."""
    eligible = [item for item in definitions if python_callable(item) and item.scopes <= scopes]
    latest: dict[str, int] = {}
    for item in eligible:
        latest[item.id] = max(latest.get(item.id, 0), item.version)
    names = {}
    for item in eligible:
        name = f"workflow__{_namespace_part(item.id)}"
        if item.version != latest[item.id]:
            name = f"{name}__v{item.version}"
        names[item.id, item.version] = name
    return names


def _unique_names(
    candidates: list[tuple[str, str, ActionBinding]], reserved: set[str]
) -> dict[str, ActionBinding]:
    counts = Counter(name for name, _, _ in candidates)
    tools: dict[str, ActionBinding] = {}
    for name, identity, binding in sorted(candidates, key=lambda item: (item[0], item[1])):
        alias = name
        if counts[name] > 1 or alias in reserved:
            alias = f"{name}__{sha256(identity.encode()).hexdigest()[:12]}"
        while alias in reserved or alias in tools:
            alias += "_"
        tools[alias] = binding
    return tools


async def resolve_workflow_tools(
    db: AsyncSession, ctx: Principal, graph: WorkflowGraph
) -> WorkflowGraph:
    """Freeze the author's available toolset for a published version or draft test."""
    scripts = {
        node.id: PythonActionsConfig.model_validate(node.config)
        for node in graph.nodes
        if node.definition_id == PYTHON_ACTIONS and not node.disabled
    }
    if not scripts:
        return graph

    from app.services.agent_registry import DEFAULT_GRANTED_SCOPES
    from app.services.mcp_connection import McpConnectionService

    catalog = catalog_call_names(_registry.all_node_definitions(), DEFAULT_GRANTED_SCOPES)
    candidates = [
        (
            alias,
            kind,
            ActionBinding(
                type=kind, version=version, direct=True, publisher_key_scopes=ctx.key_scopes
            ),
        )
        for (kind, version), alias in catalog.items()
    ]
    for node in graph.nodes:
        if node.disabled or node.definition_id == PYTHON_ACTIONS:
            continue
        definition = _registry.get(node.definition_id, node.definition_version)
        if not python_callable(definition) or not definition.scopes <= DEFAULT_GRANTED_SCOPES:
            continue
        try:
            binding = ActionBinding(
                type=definition.id, version=definition.version, config=node.config
            )
        except ValueError:
            # A canvas expression can supply a fixed setting that a script cannot override.
            continue
        if not binding.config and node.label is None:
            continue
        candidates.append(
            (f"step__{_namespace_part(node.label or definition.id)}", str(node.id), binding)
        )

    connections = [
        row
        for row in await McpConnectionService(db).list_usable(ctx)
        if row.is_enabled and row.last_tools
    ]
    prefixes = Counter(_namespace_part(row.name) for row in connections)
    for row in connections:
        prefix = _namespace_part(row.name)
        if prefixes[prefix] > 1:
            prefix = f"{prefix}__{row.id.hex[:12]}"
        names = {name for tool in row.last_tools or [] if isinstance(name := tool.get("name"), str)}
        for name in names:
            if not 1 <= len(name) <= 200:
                continue
            if row.allowed_tools is not None and name not in row.allowed_tools:
                continue
            candidates.append(
                (
                    f"mcp__{prefix}__{_namespace_part(name)}",
                    f"{row.id}:{name}",
                    ActionBinding(
                        type="mcp.call", config={"connection_id": str(row.id), "tool": name}
                    ),
                )
            )

    resolved_tools = {
        node_id: {
            alias: binding.model_dump(mode="json")
            for alias, binding in _unique_names(candidates, set(script.actions)).items()
        }
        for node_id, script in scripts.items()
    }
    try:
        json_byte_size(
            list(resolved_tools.values()), limit=settings.WORKFLOW_RUN_MAX_INLINE_RESULT_BYTES
        )
    except PayloadTooLarge:
        raise GraphValidationError(
            [("nodes", "The available Python toolsets exceed the workflow run storage limit")]
        ) from None

    nodes = tuple(
        node.model_copy(
            update={"config": {**node.config, "resolved_tools": resolved_tools[node.id]}}
        )
        if node.id in scripts
        else node
        for node in graph.nodes
    )
    return graph.model_copy(update={"nodes": nodes})


async def action_resource_problems(
    db: AsyncSession, ctx: Principal, config: BaseModel
) -> list[tuple[str, str]]:
    """Apply the same deployment scopes and publisher access checks as a direct step."""
    # Lazy as in graph.validate: the agent registry indirectly imports workflow validation.
    from app.services.agent_registry import DEFAULT_GRANTED_SCOPES

    assert isinstance(config, PythonActionsConfig)
    problems: list[tuple[str, str]] = []
    for alias, action in config.actions.items():
        definition = action.definition()
        path = f"actions.{alias}"
        missing = definition.scopes - DEFAULT_GRANTED_SCOPES
        if missing:
            problems.append(
                (path, f"This deployment has not granted: {', '.join(sorted(missing))}")
            )
        validated = action.binding_config()
        if validated is None:
            continue
        found = definition.config_check(validated) if definition.config_check is not None else []
        if definition.resource_check is not None:
            found += await definition.resource_check(db, ctx, validated)
        problems.extend((f"{path}.config.{field}", message) for field, message in found)
    return problems
