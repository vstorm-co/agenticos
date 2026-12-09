"""The operations that let an agent operate the platform end to end (#3904).

Each is one public API call as the caller, through the route the console uses, so a
tool has no access rules of its own: the route's permission, the caller's grants
and the service's checks decide. An agent's own run never decides an approval;
`ApprovalService.decide` refuses its credential whatever it holds.
"""

import json
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastmcp.exceptions import ValidationError as MCPValidationError
from pydantic import Field, JsonValue, TypeAdapter, ValidationError

from app.schemas.agent import PlatformToolGroup
from app.schemas.table_view import TableViewConfig, ViewKind, ViewName, ViewVisibility
from app.schemas.virtual_table import MAX_BATCH, RecordCreate
from app.services.platform_mcp._api import PlatformApi

type OperatorTool = tuple[str, Callable[..., Awaitable[JsonValue]], bool, PlatformToolGroup]
_OBJECT = TypeAdapter(dict[str, JsonValue])
_VIEW_CONFIG = TypeAdapter(TableViewConfig)
ViewConfig = dict[str, JsonValue]
"""A view's configuration as JSON, checked here: its full schema would cost every
client's context on each listing of the tools, for the two tools that take it."""


def _view_config(value: ViewConfig) -> JsonValue:
    try:
        config = _VIEW_CONFIG.validate_python(value)
    except ValidationError as error:
        raise MCPValidationError(
            json.dumps(
                error.errors(include_input=False, include_context=False, include_url=False)[:5],
                default=str,
            )
        ) from error
    return _OBJECT.validate_python(config.model_dump(mode="json"))


Limit = Annotated[int, Field(ge=1, le=50)]
Skip = Annotated[int, Field(ge=0)]
Note = Annotated[str, Field(max_length=500)]


