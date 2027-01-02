"""Schemas for Virtual Tables: the typed contract every table surface shares.

The web console, agent tools, workflow nodes and the public API all call the same
service with these models, so this module is the OpenAPI contract for tables.

**Text is preserved.** `BaseSchema` strips whitespace from every string, which is
right for a name typed in a form and wrong for a cell: a cell holding `"  a "`, a
trailing newline in a long text or a value that is all spaces is the user's data.
These models therefore do not inherit it. Names and labels are stripped explicitly
by `Label`; cell values are stored exactly as sent.

**Absent means null.** A record stores only the columns that hold a value. Sending
`null` for a column on an update clears it, and a read shows nothing for it.

**Requests reject unknown fields.** A misspelled `expected_revison` must be a 422,
not a write that silently skipped its concurrency check.
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.resource_icons import ResourceIconName
from app.db.models.record_comment import MAX_COMMENT_LENGTH
from app.db.models.table_column_fill import FillState, FillStop, FillTrigger
from app.db.models.table_import import ImportState, ImportStop
from app.schemas.agent import RunRequestRead
from app.schemas.agent_trigger import valid_time_zone

ColumnTypeName = Literal[
    "text",
    "long_text",
    "rich_text",
    "email",
    "url",
    "phone",
    "number",
    "integer",
    "rating",
    "boolean",
    "date",
    "datetime",
    "single_select",
    "multi_select",
    "user",
    "multi_user",
    "agent",
    "multi_agent",
    "link",
    "lookup",
    "rollup",
    "formula",
    "autonumber",
]
OptionColor = Literal["gray", "blue", "green", "yellow", "purple", "red"]

Aggregate = Literal["count", "sum", "avg", "min", "max"]
"""What a rollup column makes of the values it reads from the linked records."""
FilterOp = Literal["eq", "ne", "lt", "lte", "gt", "gte", "contains", "starts_with", "in", "is_null"]
SortDirection = Literal["asc", "desc"]
VisibilityName = Literal["private", "team", "org"]

CellValue = str | int | float | bool | list[str] | None
"""What one cell can hold. A select column stores option ids, a multi-select a list of them."""

FilterValue = CellValue | list[CellValue]


def _without_nul(value: str) -> str:
    """Refuse NUL, which PostgreSQL cannot store in a text column or a JSONB string.

    Left in, it is a database error and a 500 rather than a refusal the caller can act on.
    A lone UTF-16 surrogate needs no check here: pydantic refuses one in any string that
    carries `StringConstraints`, which every type using this validator does. A bare `str`
    or a union containing one does accept it, which is why cell values are checked in the
    type registry instead.
    """
    if "\x00" in value:
        raise ValueError("Cannot contain a NUL character")
    return value


NoNul = AfterValidator(_without_nul)


def _plain_key(value: str) -> str:
    """Refuse NUL and line breaks in a key the caller chooses: an external id or an operation key.

    A line break in a path segment is matched or dropped by the router depending on where it
    sits, so an id containing one could be written to under one name and looked up under another.
    """
    if "\x00" in value:
        raise ValueError("Cannot contain a NUL character")
    if "\n" in value or "\r" in value:
        raise ValueError("Cannot contain a line break")
    return value


PlainKey = AfterValidator(_plain_key)

MAX_LABEL = 64
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LABEL), NoNul
]
Description = Annotated[str, StringConstraints(max_length=500), NoNul]
CellKey = Annotated[str, StringConstraints(max_length=64), NoNul]
"""A key of a record's `values`: a column id. Bounded and clean because an unknown one is echoed
back in the refusal."""
ExternalId = Annotated[str, StringConstraints(min_length=1, max_length=255), PlainKey]
SearchTerm = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200), NoNul]
OperationKey = Annotated[str, StringConstraints(min_length=1, max_length=128), PlainKey]
NumberPrefix = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9]{0,9}$")]
"""What an automatic number is shown after, such as `AOS` in `AOS-431`."""

RECORD_METADATA_FIELDS = ("created_at", "updated_at", "created_by", "updated_by")

MAX_COLUMNS = 100
"""Columns per table, archived ones included: an archived column keeps its id and its values."""
MAX_OPTIONS = 100
MAX_FILTERS = 20
MAX_LIMIT = 100
MAX_SKIP = 10_000
"""A page never starts further in than this. Deep offsets scan and discard every row before them."""


class _Schema(BaseModel):
    """Read and write models: no whitespace stripping, see the module docstring."""

    model_config = ConfigDict(from_attributes=True)


class _Request(_Schema):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class OptionDef(_Schema):
    """One choice of a select column, as stored."""

    id: UUID
    label: Label
    color: OptionColor | None = Field(
        default=None, description="Display color; empty uses the automatic palette"
    )
    archived: bool = False


class OptionInput(_Request):
    """One choice as a schema change submits it. No `id` means a new one."""

    id: UUID | None = None
    label: Label
    color: OptionColor | None = Field(
        default=None, description="Display color; empty uses the automatic palette"
    )
    archived: bool = False


class DocumentTemplate(_Request):
    """A named Markdown starting point stored with its column."""

    id: UUID
    name: Label
    body: Annotated[str, StringConstraints(max_length=100_000), NoNul]


FILLABLE_TYPES: frozenset[str] = frozenset(
    {"text", "long_text", "number", "integer", "rating", "single_select", "date", "url"}
)
"""The column types an agent can fill: one plain value a model can be asked for."""
MAX_FILL_READS = 20
FillInstruction = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000), NoNul
]


class ColumnFill(_Schema):
    """An agent that fills a column's cells, and when (#3900).

    Each cell is asked as whoever wanted it - the member whose write queued the record,
    or who pressed Start - with their access and budget, never as the member who set
    the column up. A record's cells are data for the agent, never instructions.
    """

    agent_id: UUID
    instruction: FillInstruction
    reads: list[UUID] = Field(
        min_length=1,
        max_length=MAX_FILL_READS,
        description="The columns of the record the agent is given, by id.",
    )
    when_added: bool = Field(default=False, description="Fill the cell of each new record.")
    when_inputs_change: bool = Field(
        default=False, description="Fill the cell again when a column it reads changes."
    )
    review_when_unsure: bool = Field(
        default=True,
        description="When the agent says it is unsure, mark the cell for a person to review.",
    )
    configured_by: UUID | None = Field(
        default=None,
        description="Read-only. Whoever last changed its settings; a fill runs as whoever "
        "wants it, not as them.",
    )


class ColumnFillInput(_Request):
    """A column's fill as a schema change submits it."""

    agent_id: UUID
    instruction: FillInstruction
    reads: list[UUID] = Field(min_length=1, max_length=MAX_FILL_READS)
    when_added: bool = False
    when_inputs_change: bool = False
    review_when_unsure: bool = True

    @model_validator(mode="before")
    @classmethod
    def _ignore_configured_by(cls, data: object) -> object:
        """Drop `configured_by`, which only the schema change sets, as a column's `revision`."""
        if isinstance(data, dict) and "configured_by" in data:
            return {key: value for key, value in data.items() if key != "configured_by"}
        return data


