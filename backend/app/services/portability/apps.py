"""Private copies of App source and declared dependencies, never rendered pages."""

from hashlib import sha256
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.services.authz.types import Principal
from app.core.permissions import Perm
from app.db.models.artifact import Artifact, ArtifactMediaType, ConsentState
from app.repositories import artifact as artifact_repo
from app.schemas.artifact import (
    ArtifactAction,
    ArtifactBinding,
    ArtifactForm,
    BindingFilter,
    BindingRequest,
    BindingSort,
    StoredBinding,
    WorkflowLogBinding,
    stored_binding,
)
from app.schemas.virtual_table import ColumnDef
from app.services import artifact, artifact_actions, artifact_bindings
from app.services.agent_registry import AgentRegistryService
from app.services.artifact_consent import VersionConsent
from app.services.file_storage import get_file_storage
from app.services.virtual_tables import TableSource, VirtualTableService
from app.services.virtual_tables.types import OPTION_TYPES


class AppAction(ArtifactAction):
    model_config = ConfigDict(extra="forbid")
    workflow_id: UUID | None = Field(default=None, json_schema_extra={"x-resource": "workflow"})
    agent_id: UUID | None = Field(default=None, json_schema_extra={"x-resource": "agent"})
    label: str = Field(min_length=1, max_length=256)


class AppForm(ArtifactForm):
    model_config = ConfigDict(extra="forbid")
    form_workflow_id: UUID = Field(json_schema_extra={"x-resource": "workflow"})
    node_id: UUID = Field(json_schema_extra={"x-workflow-node-id": True})


class LogQuery(WorkflowLogBinding):
    model_config = ConfigDict(extra="forbid")
    workflow_id: UUID = Field(json_schema_extra={"x-resource": "workflow"})
    node_instance_id: UUID | None = Field(
        default=None, json_schema_extra={"x-workflow-node-id": True}
    )
    # A previous execution is not a dependency that travels to another deployment.
    lines: int | None = Field(default=None, ge=1, le=500)

    @model_validator(mode="after")
    def one_mode(self) -> Self:
        if self.run is not None or (self.lines is None) == (self.days is None):
            raise ValueError("Choose log lines or daily counts")
        return self


def column(source: TableSource, identity: str) -> ColumnDef:
    found = [c for c in source.columns if not c.archived and str(c.id) == identity]
    if len(found) != 1:
        raise BadRequestError(message="An App query needs a live table column")
    return found[0]


class TableQuery(BaseModel):
    """Use column and option labels. Source IDs have no meaning in copied tables."""

    model_config = ConfigDict(extra="forbid")
    name: str
    table_id: UUID = Field(json_schema_extra={"x-resource": "table"})
    types: dict[str, str]
    fields: dict[str, str]
    filters: list[BindingFilter]
    sort: BindingSort
    limit: int = Field(ge=1)

    @classmethod
    def from_query(cls, binding: ArtifactBinding, source: TableSource) -> Self:
        types: dict[str, str] = {}

        def label(identity: str) -> str:
            c = column(source, identity)
            types[c.label] = c.type
            return c.label

        fields = {alias: label(str(cid)) for alias, cid in binding.fields.items()}
        # Select labels can be reused after archiving. An archived option
        # would silently become a different live option if we exported its label.
        for item in binding.filters:
            selected = column(source, str(item.column_id))
            if selected.type in OPTION_TYPES and item.op != "is_null":
                values = item.value if isinstance(item.value, list) else [item.value]
                live = {str(option.id) for option in selected.options if not option.archived}
                if any(not isinstance(value, str) or value not in live for value in values):
                    raise BadRequestError(message="An App query needs a live table option")
        filters = [
            BindingFilter(
                column=label(str(item.column_id)),
                op=item.op,
                value=artifact_bindings.disclosed_filter(
                    column(source, str(item.column_id)), item
                ).value,
            )
            for item in binding.filters
        ]
        by = binding.sort.by
        sort = BindingSort(
            by=by if by in ("created_at", "updated_at") else label(by),
            direction=binding.sort.direction,
        )
        return cls(
            name=binding.name,
            table_id=source.id,
            types=types,
            fields=fields,
            filters=filters,
            sort=sort,
            limit=binding.limit,
        )

    async def resolve(self, db: AsyncSession, ctx: Principal) -> ArtifactBinding:
        source = await VirtualTableService(db).table_source(ctx, self.table_id)

        def identity(label: str) -> str:
            candidates = [c for c in source.columns if not c.archived and c.label == label]
            if len(candidates) != 1 or candidates[0].type != self.types.get(label):
                raise BadRequestError(
                    message="Map this App to a table with matching live column names and types"
                )
            return str(candidates[0].id)

        by = self.sort.by
        request = BindingRequest(
            table=self.table_id,
            fields={alias: identity(name) for alias, name in self.fields.items()},
            filters=[
                item.model_copy(update={"column": identity(item.column)}) for item in self.filters
            ],
            sort=BindingSort(
                by=by if by in ("created_at", "updated_at") else identity(by),
                direction=self.sort.direction,
            ),
            limit=self.limit,
        )
        # The importer must read this table. Cross-table queries require further
        # grants, so this single-table restoration refuses them.
        (checked,) = await artifact_bindings.check_bindings(
            db,
            requested={self.name: request},
            previous=[],
            person=ctx,
            owner=ctx,
            grants={self.table_id: frozenset({"read"})},
        )
        if not isinstance(checked.binding, ArtifactBinding):
            raise BadRequestError(
                message=checked.problem or "The destination cannot answer this App query"
            )
        return checked.binding


class AppContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    title: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=64)
    agent_id: UUID = Field(json_schema_extra={"x-resource": "agent"})
    version: int = Field(ge=1)
    media_type: ArtifactMediaType
    source: str
    checksum: str = Field(pattern=r"^[a-f0-9]{64}$")
    actions: list[AppAction] = Field(max_length=artifact_actions.MAX_ACTIONS)
    form: AppForm | None = Field(default=None, exclude_if=lambda value: value is None)
    tables: list[TableQuery]
    logs: list[LogQuery]

    @model_validator(mode="after")
    def check_source(self) -> Self:
        data = self.source.encode("utf-8")
        problem = artifact.publish_problem(name=self.name, media_type=self.media_type, data=data)
        # ZIP manifests use an empty placeholder until the verified asset arrives.
        if data and (problem or sha256(data).hexdigest() != self.checksum):
            raise ValueError(problem or "The App source does not match its checksum")
        names = [binding.name for binding in [*self.tables, *self.logs]]
        if len(set(names)) != len(names) or len(names) > settings.ARTIFACT_DATA_MAX_BINDINGS:
            raise ValueError("Check the number and names of App bindings")
        if (names or self.actions or self.form) and self.media_type != ArtifactMediaType.HTML:
            raise ValueError("Only HTML Apps can declare queries, actions or a form")
        return self


async def export_app(db: AsyncSession, ctx: Principal, page: Artifact) -> AppContent | None:
    if not page.agent_id:
        return None
    latest = await artifact_repo.latest_version(db, page.id)
    if not latest:
        return None
    tables: list[TableQuery] = []
    logs: list[LogQuery] = []
    for raw in latest.bindings:
        item = stored_binding(raw)
        if isinstance(item, ArtifactBinding):
            source = await VirtualTableService(db).table_source(ctx, item.table_id)
            try:
                tables.append(TableQuery.from_query(item, source))
            except BadRequestError:
                # A stale query makes only this App reference-only, even in discovery.
                return None
        elif item.run is not None:
            return None
        else:
            logs.append(LogQuery.model_validate(item.model_dump()))
    forms = artifact_actions.form_rows(latest.actions)
    if len(forms) > 1:
        return None
    return AppContent(
        title=page.title,
        name=page.name,
        agent_id=page.agent_id,
        version=latest.number,
        media_type=ArtifactMediaType(latest.media_type),
        source=await artifact.version_source_text(latest),
        checksum=latest.sha256,
        actions=[
            AppAction.model_validate(item)
            for item in latest.actions
            if artifact_actions.FORM_KEY not in item
        ],
        form=AppForm.model_validate(forms[0]) if forms else None,
        tables=tables,
        logs=logs,
    )


async def create_app(db: AsyncSession, ctx: Principal, content: AppContent) -> UUID:
    """Keep declarations in history. Restore rechecks every dependency after publication."""
    if not content.source:
        raise BadRequestError(message="The App source file is missing")
    await AgentRegistryService(db).get(ctx, content.agent_id, perm=Perm.AGENTS_EDIT)
    actions = artifact_actions.stored(content.actions) + artifact_actions.stored_form(content.form)
    bound = bool(content.tables or content.logs or actions)
    if bound and settings.ARTIFACT_MAX_VERSIONS < 2:
        raise BadRequestError(message="Keep at least two App versions to import inactive bindings")
    bindings: list[StoredBinding] = [await query.resolve(db, ctx) for query in content.tables]
    bindings.extend(content.logs)
    page = await artifact_repo.create(
        db,
        organization_id=ctx.organization_id,
        owner_user_id=ctx.subject_id,
        agent_id=content.agent_id,
        environment_id=None,
        name=f"{content.name[:50]}-{uuid4().hex[:12]}",
        title=content.title,
    )
    path = artifact.version_storage_path(page, content.checksum, content.media_type)
    data = content.source.encode("utf-8")
    await get_file_storage().save_at(path, data)
    for version in range(1, 3 if bound else 2):
        history = bound and version == 1
        consent = VersionConsent(
            published_by_user_id=ctx.subject_id,
            published_by_membership_id=None,
            query_fingerprint=artifact_bindings.fingerprint(bindings) if history else None,
            consent_state=ConsentState.DECLINED if history else ConsentState.NOT_NEEDED,
        )
        await artifact_repo.create_version(
            db,
            artifact_id=page.id,
            number=version,
            media_type=content.media_type.value,
            size_bytes=len(data),
            sha256=content.checksum,
            storage_path=path,
            run_id=None,
            bindings=[b.model_dump(mode="json") for b in bindings] if history else [],
            actions=actions if history else [],
            consent=consent.columns(),
        )
    await record_audit(
        db,
        actor_user_id=ctx.subject_id,
        organization_id=ctx.organization_id,
        action="artifact.imported",
        target_type="artifact",
        target_id=str(page.id),
        details={"source_version": content.version, "inactive_bindings": bound},
    )
    return page.id