def operator_tools(api: PlatformApi) -> tuple[OperatorTool, ...]:
    """Bind the operator's tools to the caller, each with its write mark and group."""

    async def call(
        method: str,
        path: str,
        *,
        body: JsonValue = None,
        params: dict[str, str | int | bool] | None = None,
    ) -> dict[str, JsonValue]:
        return _OBJECT.validate_python(await api.request(method, path, json=body, params=params))

    async def list_pending_approvals(limit: Limit = 20, skip: Skip = 0) -> dict[str, JsonValue]:
        """List the tool calls waiting for a person's decision, oldest first.

        With `approvals:decide` this is the organization's queue; without it, only the
        caller's own platform calls that wait for them. Fields the caller may not see
        are left out and `content_hidden` says so. Hand what waits to a person: an
        agent's own run can list approvals but never decide them.
        """
        return await call("GET", "/approvals", params={"limit": limit, "skip": skip})

    async def decide_approval(
        approval_id: UUID, approved: bool, note: Note | None = None
    ) -> dict[str, JsonValue]:
        """Approve or reject one waiting tool call, as the person this connection signs in as.

        Needs `approvals:decide`, except for a person answering their own platform call.
        Works only on a connection made with a person's own key or sign-in, after the
        person said which way to decide; an agent's own run is refused with the link
        where a person decides. A decision is final and recorded in the audit log.
        """
        return await call(
            "POST",
            f"/approvals/{approval_id}",
            body={"approved": approved, "note": note},
        )

    async def create_virtual_table_view(
        table_id: UUID,
        name: ViewName,
        kind: ViewKind,
        config: ViewConfig | None = None,
        shared: bool = False,
    ) -> dict[str, JsonValue]:
        """Save a view of a table: a table, kanban, list, calendar or timeline. Needs `tables:edit` on it.

        `config` keys: `filters`, `search`, `sort`, `visible_columns`, `group_by` (a
        single-select column, required for kanban), `calendar` (`date_field`, optional
        `end_field`, `title_field`, `color_by`, `mode` month/week/day) and `timeline`
        (`start_field`, `end_field`, optional `title_field`, `group_by`, `status_field`,
        `owner_field`, `progress_field`, `dependency_field`, `line_field`, `scale`
        week/month/quarter), all naming live column ids from get_virtual_table. Private
        unless `shared`; check list_virtual_table_views first and reuse a view.
        """
        visibility: ViewVisibility = "shared" if shared else "private"
        return await call(
            "POST",
            f"/tables/{table_id}/views",
            body={
                "name": name,
                "kind": kind,
                "visibility": visibility,
                "config": _view_config(config or {}),
            },
        )

    async def update_virtual_table_view(
        table_id: UUID,
        view_id: UUID,
        name: ViewName | None = None,
        config: ViewConfig | None = None,
        shared: bool | None = None,
    ) -> dict[str, JsonValue]:
        """Rename, reconfigure or share a saved view. Needs its owner, or `tables:edit` for all tables.

        `config` replaces the whole saved configuration: read the view first and send
        it back with your change. Only the view's owner changes whether it is shared.
        """
        body: dict[str, JsonValue] = {}
        if name is not None:
            body["name"] = name
        if config is not None:
            body["config"] = _view_config(config)
        if shared is not None:
            body["visibility"] = "shared" if shared else "private"
        return await call("PATCH", f"/tables/{table_id}/views/{view_id}", body=body)

    async def delete_virtual_table_view(table_id: UUID, view_id: UUID) -> dict[str, JsonValue]:
        """Delete a saved view; the records stay. Needs its owner, or `tables:edit` for all tables."""
        await api.request("DELETE", f"/tables/{table_id}/views/{view_id}")
        return {"deleted": True}

    async def set_default_virtual_table_view(
        table_id: UUID, view_id: UUID | None
    ) -> dict[str, JsonValue]:
        """Choose the shared view a table opens with, or `null` for the plain table. Needs `tables:edit`."""
        return await call(
            "PATCH",
            f"/tables/{table_id}",
            body={"default_view_id": None if view_id is None else str(view_id)},
        )

    async def archive_virtual_table(table_id: UUID) -> dict[str, JsonValue]:
        """Archive a table: its records stay readable and every write is refused. Needs `tables:edit`."""
        return await call("POST", f"/tables/{table_id}/archive")

    async def restore_virtual_table(table_id: UUID) -> dict[str, JsonValue]:
        """Restore an archived table so it takes writes again. Needs `tables:edit`.

        Refused while a live table has taken its name; rename that one first.
        """
        return await call("POST", f"/tables/{table_id}/unarchive")

    async def import_virtual_table_records(
        table_id: UUID,
        records: Annotated[list[RecordCreate], Field(min_length=1, max_length=MAX_BATCH)],
        update_existing: bool = False,
    ) -> dict[str, JsonValue]:
        """Write up to 200 rows read from a file into a table, each on its own. Needs `tables:edit`.

        Map the file's columns to the table's column ids first. Give rows an
        `external_id` to import the same file again with `update_existing`, which
        updates those records instead of refusing them. Returns what was created and
        updated, and each refused row with its index and reason; report those.
        """
        return await call(
            "POST",
            f"/tables/{table_id}/records/batch",
            body={
                "records": [record.model_dump(mode="json") for record in records],
                "update_existing": update_existing,
            },
        )

    async def delete_task(task_id: UUID, expected_revision: int) -> dict[str, JsonValue]:
        """Delete a task from its board. Needs edit access to that board.

        Pass the `revision` get_task returned; a task changed since is refused.
        Prefer setting status `cancelled` when its history should stay visible.
        """
        task = await call("GET", f"/tasks/{task_id}")
        await api.request(
            "DELETE",
            f"/tables/{task['table_id']}/records/{task_id}",
            params={"expected_revision": expected_revision},
        )
        return {"deleted": True}

    tables = PlatformToolGroup.TABLES
    tools = (
        (list_pending_approvals, False, PlatformToolGroup.RUNS),
        (decide_approval, True, PlatformToolGroup.RUNS),
        (create_virtual_table_view, True, tables),
        (update_virtual_table_view, True, tables),
        (delete_virtual_table_view, True, tables),
        (set_default_virtual_table_view, True, tables),
        (archive_virtual_table, True, tables),
        (restore_virtual_table, True, tables),
        (import_virtual_table_records, True, tables),
        (delete_task, True, PlatformToolGroup.TASKS),
    )
    return tuple((function.__name__, function, writes, group) for function, writes, group in tools)
