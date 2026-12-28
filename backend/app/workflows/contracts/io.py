"""What a node's input may be bound to: a literal, another node's output, a
template of text and outputs, a file or a table.

Five `kind`-discriminated variants make up `BindingSource`. `FileRef` and
`TableIORef` are resolved against real resources - the storage backing behind a
`FileRef` is #1791's; the table it names is `app.db.models.virtual_table`'s -
while `NodeOutputRef` and `LiteralValue` resolve entirely within the graph
itself. `Binding` is what a `NodeInstance.config` field actually points at; see
`app.workflows.graph.model` for how it is validated against the graph's shape.
"""

import re
from collections.abc import Iterator
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class FileRef(BaseModel):
    """A reference to an uploaded file: an opaque id, a declared type and size.

    Thin and unopinionated by design (56-shared-contracts.md, decision 1): no
    storage backing lives here. `#1791` adds real validation against
    authorized storage without changing this shape, only what enforces it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["file"] = "file"
    file_id: UUID
    content_type: str = Field(max_length=255)
    byte_size: int = Field(ge=0)


def file_refs(value: object) -> Iterator[FileRef]:
    """Find valid nested file references without interpreting other structured data."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if item.get("kind") == "file":
                try:
                    ref = FileRef.model_validate(item)
                except ValidationError:
                    pass
                else:
                    yield ref
                    continue
            pending.extend(reversed(item.values()))
        elif isinstance(item, list):
            pending.extend(reversed(item))


class TableIORef(BaseModel):
    """A reference into one virtual table, optionally narrowed to some columns.

    `column_ids=None` means "all live columns". `schema_version` is the
    version this binding was checked against at bind time - not necessarily
    the table's current one, which is what lets `validate_graph`'s resource
    pass detect a table whose schema moved since the binding was made.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["table"] = "table"
    table_id: UUID = Field(json_schema_extra={"x-resource": "table"})
    column_ids: tuple[UUID, ...] | None = Field(
        default=None, json_schema_extra={"x-resource-unsupported": "table_columns"}
    )
    schema_version: int = Field(
        ge=1, json_schema_extra={"x-resource": "table_version", "x-resource-parent": "table_id"}
    )


class NodeOutputRef(BaseModel):
    """A reference to another node's output port, or a field within it.

    `field_path=()` means "the whole port value". A non-empty path walks the
    source port's `output_schema.model_fields` - `("text",)` off an
    `AgentRunOutput` for its `text: str` field - so a node whose output is a
    structured model can still feed a single scalar field to a target that
    only accepts one. A decimal segment such as "0" selects a zero-based
    item in a list and remains an ordinary key in an object.
    `app.workflows.graph.validate` resolves the *path's*
    terminal type for rule 3 (type compatibility), not the port's.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["node_output"] = "node_output"
    node_id: UUID
    port: str
    field_path: tuple[str, ...] = ()
    # Drafts may hold incomplete expressions. Publish checks syntax and the allowed functions.
    expression: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """Optional expression whose root is the selected value, including the whole port."""


class LiteralValue(BaseModel):
    """A constant value, typed by whatever field it is bound to."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["literal"] = "literal"
    value: Any


MAX_TEMPLATE_PARTS = 100


class TemplateValue(BaseModel):
    """Text with values from earlier steps in it: "New lead: {name} from {company}".

    `parts` alternate between text and `NodeOutputRef`s, rendered into one string
    when the step runs - each reference as its value's text, JSON for a list or an
    object. Placeholders only: nothing in a template is evaluated. A reference that
    resolves to nothing fails the step with `INVALID_BINDING` naming it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["template"] = "template"
    parts: tuple[Annotated[str, Field(max_length=4000)] | NodeOutputRef, ...] = Field(
        min_length=1, max_length=MAX_TEMPLATE_PARTS
    )

    @property
    def refs(self) -> tuple[NodeOutputRef, ...]:
        return tuple(part for part in self.parts if isinstance(part, NodeOutputRef))


BindingSource = Annotated[
    FileRef | TableIORef | NodeOutputRef | TemplateValue | LiteralValue,
    Field(discriminator="kind"),
]
"""What a target field's binding resolves to."""