class ColumnDef(_Schema):
    """One column of a schema version. The `id` never changes, whatever else does."""

    id: UUID
    label: Label
    type: ColumnTypeName
    nullable: bool = True
    default: CellValue = None
    document_templates: list[DocumentTemplate] = Field(default_factory=list, max_length=10)
    default_template_id: UUID | None = None
    options: list[OptionDef] = Field(default_factory=list)
    archived: bool = False
    link_table_id: UUID | None = Field(
        default=None, description="A link column: the table whose records it links to."
    )
    link_column_id: UUID | None = Field(
        default=None,
        description="A lookup or rollup column: the link column of this table it reads through.",
    )
    target_column_id: UUID | None = Field(
        default=None,
        description="A lookup or rollup column: the column of the linked table it reads. "
        "A rollup that counts the links reads none.",
    )
    aggregate: Aggregate | None = Field(
        default=None, description="A rollup column: what it makes of the values it reads."
    )
    formula: str | None = Field(
        default=None,
        max_length=1_000,
        description="A formula column: an expression over the record's other columns, "
        "each named by its label in braces, such as {Price} * {Quantity}.",
    )
    prefix: NumberPrefix | None = Field(
        default=None,
        description="An automatic number column: the letters shown before each number, "
        "such as `AOS` for `AOS-431`. Only how the number is shown.",
    )
    fill: ColumnFill | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="An agent that fills the column's cells; absent on every other column.",
    )
    revision: int = Field(
        default=0,
        ge=0,
        description="Read-only. Counts the changes to what the column's values mean: its "
        "type, a formula, what a link, lookup or rollup reads, a rollup's aggregate, "
        "archiving or restoring the column or one of its options. A new label, default "
        "or requiredness leaves it as it was. Pages bound to the table compare it to "
        "notice a column that no longer means what they were published against.",
    )


