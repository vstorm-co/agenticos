"""Private copies of stand-alone table schemas with explicitly selected live records."""

from itertools import batched
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError
from app.core.permissions import AuthContext
from app.core.resource_icons import ResourceIconName
from app.schemas.resource_bundle import BundleContentLayer, BundleDestination, BundleResource
from app.schemas.virtual_table import (
    MAX_BATCH,
    MAX_COLUMNS,
    MAX_LIMIT,
    MAX_SKIP,
    CellValue,
    ColumnDef,
    ColumnInput,
    Description,
    Label,
    RecordBatchCreate,
    RecordCreate,
    RecordQuery,
    TableCreate,
    TableRead,
)
from app.services.portability.documents import MAX_DOCUMENT_BYTES
from app.services.virtual_tables import VirtualTableService
from app.services.virtual_tables.types import CellProblem, validate_cell

_LOCAL_ONLY = {
    "link",
    "lookup",
    "rollup",
    "user",
    "multi_user",
    "agent",
    "multi_agent",
    "rich_text",
}


def _portable(column: ColumnDef) -> bool:
    # Live relationships, agent fills and embedded files need destination bindings.
    return (
        column.type not in _LOCAL_ONLY
        and not column.document_templates
        and column.fill is None
        and column.link_table_id is None
        and column.link_column_id is None
        and column.target_column_id is None
        and column.default_template_id is None
        and not column.archived
    )


class TableContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label
    description: Description | None = None
    icon: ResourceIconName | None = None
    columns: list[ColumnDef] = Field(max_length=MAX_COLUMNS)
    records: list[RecordCreate] | None = Field(default=None, max_length=MAX_SKIP)

    @model_validator(mode="after")
    def check_schema(self) -> Self:
        if not all(_portable(column) for column in self.columns):
            raise ValueError("This table needs destination-specific bindings")
        if len({column.id for column in self.columns}) != len(self.columns):
            raise ValueError("A table repeats a column identifier")
        if self.records is not None and not self.supports_records:
            raise ValueError("Automatic numbers cannot be restored as ordinary cells")
        return self

    @property
    def supports_records(self) -> bool:
        return all(column.type != "autonumber" for column in self.columns)


def table_content(table: TableRead) -> TableContent | None:
    columns = [column for column in table.columns if not column.archived]
    if not table.can_manage or not all(_portable(column) for column in columns):
        return None
    return TableContent(
        name=table.name, description=table.description, icon=table.icon, columns=columns
    )


async def export_records(
    db: AsyncSession, ctx: AuthContext, resource: BundleResource
) -> BundleResource:
    service = VirtualTableService(db)
    content = TableContent.model_validate(resource.definition)
    identity = resource.source_id
    if identity is None or not content.supports_records:
        raise BadRequestError(message="This table cannot export records")
    fields = [column.id for column in content.columns if column.type != "formula"]
    # Older records may still select retired options that new writes cannot use.
    retired = {
        str(column.id): column
        for column in content.columns
        if any(option.archived for option in column.options)
    }
    records: list[RecordCreate] = []
    seen: set[UUID] = set()
    size = 0
    while True:
        page = await service.list_records(
            ctx, identity, RecordQuery(columns=fields, skip=len(records), limit=MAX_LIMIT)
        )
        for row in page.items:
            if row.id in seen:
                raise ConflictError(message="The table changed during export")
            seen.add(row.id)
            for key in retired.keys() & row.values.keys():
                try:
                    validate_cell(retired[key], row.values[key])
                except CellProblem as exc:
                    raise BadRequestError(
                        message="Replace archived option values before exporting table records"
                    ) from exc
            record = RecordCreate(external_id=row.external_id, values=row.values)
            size += len(record.model_dump_json().encode())
            if size > MAX_DOCUMENT_BYTES:
                raise BadRequestError(message="Table records exceed the bundle manifest limit")
            records.append(record)
        if not page.has_more:
            break
        if not page.items or len(records) >= MAX_SKIP:
            raise BadRequestError(message="Export at most 10,000 table records")
    if table_content(await service.describe_table(ctx, identity)) != content:
        raise ConflictError(message="Table access or schema changed during export")
    content.records = records
    return resource.model_copy(
        update={
            "definition": content.model_dump(mode="json"),
            "included": resource.included | {BundleContentLayer.TABLE_ROWS},
        }
    )


def _translate(value: CellValue, options: dict[str, str]) -> CellValue:
    if value is None or not options:
        return value
    try:
        if isinstance(value, list):
            return [options[entry] for entry in value]
        return options[str(value)]
    except KeyError as exc:
        raise BadRequestError(message="A table value refers to an unavailable option") from exc


async def create_table(
    db: AsyncSession, ctx: AuthContext, content: TableContent
) -> BundleDestination:
    service = VirtualTableService(db)
    columns = []
    for column in content.columns:
        incoming = ColumnInput.model_validate(column.model_dump(mode="json"))
        incoming.id = None
        for option in incoming.options:
            option.id = None
        incoming.default = _translate(column.default, {str(o.id): o.label for o in column.options})
        columns.append(incoming)
    table = await service.create_table(
        ctx,
        TableCreate(
            name=content.name, description=content.description, icon=content.icon, columns=columns
        ),
    )
    fields = {
        str(old.id): (
            str(new.id),
            {str(a.id): str(b.id) for a, b in zip(old.options, new.options, strict=True)},
        )
        for old, new in zip(content.columns, table.columns, strict=True)
        if old.type != "formula"
    }
    # Storage omits cleared values. A create needs explicit nulls to keep defaults out.
    cleared: dict[str, CellValue] = {
        str(column.id): None
        for column in table.columns
        if column.nullable and column.default is not None and column.type != "formula"
    }
    for batch in batched(content.records or (), MAX_BATCH, strict=False):
        records = []
        for record in batch:
            cells = cleared.copy()
            for key, value in record.values.items():
                if key not in fields:
                    raise BadRequestError(
                        message="A record references an unknown or computed column"
                    )
                target, options = fields[key]
                cells[target] = _translate(value, options)
            records.append(RecordCreate(external_id=record.external_id, values=cells))
        result = await service.create_records(ctx, table.id, RecordBatchCreate(records=records))
        if result.created != len(records):
            raise BadRequestError(
                message="Some records were refused. The table import was cancelled."
            )
    return BundleDestination(id=table.id, version_number=table.schema_version)