def output_refs(source: BindingSource) -> tuple[NodeOutputRef, ...]:
    """Every other node's output `source` reads: itself, a template's placeholders, or none."""
    if isinstance(source, NodeOutputRef):
        return (source,)
    if isinstance(source, TemplateValue):
        return source.refs
    return ()


class Binding(BaseModel):
    """One field of one node instance, bound to a source.

    `target_field` names a field of the target node's `input_schema` (or
    `config_schema`, for a value that is configuration rather than runtime
    input) - `app.workflows.graph.validate` is what confirms the field, the
    node and the source all actually agree. A field that takes an open object
    (`dict[str, Any]`, an MCP tool's `arguments`) can also be bound one key at a
    time, as `field/key` - the JSON Pointer the editor writes, `~1` for a `/` in
    the key and `~0` for a `~`. The two record filter steps also accept
    `filters/0/value` for the first configured row and so on. See `target_path`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    target_node_id: UUID
    target_field: str
    source: BindingSource


def output_index(part: str) -> int | None:
    """A canonical zero-based index bounded beyond any workflow payload."""
    return int(part) if re.fullmatch(r"0|[1-9][0-9]{0,8}", part) else None


def filter_value_index(definition_id: str, target_field: str) -> int | None:
    """Only existing filter operands on record reads support indexed bindings."""
    if definition_id not in {"table.record.query", "table.record.exists"}:
        return None
    match = re.fullmatch(r"filters/([1-9]?[0-9])/value", target_field)
    return int(match[1]) if match else None


def target_path(target_field: str) -> tuple[str, str | None]:
    """A binding's `target_field` as `(field, key)`: `("arguments", "email")` for
    `arguments/email`, and `(field, None)` for a field bound whole.

    Split only once so whole-field conflict checks also cover filter operands.
    Only `filter_value_index` may interpret the rest as an indexed path.
    """
    field, slash, key = target_field.partition("/")
    if not slash:
        return field, None
    return field, key.replace("~1", "/").replace("~0", "~")


class SourceRef(BaseModel):
    """One retrieved passage, as a node hands it on rather than as a model reads it.

    What `knowledge.search` produces and `agent.run`/`core.output` carry:
    typed fields a later node can bind to, not a formatted citation string.
    `content` is the matched chunk; the page and chunk locate it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str | None = None
    filename: str
    collection: str
    page: int | None = None
    """The page or slide the passage is on, or `None` for a format without pages
    (Markdown, plain text, HTML, `.docx`, spreadsheets, images)."""
    chunk: int | None = None
    score: float
    content: str


class RunSource(BaseModel):
    """The published page a run was started from, as the server recorded it.

    Written from the run's own columns (`source_artifact_id`,
    `source_version_number`), which only the server sets - a page's action, or a
    public page submitting to its form - and never from the run's input, so a page
    cannot claim to be another one.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["page"] = "page"
    page_id: UUID = Field(description="The page's id, as its console address names it")
    version: int = Field(description="The version of the page the run was started from")


class WorkflowInputPayload(BaseModel):
    """What a run was started with, as `core.input` hands it to the graph.

    `payload` is whatever the invoking surface supplied - an API body, a chat
    message, a webhook's JSON, a table record's snapshot - untyped here because
    the graph, not the node, decides its shape: a binding reads a field out of
    it by path and is checked against the target when the run dispatches.
    `source` is the page that started the run, when a page did; `None` otherwise.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    payload: dict[str, Any] = Field(default_factory=dict)
    triggered_by: str
    source: RunSource | None = Field(
        default=None, description="The page the run was started from, when a page started it"
    )


class WorkflowOutputPayload(BaseModel):
    """What a run answers with, as `core.output` records it.

    The same fields `agent.run` produces, so the common case - an agent feeding
    the workflow's answer - type-checks with nothing in between. Every field is
    optional: a workflow that only writes to a table still ends, with nothing
    to say.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str | None = None
    sources: tuple[SourceRef, ...] = ()
    artifacts: tuple[FileRef, ...] = ()
    structured: dict[str, Any] | None = None