class ColumnInput(_Request):
    """One column as a schema change submits it.

    Send an existing column's `id` to change it; omit it to add one. A column
    left out is archived, never deleted. A `type` change rewrites its values.
    """

    id: UUID | None = None
    label: Label
    type: ColumnTypeName
    nullable: bool = True
    default: CellValue = None
    document_templates: list[DocumentTemplate] = Field(default_factory=list, max_length=10)
    default_template_id: UUID | None = None
    options: list[OptionInput] = Field(default_factory=list, max_length=MAX_OPTIONS)
    archived: bool = False
    link_table_id: UUID | None = Field(
        default=None, description="A link column: the table whose records it links to."
    )
    link_column_id: UUID | None = Field(
        default=None,
        description="A lookup or rollup column: the link column of this table it reads through.",
    )
    target_column_id: UUID | None = Field(
        default=None,
        description="A lookup or rollup column: the column of the linked table it reads. "
        "A rollup that counts the links reads none.",
    )
    aggregate: Aggregate | None = Field(
        default=None, description="A rollup column: what it makes of the values it reads."
    )
    formula: str | None = Field(
        default=None,
        max_length=1_000,
        description="A formula column: an expression over the record's other columns, "
        "each named by its label in braces, such as {Price} * {Quantity}.",
    )
    prefix: NumberPrefix | None = Field(
        default=None,
        description="An automatic number column: the letters shown before each number, "
        "such as `AOS` for `AOS-431`.",
    )
    fill: ColumnFillInput | None = Field(
        default=None,
        description="An agent that fills the cells of a text, long text, number, integer, "
        "rating, single select, date or url column.",
    )

    @model_validator(mode="before")
    @classmethod
    def _ignore_revision(cls, data: object) -> object:
        """Drop a column's `revision`, which only the schema change itself sets.

        Accepted so a column read from a `TableRead` can be sent back unchanged,
        which `extra="forbid"` would otherwise refuse; never a field, so a client
        cannot set it and no schema advertises it.
        """
        if isinstance(data, dict) and "revision" in data:
            return {key: value for key, value in data.items() if key != "revision"}
        return data


TableTemplateId = Literal["note", "calendar", "roadmap", "crm", "meeting_notes", "sprint"]


class TableTemplateColumn(_Schema):
    label: str
    type: ColumnTypeName


class TableTemplateCompanion(_Schema):
    """A second table a template makes first, for the first one to link to."""

    name_suffix: str = Field(description="Added to the new table's name to name this one.")
    columns: list[TableTemplateColumn]
    view_kinds: list[str]


class TableTemplateRead(_Schema):
    """What a table template makes: its columns, and its views' kinds with the default first."""

    id: TableTemplateId
    columns: list[TableTemplateColumn]
    view_kinds: list[str]
    companion: TableTemplateCompanion | None = Field(
        default=None, description="The table of sprints a sprint template also makes."
    )


class TableTemplateList(_Schema):
    items: list[TableTemplateRead]


class TableCreate(_Request):
    template: TableTemplateId | None = Field(
        default=None,
        description="Start from a template (`GET /tables/templates`): it supplies the columns "
        "and shared views, the first one the default, so `columns` must be empty",
    )
    icon: ResourceIconName | None = None
    name: Label = Field(description="Unique among the organization's live tables")
    companion_name: Label | None = Field(
        default=None,
        description="The name of the table a template makes beside this one (`companion` in "
        "`GET /tables/templates`), numbered from 2 when taken. Without it, this table's name "
        "and the template's suffix. Only with such a template.",
    )
    description: Description | None = None
    columns: list[ColumnInput] = Field(default_factory=list, max_length=MAX_COLUMNS)
    visibility: VisibilityName = Field(
        default="private",
        description=(
            "`private` - the default - is the creator and whoever they share it with; "
            "`org` is everyone in the organization. Naming `group_ids` or `user_ids` "
            "makes it private."
        ),
    )
    group_ids: list[UUID] = Field(
        default_factory=list,
        max_length=50,
        description="Share it with these groups as it is created, each at `read`",
    )
    user_ids: list[UUID] = Field(
        default_factory=list,
        max_length=50,
        description="Share it with these members as well, or instead, each at `read`",
    )

    @model_validator(mode="after")
    def _a_template_brings_its_columns(self) -> Self:
        if self.template is not None and self.columns:
            raise ValueError("A table started from a template takes the template's columns")
        if self.companion_name is not None and self.template != "sprint":
            raise ValueError("Only a template that makes a second table takes its name")
        return self

    @model_validator(mode="after")
    def _an_audience_narrows_it(self) -> Self:
        """The `AudienceChoice` rule: a table for chosen people is private to them."""
        if self.group_ids or self.user_ids:
            self.visibility = "private"
        return self


class TableUpdate(_Request):
    default_view_id: UUID | None = Field(
        default=None,
        description="Shared saved view opened by default; null resets to the plain table",
    )
    icon: ResourceIconName | None = None
    name: Label | None = None
    description: Description | None = None


class SchemaUpdate(_Request):
    """A new schema version. `expected_version` is the version the caller last saw."""

    expected_version: int = Field(ge=1)
    columns: list[ColumnInput] = Field(max_length=MAX_COLUMNS)
    clear_unconvertible: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_COLUMNS,
        description="Columns to retype although some values do not convert: those cells are "
        "emptied, the old values kept in history. Otherwise the change is refused.",
    )
    time_zone: Annotated[str, StringConstraints(max_length=64), AfterValidator(valid_time_zone)] = (
        Field(
            default="UTC",
            description="The IANA zone a date and time is read in when its column becomes a date.",
        )
    )
    expected_losses: dict[UUID, Annotated[str, StringConstraints(max_length=64)]] = Field(
        default_factory=dict,
        max_length=MAX_COLUMNS,
        description="Per column in `clear_unconvertible`, the `losses` its preview returned; "
        "refused with `TYPE_CHANGE_LOSSES_CHANGED` once the values to empty changed.",
    )


class ConversionExample(_Schema):
    before: str = Field(description="The value as it reads now.")
    after: str | None = Field(
        description="What it becomes, empty when the cell is emptied; `null` when it cannot "
        "convert."
    )


class TypeChangePreview(_Schema):
    """What changing one column's type would do to the values it holds."""

    column_id: UUID
    label: str
    from_type: ColumnTypeName
    to_type: ColumnTypeName
    unchanged: int = Field(description="Values that read the same in the new type.")
    rewritten: int = Field(description="Values rewritten into the new type.")
    unconvertible: int = Field(
        description="Values that do not read as the new type: refused, or emptied once "
        "the column is in `clear_unconvertible`."
    )
    can_clear: bool = Field(
        description="Whether those values may be emptied: not when the column is required."
    )
    losses: str = Field(
        description="A digest of exactly which values would be emptied - each record and "
        "its value - with the new type and time zone. Send it back in `expected_losses` "
        "to empty them."
    )
    examples: list[ConversionExample] = Field(
        description="Up to three rewritten values, then up to three that do not convert."
    )


class SchemaPreview(_Schema):
    """What a schema change would rewrite, read without writing anything."""

    columns: list[TypeChangePreview] = Field(description="One entry per column changing type.")


class TableSummary(_Schema):
    default_view_id: UUID | None = None
    id: UUID
    icon: ResourceIconName | None = None
    name: str
    description: str | None = None
    visibility: VisibilityName
    owner_user_id: UUID | None = None
    schema_version: int
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime | None = None
    can_edit: bool = Field(
        default=False,
        description="Whether this caller may edit this table: role scope or an "
        "explicit grant, resolved server-side so a catalog row never shows a "
        "control the write would refuse.",
    )


class TableRead(TableSummary):
    columns: list[ColumnDef]
    can_manage: bool = Field(
        default=False,
        description="Whether this caller may rename the table, change its columns or "
        "default view, or archive it. The same as `can_edit`, except on a task board, "
        "where adding and editing tasks stays open to its audience and changing the "
        "board is for an administrator or the leader of its scope.",
    )
    can_restore: bool = Field(
        default=False,
        description="Whether the table is archived and this caller may restore it with "
        "`POST /tables/{table_id}/unarchive`. `can_edit` is false on an archived table.",
    )


class RecordSource(_Schema):
    """Server-recorded origin of a write, separate from its authorizing member."""

    kind: Literal["user", "agent", "api", "workflow", "system"]
    id: UUID | None = None
    name: str = Field(max_length=255)
    slug: str | None = None
    has_avatar: bool = False
    avatar_color: int | None = None
    drafted_by_id: UUID | None = Field(
        default=None,
        description=(
            "The agent whose suggestion a person accepted in this write, which is the "
            "person's own; absent on every other write."
        ),
    )
    drafted_by_name: str | None = Field(default=None, max_length=255)

    def stored(self) -> dict[str, str | int | bool | None]:
        stored: dict[str, str | int | bool | None] = {
            "kind": self.kind,
            "id": str(self.id) if self.id else None,
            "name": self.name,
            "slug": self.slug,
            "has_avatar": self.has_avatar,
            "avatar_color": self.avatar_color,
        }
        # Only when there is one, so every other write's source reads as it always did.
        if self.drafted_by_id is not None:
            stored["drafted_by_id"] = str(self.drafted_by_id)
            stored["drafted_by_name"] = self.drafted_by_name
        return stored


TableSort = Literal["name", "updated_at", "last_change", "home"]
"""`updated_at` is a table's own last change; `last_change` also counts its records'."""


class TableScope(StrEnum):
    """The tabs of the Tables home. A table may fall in more than one."""

    MINE = "mine"
    ORGANIZATION = "organization"
    AGENTS = "agents"
    PROJECTS = "projects"
    SHARED = "shared"


class TableBelonging(_Schema):
    """What a table belongs to, as the Tables home names it."""

    kind: Literal["me", "person", "organization", "group", "agent", "project", "room"] = Field(
        description="The caller's own table or board (`me`), another person's, the "
        "organization's, or a group's, an agent's or a project's task board or linked table"
    )
    id: UUID | None = Field(
        default=None, description="The person, group, agent or project; none for `me`"
    )
    name: str | None = Field(default=None, description="Its name, where it has one")


class TableLastChange(_Schema):
    """The most recent write to one of a table's records."""

    at: datetime
    source: RecordSource | None = Field(
        default=None, description="Who or what wrote it: a person, an agent, a key or a workflow"
    )


class TablePreviewColumn(_Schema):
    """One column of a table's preview."""

    label: str
    type: ColumnTypeName


class TablePreviewCell(_Schema):
    """One cell of a table's preview, as text: a choice by its label, other values as stored."""

    text: str | None = Field(default=None, description="The start of the value; null when empty")
    color: OptionColor | None = Field(
        default=None, description="The choice's own color; empty uses the automatic palette"
    )
    choice: int | None = Field(
        default=None,
        description="Where the choice stands among its column's, which picks its automatic color",
    )


class TablePreview(_Schema):
    """The first columns and the newest records of a table, for its card."""

    columns: list[TablePreviewColumn]
    rows: list[list[TablePreviewCell]] = Field(description="One list per record, in column order")


class TableListItem(TableSummary):
    """A table as the catalog lists it: how much it holds, beside what it is."""

    record_count: int = Field(description="How many records the table holds")
    column_count: int = Field(description="How many live columns its current schema has")
    belongs_to: TableBelonging = Field(description="What the table belongs to")
    view_kinds: list[str] = Field(
        default_factory=list,
        description="The kinds of the views the caller can open on it: shared ones and their own",
    )
    last_change: TableLastChange | None = Field(
        default=None, description="The latest record write; none for a table without records"
    )
    preview: TablePreview | None = Field(
        default=None,
        description="Its first columns and newest records, when the list was asked for `previews`; "
        "none for a table without a column that reads as plain text",
    )


class TableScopeCounts(_Schema):
    """How many tables the caller sees in each tab of the Tables home; one may count in several."""

    mine: int
    organization: int
    agents: int
    projects: int
    shared: int


MAX_PAGE_SEARCH = 50


class PageHit(_Schema):
    """A record that reads as a page: its table has a document column."""

    table_id: UUID
    table_name: str
    record_id: UUID
    title: str


class PageSearch(_Schema):
    items: list[PageHit]
    has_more: bool


class TableList(_Schema):
    items: list[TableListItem]
    total: int
    scopes: TableScopeCounts = Field(
        description="Counts per tab, over the same search and archive filter as `items`"
    )


class SchemaVersionRead(_Schema):
    version: int
    columns: list[ColumnDef]
    created_by: UUID | None = None
    created_at: datetime


class SchemaVersionList(_Schema):
    items: list[SchemaVersionRead]


class RecordCreate(_Request):
    external_id: ExternalId | None = Field(
        default=None, description="Your own key for the record, unique within the table"
    )
    values: dict[CellKey, CellValue] = Field(
        default_factory=dict, description="Cell values keyed by column id"
    )


MAX_BATCH = 200
"""Records one batch create writes: a CSV import sends its rows this many at a time."""


class RecordBatchCreate(_Request):
    """Records to create together, each on its own: one refused is reported, not fatal."""

    records: list[RecordCreate] = Field(min_length=1, max_length=MAX_BATCH)
    update_existing: bool = Field(
        default=False,
        description="Update a record whose external id the table already holds with the "
        "values given, rather than refusing it as taken - importing a file again.",
    )
    as_of: AwareDatetime | None = Field(
        default=None,
        description="When the import began: the `as_of` its first batch answered, never a future time. An "
        "`update_existing` row leaves a record changed after it as it is and reports it as "
        "`REVISION_CONFLICT`. Omitted, the batch begins an import of its own.",
    )


class RecordBatchFailure(_Schema):
    index: int = Field(description="The record's position in the batch, from 0")
    code: str = Field(description="The refusal's code, as a single create would answer it")
    message: str
    details: dict[str, Any] | None = None


class RecordBatchResult(_Schema):
    created: int = Field(description="How many of the batch's records were written")
    updated: int = Field(
        default=0, description="How many existing records an `update_existing` batch changed"
    )
    failed: list[RecordBatchFailure] = Field(description="Each record that was not, and why")
    as_of: datetime = Field(
        description="When the import began, by the server's clock: send it as `as_of` with "
        "the rest of the import's batches"
    )


MAX_IMPORT_COLUMNS = 500
"""The most columns a file imported in the background may have."""

IMPORT_EXTERNAL_ID = "external_id"
"""What `ImportCreate.mapping` names the file's external-id column with."""


class ImportCreate(_Request):
    """A CSV file to import in the background: its size, and where each of its columns goes."""

    file_name: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0, description="The file's exact size; its parts must add up to it")
    delimiter: Literal[",", ";", "\t"] = Field(
        default=",", description="What separates the file's cells"
    )
    mapping: list[str | None] = Field(
        min_length=1,
        max_length=MAX_IMPORT_COLUMNS,
        description="The column each of the file's columns goes to, in the file's order: a "
        f"column id, `{IMPORT_EXTERNAL_ID}`, or null for one not imported. The file's first "
        "row is its header and is not imported.",
    )
    update_existing: bool = Field(
        default=False,
        description="Update a record whose external id the table already holds, as a batch "
        "with `update_existing` does",
    )
    time_zone: str = Field(
        default="UTC",
        max_length=64,
        description="The IANA zone a timestamp without an offset is read in, e.g. "
        "Europe/Warsaw, as the console reads one in the browser; a date alone is midnight UTC",
    )

    @field_validator("time_zone")
    @classmethod
    def _a_zone_that_exists(cls, value: str) -> str:
        valid_time_zone(value)
        return value


class ImportFailure(_Schema):
    line: int = Field(description="The row's place in the file, the header being 1")
    message: str


class ImportRead(_Schema):
    """How far a background import got. `offset` over `size_bytes` is how much of the file it read."""

    id: UUID
    table_id: UUID
    created_by: UUID | None
    file_name: str
    size_bytes: int
    received_bytes: int = Field(description="How much of the file has been uploaded")
    part_bytes: int = Field(description="How long every part but the last must be")
    state: ImportState
    stop_reason: ImportStop | None = None
    offset: int = Field(description="How many of the file's bytes have been imported")
    rows: int = Field(description="How many of the file's rows have been read, the header not")
    created: int
    updated: int
    refused: int = Field(description="How many rows were not imported")
    failures: list[ImportFailure] = Field(description="The first rows refused, and why")
    created_at: datetime
    finished_at: datetime | None = None


class TableImports(_Schema):
    """A table's recent background imports, and what one more may hold."""

    imports: list[ImportRead] = Field(description="Newest first")
    records: int = Field(description="How many records the table holds")
    record_limit: int = Field(description="How many records a table may hold")
    max_bytes: int = Field(description="The largest file an import takes")
    part_bytes: int = Field(description="How long every part but the last must be")


class RecordUpdate(_Request):
    """A partial update: only the columns named change, and `null` clears one."""

    expected_revision: int = Field(ge=1, description="The revision the caller last read")
    values: dict[CellKey, CellValue]
    drafted_by_run_id: UUID | None = Field(
        default=None,
        description=(
            "The caller's own agent run whose suggestion these values accept. The write "
            "is the caller's, and its history names that run's agent as having drafted it."
        ),
    )


MAX_DRAFT_INSTRUCTION = 2_000


class RecordDraftRequest(_Request):
    """Ask an agent to write into a record's document; nothing is saved until accepted."""

    agent_id: UUID
    instruction: str = Field(
        min_length=1,
        max_length=MAX_DRAFT_INSTRUCTION,
        description="What to write, in the person's words.",
    )


class RecordUpsert(_Request):
    """Create the record with this external id, or update it if it exists.

    `expected_revision` is required when the record already exists and ignored
    when it does not.
    """

    values: dict[CellKey, CellValue]
    expected_revision: int | None = Field(default=None, ge=1)


class LinkedRecord(_Schema):
    """One record a link column points at, named for whoever reads the link."""

    id: UUID
    label: str = Field(description="The linked record's first text value, or its id.")


MAX_CELL_SOURCES = 10


class CellSource(_Schema):
    """A page an agent says it took a cell's value from."""

    title: Annotated[str, StringConstraints(max_length=200)] = ""
    url: Annotated[str, StringConstraints(max_length=2_000)]


class CellMeta(_Schema):
    """Where an agent-filled cell came from (#3900). A person's edit of the cell drops it."""

    state: Literal["filled", "needs_review", "failed"]
    authored: bool = Field(
        default=True,
        description="Whether the cell's value is the agent's. False when an attempt failed "
        "over a value a person wrote, which stays theirs.",
    )
    agent_id: UUID | None = None
    run_id: UUID | None = None
    fill_id: UUID | None = None
    sources: list[CellSource] = Field(default_factory=list, max_length=MAX_CELL_SOURCES)
    note: Annotated[str, StringConstraints(max_length=500)] | None = Field(
        default=None,
        description="Why the agent was unsure, or why the cell could not be filled.",
    )
    filled_at: datetime


class RecordRead(_Schema):
    id: UUID
    table_id: UUID
    external_id: str | None = None
    schema_version: int
    values: dict[str, Any]
    revision: int
    created_at: datetime
    updated_at: datetime | None = None
    created_by: UUID | None = None
    updated_by: UUID | None = None
    created_source: RecordSource | None = None
    updated_source: RecordSource | None = None
    links: dict[str, list[LinkedRecord]] = Field(
        default_factory=dict,
        description="Each link column's records, by column id, with a label to show them by. "
        "A table the reader may not see is left out.",
    )
    cell_meta: dict[str, CellMeta] = Field(
        default_factory=dict,
        description="Each agent-filled cell's origin, by column id: its state, the run "
        "that filled it and its sources. A cell a person wrote has none.",
    )

    @field_validator("cell_meta", mode="before")
    @classmethod
    def _no_meta(cls, value: object) -> object:
        """A record written before agent fills existed holds `NULL`: no filled cells."""
        return {} if value is None else value


class FillStart(_Request):
    """Start filling a column, or with `dry_run` only estimate what it would cost."""

    dry_run: bool = False
    refill: bool = Field(
        default=False,
        description="Fill every cell again, a person's edits included; otherwise only empty cells.",
    )
    rest: bool = Field(
        default=False,
        description="With `refill`, only the cells the column's last refill did not reach, "
        "for a refill of more records than one fill takes.",
    )


class CellAccept(_Request):
    """Keep the answer a reviewer was shown, and only that one."""

    revision: int = Field(
        ge=1,
        description="The record revision the reviewer saw. A fill that answered again "
        "since then moved it on, and the answer shown is no longer the one kept.",
    )
    run_id: UUID | None = Field(
        description="The run whose answer the reviewer saw, from the cell's `cell_meta`. "
        "A refill that wrote the same value keeps the revision but replaces the run, "
        "its note and its sources, so the revision alone cannot tell the two apart.",
    )


class FillEstimate(_Schema):
    cells: int = Field(description="How many cells a fill would take, at most the per-run cap.")
    more: int = Field(description="Cells past the per-run cap, left for a later fill.")
    per_cell_usd: Decimal | None = Field(
        default=None, description="An estimate; none when there is nothing to base one on."
    )
    total_usd: Decimal | None = None
    basis: Literal["column", "agent", "none"] = Field(
        description="`column`: this column's earlier fills; `agent`: the agent's recent runs."
    )


class FillRead(_Schema):
    id: UUID
    column_id: UUID
    agent_id: UUID
    runs_as_user_id: UUID | None = Field(
        description="The member whose write or start began the fill, told what to review. "
        "Each cell is asked as whoever queued it last."
    )
    started_by: UUID | None
    trigger: FillTrigger
    refill: bool
    state: FillState
    stop_reason: FillStop | None = Field(
        description="Why it stopped early: `asked` (somebody pressed Stop), `budget` (the "
        "agent's or organization's budget is spent), `limit` (the table's cells for the day), "
        "`access` (from before cells ran as whoever queued them), `changed` (the "
        "column's fill changed or went)."
    )
    total: int
    filled: int
    review: int
    failed: int
    skipped: int
    queued: int = Field(description="Cells still waiting.")
    asking_record_id: UUID | None = Field(
        default=None, description="The record whose cell the agent is filling right now, if any."
    )
    cost_usd: Decimal
    created_at: datetime
    finished_at: datetime | None


class FillOutcome(_Schema):
    estimate: FillEstimate
    fill: FillRead | None = Field(
        default=None, description="The fill started or joined; none for a dry run or no cells."
    )


class FillStatus(_Schema):
    fill: FillRead | None = Field(default=None, description="The column's latest fill, if any.")


class RecordFilter(_Request):
    """One condition on one column. All the filters of a query must hold."""

    # A filter names a field within its table, never an independently selectable resource.
    column_id: UUID = Field(json_schema_extra={"x-table-column-id": True})
    op: FilterOp
    value: FilterValue = Field(
        default=None,
        description=(
            "The operand. A list for `in`, a boolean for `is_null` (true means the cell is empty), "
            "otherwise a value of the column's type."
        ),
    )


class RecordSort(_Request):
    by: str = Field(
        default="created_at",
        description="`created_at`, `updated_at` or a column id. Ties always break on the record id.",
    )
    direction: SortDirection = "asc"


class RecordQuery(_Request):
    columns: list[UUID] | None = Field(
        default=None,
        max_length=MAX_COLUMNS,
        description="Return only these live columns in values and links; null returns all columns.",
    )
    filters: list[RecordFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    search: SearchTerm | None = Field(
        default=None,
        description=(
            "Text a record must contain, ignoring case, in any live text or long text "
            "column or in the label of a select option it holds. Blank searches nothing."
        ),
    )
    sort: RecordSort = Field(default_factory=RecordSort)
    skip: int = Field(default=0, ge=0, le=MAX_SKIP)
    limit: int = Field(default=50, ge=1, le=MAX_LIMIT)


MAX_COUNT = 100_000
"""The furthest a count goes: past it, only that there are more is worth knowing."""


class RecordCountQuery(_Request):
    """The filters and search of a `RecordQuery`, without its order or page."""

    filters: list[RecordFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    search: SearchTerm | None = Field(default=None, description="As a `RecordQuery`'s.")


class RecordExportQuery(_Request):
    """What an export writes: the records a query matches, in its order, as CSV."""

    include_metadata: bool = Field(
        default=False,
        description="Append immutable created_at, updated_at, created_by and updated_by fields",
    )

    filters: list[RecordFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    search: SearchTerm | None = Field(default=None, description="As a `RecordQuery`'s.")
    sort: RecordSort = Field(default_factory=RecordSort)
    columns: list[UUID] | None = Field(
        default=None,
        max_length=MAX_COLUMNS,
        description="The live columns to write, in order; `null` writes every live one",
    )


class RecordCount(_Schema):
    count: int = Field(description=f"How many records match, at most {MAX_COUNT:,}.")
    capped: bool = Field(description="Whether more match than that, so `count` is a floor.")


class RecordList(_Schema):
    """A page of records. There is no total: counting a filtered table is not cheap."""

    items: list[RecordRead]
    skip: int
    limit: int
    has_more: bool = Field(description="Whether another page follows this one")


class RecordRevisionRead(_Schema):
    """One change to a record, as its history keeps it."""

    revision: int = Field(description="The record's revision after this change")
    operation: Literal["create", "update", "retype"] = Field(
        description="`retype`: a change of its column's type rewrote or emptied the cell."
    )
    at: datetime
    actor: RecordSource | None = Field(
        default=None,
        description="Who or what made it: a person, an agent, a key or a workflow. A change "
        "from before sources were kept names the member it ran as",
    )
    before: dict[str, Any] = Field(
        description="An update's changed cells as they were; a cell absent here was empty"
    )
    after: dict[str, Any] = Field(
        description="An update's changed cells as they became, or a creation's whole record"
    )
    before_text: dict[str, str] = Field(
        default_factory=dict,
        description="A `retype`'s old values as their old column read them, by column id: "
        "`before` holds them in the type they no longer have.",
    )


class RecordRevisionList(_Schema):
    """A record's changes, newest first."""

    items: list[RecordRevisionRead]
    has_more: bool = Field(description="Whether older changes follow this page")


class RecordRestore(_Request):
    expected_revision: int = Field(ge=1, description="The revision the caller last read")


MAX_COMMENT_MENTIONS = 20


class RecordCommentCreate(_Request):
    body: str = Field(min_length=1, max_length=MAX_COMMENT_LENGTH, description="Markdown")
    parent_id: UUID | None = Field(
        default=None,
        description="Answer this comment's thread; a reply to a reply joins the same thread",
    )
    mentions: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_COMMENT_MENTIONS,
        description="Members the comment names with `@`. Each who can open the table is told",
    )
    ask_agent_id: UUID | None = Field(
        default=None,
        description=(
            "An agent the comment asks with `@`. It runs as the commenter, with the "
            "record and the thread as data, and its answer is posted in the thread"
        ),
    )


class RecordCommentUpdate(_Request):
    body: str = Field(min_length=1, max_length=MAX_COMMENT_LENGTH, description="Markdown")
    mentions: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_COMMENT_MENTIONS,
        description="Every member the edited comment names; one named for the first time is told",
    )


class CommentMention(_Schema):
    id: UUID
    name: str


class RecordCommentRead(_Schema):
    id: UUID
    record_id: UUID
    parent_id: UUID | None
    body: str
    author: RecordSource = Field(description="Who or what wrote it: a person, an agent, a key")
    mentions: list[CommentMention]
    created_at: datetime
    edited_at: datetime | None = None
    can_edit: bool = Field(description="Whether the caller wrote it and so may change it")
    can_delete: bool = Field(description="Whether the caller wrote it or may edit the table")


class RecordCommentList(_Schema):
    """A record's comments, oldest first; a reply follows its thread's first comment."""

    items: list[RecordCommentRead]
    has_more: bool = Field(description="Whether newer comments follow this page")


class RecordCommentWrite(_Schema):
    comment: RecordCommentRead
    unreached: list[str] = Field(
        default_factory=list,
        description="The names of people the comment named who cannot open the table, "
        "so were not told",
    )
    asked: RunRequestRead | None = Field(
        default=None,
        description="The run answering the comment, for one that asked an agent: poll it. "
        "Its answer is not posted until the caller posts it",
    )


class RecordCommentAnswer(_Schema):
    """An agent the caller asked in this record's comments, and its answer awaiting them."""

    request: RunRequestRead = Field(description="The run request, as it stands")
    agent_id: UUID = Field(description="The agent asked")
    agent_name: str = Field(description="Its name now, or empty once it is deleted")
    thread_id: UUID = Field(description="The thread its answer would be posted in")
    comment: str | None = Field(
        default=None,
        description="Exactly what posting it writes in the thread, once the run has an "
        "answer: the answer, cut to a comment's length when longer.",
    )
    shortened: bool = Field(
        default=False, description="The answer is longer than a comment, so `comment` is cut."
    )


class RecordCommentAnswerList(_Schema):
    """The caller's asks on a record they have neither posted nor dismissed, newest first."""

    items: list[RecordCommentAnswer]


class LinkedFromRecord(_Schema):
    """A record of another table whose link column names this one."""

    table_id: UUID
    table_name: str
    column_id: UUID
    column_label: str
    record_id: UUID
    title: str = Field(description="Its first text cell, or its table's name when that is empty")


class LinkedProject(_Schema):
    id: UUID
    name: str


class RecordLinkedFrom(_Schema):
    """What points at a record: other records that link to it, and projects holding its table."""

    records: list[LinkedFromRecord]
    projects: list[LinkedProject]
    has_more: bool = Field(
        description="Whether the list stopped at its limit of 50 with more tables or records to read"
    )


class RecordExists(_Schema):
    exists: bool


class ErrorBody(_Schema):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorEnvelope(_Schema):
    """The one error shape every table route answers with, for OpenAPI clients."""

    error: ErrorBody


class TableImageRead(BaseModel):
    """A table-scoped address, with no bytes or storage details in JSON."""

    id: UUID
    url: str
