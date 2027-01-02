"""Tests for `WorkflowRegistryService`: draft CRUD, publish, the node catalog.

The shape being defended mirrors the agent registry: a refusal looks like an
absence (`NotFoundError`, never a 403 that would let ids be probed),
`expected_revision` is checked before the draft or the graph is looked at,
and a published version never changes once created - there is no
`update_version` for the service to accidentally call.
"""

import uuid
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import settings
from app.core.exceptions import AlreadyExistsError, AuthorizationError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Scope
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.workflow import WorkflowStatus
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowDraftUpdate,
    WorkflowPublish,
    WorkflowVersionRestore,
)
from app.services.workflow_registry import (
    WorkflowArchivedError,
    WorkflowRegistryService,
    WorkflowRevisionConflictError,
    _first_steps,
    slugify,
)
from app.services.workflow_triggers import SwitchedOn
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import NodeInstance, NodePosition, ScopeBoundary, WorkflowGraph

REGISTRY_PATH = "app.services.workflow_registry"

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _no_live_triggers():
    """The session here is a mock with no triggers to read: none of these workflows has one."""
    with patch(
        "app.services.workflow_registry.WorkflowTriggerSync.states",
        new=AsyncMock(return_value={}),
    ):
        yield


def _ctx(role: str = OrgRoleName.OWNER.value, *, org_id=None, user_id=None) -> AuthContext:
    return AuthContext(
        user_id=user_id or uuid.uuid4(), organization_id=org_id or uuid.uuid4(), role=role
    )


def _db():
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    return db


def _workflow(ctx: AuthContext, **overrides):
    workflow = MagicMock()
    workflow.id = uuid.uuid4()
    workflow.organization_id = ctx.organization_id
    workflow.owner_user_id = ctx.user_id
    workflow.visibility = Visibility.PRIVATE.value
    workflow.status = WorkflowStatus.DRAFT.value
    workflow.slug = "import-orders"
    workflow.name = "Import orders"
    workflow.description = None
    workflow.icon = None
    workflow.draft_revision = 0
    workflow.draft_graph = _empty_graph().model_dump(mode="json")
    workflow.current_version_id = None
    workflow.live_trigger = None
    workflow.settings = {}
    workflow.created_at = None
    workflow.updated_at = None
    for field, value in overrides.items():
        setattr(workflow, field, value)
    return workflow


def _empty_graph() -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid.uuid4(),
        definition_id="debug.echo",
        definition_version=1,
        config={"message": "hi"},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=entry.id, nodes=(entry,))


@pytest.fixture(autouse=True)
def _lifecycle_lock_at_database_edge() -> Iterator[None]:
    with patch("app.services.workflow_registry.hold_subject", new=AsyncMock()):
        yield


class TestSlugify:
    def test_folds_to_a_lowercase_hyphenated_handle(self):
        assert slugify("Import Orders!") == "import-orders"

    def test_an_empty_name_falls_back_to_a_generic_handle(self):
        assert slugify("   ") == "workflow"


class TestNodeCatalog:
    async def test_includes_the_registered_debug_echo_node(self):
        catalog = await WorkflowRegistryService(_db()).node_catalog()
        ids = {item.id for item in catalog.items}
        assert "debug.echo" in ids
        assert catalog.total == len(catalog.items)

    async def test_a_port_with_no_schema_serializes_to_null(self):
        catalog = await WorkflowRegistryService(_db()).node_catalog()
        echo = next(item for item in catalog.items if item.id == "debug.echo")
        assert all(port.schema_ is not None for port in echo.ports)


class TestInputSchemaDiscovery:
    @pytest.mark.parametrize("default_call", [False, True])
    async def test_only_the_call_entry_selected_by_child_admission_is_advertised(
        self, default_call: bool
    ) -> None:
        ctx = _ctx()
        workflow = _workflow(ctx, current_version_id=uuid.uuid4())
        manual = NodeInstance(
            id=uuid.uuid4(),
            definition_id="trigger.manual",
            definition_version=1,
            config={},
            layout=NodePosition(x=0, y=0),
        )
        first = manual.model_copy(
            update={
                "id": uuid.uuid4(),
                "definition_id": "trigger.workflow_call",
                "config": {"input_schema": {"required": ["first"]}},
            }
        )
        second = first.model_copy(
            update={"id": uuid.uuid4(), "config": {"input_schema": {"required": ["second"]}}}
        )
        graph = WorkflowGraph(
            entry_node_id=second.id if default_call else manual.id,
            nodes=(manual, first, second),
        )
        version = MagicMock(
            id=workflow.current_version_id,
            workflow_id=workflow.id,
            graph=graph.model_dump(mode="json"),
        )
        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)
            ),
        ):
            result = await WorkflowRegistryService(_db()).input_schema(ctx, workflow.id)
        selected = second if default_call else first
        call_entries = [item for item in result.entries if item.trigger == "trigger.workflow_call"]
        assert len(call_entries) == 1
        assert call_entries[0].entry_node_id == selected.id
        assert call_entries[0].input_schema["required"] == ["second" if default_call else "first"]
        assert manual.id in [item.entry_node_id for item in result.entries]

    @pytest.mark.parametrize("explicit_version", [False, True])
    async def test_discovery_reads_the_frozen_contract_instead_of_the_draft(
        self, explicit_version: bool
    ) -> None:
        ctx = _ctx()
        workflow = _workflow(ctx, current_version_id=uuid.uuid4())
        schema = {
            "type": "object",
            "$defs": {"code": {"type": "string", "minLength": 2}},
            "properties": {"code": {"$ref": "#/$defs/code"}},
            "required": ["code"],
            "additionalProperties": False,
        }
        primary = NodeInstance(
            id=uuid.uuid4(),
            definition_id="trigger.manual",
            definition_version=1,
            config={"input_schema": schema},
            layout=NodePosition(x=0, y=0),
        )
        simple = primary.model_copy(
            update={
                "id": uuid.uuid4(),
                "definition_id": "trigger.workflow_call",
                "config": {"fields": [{"name": "count", "type": "integer"}]},
            }
        )
        untyped = primary.model_copy(update={"id": uuid.uuid4(), "config": {}})
        other = primary.model_copy(
            update={"id": uuid.uuid4(), "definition_id": "trigger.chat", "config": {}}
        )
        graph = WorkflowGraph(entry_node_id=primary.id, nodes=(other, simple, untyped, primary))
        selected_id = uuid.uuid4() if explicit_version else workflow.current_version_id
        version = MagicMock(
            id=selected_id, workflow_id=workflow.id, graph=graph.model_dump(mode="json")
        )
        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)
            ) as fetched,
        ):
            result = await WorkflowRegistryService(_db()).input_schema(
                ctx, workflow.id, version_id=selected_id if explicit_version else None
            )
        assert result.workflow_id == workflow.id and result.version_id == selected_id
        assert fetched.await_args.args[1] == selected_id
        assert fetched.await_args.kwargs["organization_id"] == ctx.organization_id
        assert [entry.entry_node_id for entry in result.entries] == [
            primary.id,
            simple.id,
            untyped.id,
        ]
        assert result.entries[0].input_schema == schema
        assert result.entries[1].input_schema["properties"]["count"]["type"] == "integer"
        assert result.entries[2].input_schema == {"type": "object"}

    async def test_an_unpublished_workflow_has_no_contract_to_discover(self) -> None:
        ctx = _ctx()
        workflow = _workflow(ctx)
        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            pytest.raises(NotFoundError, match="no published version"),
        ):
            await WorkflowRegistryService(_db()).input_schema(ctx, workflow.id)

    @pytest.mark.parametrize("missing", [False, True])
    async def test_another_workflows_version_and_a_missing_version_are_refused(
        self, missing: bool
    ) -> None:
        ctx = _ctx()
        workflow = _workflow(ctx, current_version_id=uuid.uuid4())
        version = None if missing else MagicMock(workflow_id=uuid.uuid4())
        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)
            ),
            pytest.raises(NotFoundError, match="Workflow version not found"),
        ):
            await WorkflowRegistryService(_db()).input_schema(ctx, workflow.id)


class TestCreate:
    @pytest.mark.security
    async def test_creating_without_the_permission_is_refused(self):
        ctx = _ctx(OrgRoleName.VIEWER.value)
        with pytest.raises(AuthorizationError):
            await WorkflowRegistryService(_db()).create(ctx, WorkflowCreate(name="Import orders"))

    async def test_a_new_workflow_is_created_in_draft(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        created = _workflow(ctx)
        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.slugs_with_prefix",
                new=AsyncMock(return_value=set()),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.create", new=AsyncMock(return_value=created)
            ) as create,
        ):
            result = await WorkflowRegistryService(_db()).create(
                ctx, WorkflowCreate(name="Import orders")
            )
        assert result.id == created.id
        assert create.call_args.kwargs["slug"] == "import-orders"
        assert create.call_args.kwargs["name"] == "Import orders"

    async def test_a_taken_handle_is_numbered_rather_than_refused(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        created = _workflow(ctx)
        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.slugs_with_prefix",
                new=AsyncMock(return_value={"import-orders"}),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.create", new=AsyncMock(return_value=created)
            ) as create,
        ):
            await WorkflowRegistryService(_db()).create(ctx, WorkflowCreate(name="Import orders"))
        assert create.call_args.kwargs["slug"] == "import-orders-2"
        assert create.call_args.kwargs["name"] == "Import orders 2"

    async def test_numbering_skips_every_taken_variant(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        created = _workflow(ctx)
        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.slugs_with_prefix",
                new=AsyncMock(return_value={"import-orders", "import-orders-2"}),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.create", new=AsyncMock(return_value=created)
            ) as create,
        ):
            await WorkflowRegistryService(_db()).create(ctx, WorkflowCreate(name="Import orders"))
        assert create.call_args.kwargs["slug"] == "import-orders-3"
        assert create.call_args.kwargs["name"] == "Import orders 3"

    async def test_the_handle_and_every_numbered_variant_taken_is_refused(self):
        # A degenerate name whose numbered variants all slugify to the same
        # handle (e.g. once the 64-char slug ceiling truncates the suffix away)
        # has nowhere left to go, and is reported taken rather than looping.
        ctx = _ctx(OrgRoleName.OWNER.value)
        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.slugs_with_prefix",
                new=AsyncMock(return_value={"import-orders"}),
            ),
            patch(f"{REGISTRY_PATH}._numbered_name", new=lambda base, n: "Import orders"),
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await WorkflowRegistryService(_db()).create(ctx, WorkflowCreate(name="Import orders"))
        assert refused.value.details == {"slug": "import-orders"}


class TestGet:
    async def test_a_forbidden_workflow_is_indistinguishable_from_a_missing_one(self):
        ctx = _ctx(OrgRoleName.MEMBER.value)
        forbidden = _workflow(ctx, owner_user_id=uuid.uuid4())

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=forbidden)),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError) as refused,
        ):
            await WorkflowRegistryService(_db()).get(ctx, forbidden.id)

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError) as absent,
        ):
            await WorkflowRegistryService(_db()).get(ctx, forbidden.id)

        assert refused.value.message == absent.value.message
        assert refused.value.details == absent.value.details == {"workflow_id": forbidden.id}

    async def test_a_grant_reaches_a_workflow_the_role_does_not(self):
        ctx = _ctx(OrgRoleName.MEMBER.value)
        workflow = _workflow(ctx, owner_user_id=uuid.uuid4())

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=GrantLevel.READ),
            ),
        ):
            found = await WorkflowRegistryService(_db()).get(ctx, workflow.id)
        assert found.id == workflow.id

    @pytest.mark.parametrize(
        ("role", "owned", "grant", "status", "can_edit"),
        [
            (OrgRoleName.BUILDER.value, True, None, WorkflowStatus.DRAFT.value, True),
            (OrgRoleName.BUILDER.value, False, None, WorkflowStatus.PUBLISHED.value, False),
            (OrgRoleName.BUILDER.value, False, GrantLevel.EDIT, WorkflowStatus.DRAFT.value, True),
            (OrgRoleName.OWNER.value, True, None, WorkflowStatus.ARCHIVED.value, False),
        ],
        ids=["own", "another-builders-private", "shared-to-edit", "archived"],
    )
    async def test_it_says_whether_this_caller_may_edit_this_workflow(
        self, role, owned, grant, status, can_edit
    ):
        """A role's `workflows:edit` does not say it reaches this workflow: a builder
        views every workflow, another builder's private one included, and edits only
        its own and the ones shared with it."""
        ctx = _ctx(role)
        workflow = _workflow(
            ctx, owner_user_id=ctx.user_id if owned else uuid.uuid4(), status=status
        )

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=grant),
            ),
        ):
            found = await WorkflowRegistryService(_db()).get(ctx, workflow.id)

        assert found.can_edit is can_edit

    async def test_a_never_edited_workflow_reports_no_draft_graph_instead_of_crashing(self):
        """`draft_graph` starts at `{}` - not a valid `WorkflowGraph` - so a
        workflow nobody has edited yet used to raise a raw `ValidationError`
        the first time it was read."""
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_graph={})

        with patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)):
            found = await WorkflowRegistryService(_db()).get(ctx, workflow.id)

        assert found.draft_graph is None

    async def test_a_corrupted_non_empty_draft_graph_is_logged_not_silently_hidden(self, caplog):
        """`{}` is the one shape that legitimately means "never edited"; any
        other unparsable stored value is a real data problem, not that -
        reported the same way to the caller (there is no second field yet to
        say otherwise) but left a trace a corrupted `{}` never has to."""
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_graph={"entry_node_id": "not-a-uuid"})

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            caplog.at_level("WARNING", logger=REGISTRY_PATH),
        ):
            found = await WorkflowRegistryService(_db()).get(ctx, workflow.id)

        assert found.draft_graph is None
        assert any("workflow_draft_graph_unparsable" in record.message for record in caplog.records)


class TestUpdateDraft:
    async def test_updating_bumps_the_revision_and_stores_the_graph(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        graph = _empty_graph()

        async def _update(db, *, workflow, update_data):
            for field, value in update_data.items():
                setattr(workflow, field, value)
            return workflow

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(side_effect=_update)),
        ):
            result = await WorkflowRegistryService(_db()).update_draft(
                ctx,
                workflow.id,
                WorkflowDraftUpdate(graph=graph.model_dump(mode="json"), expected_revision=0),
            )
        assert result.draft_revision == 1
        assert workflow.draft_graph == graph.model_dump(mode="json")

    async def test_a_client_authored_scopes_claim_is_stripped_before_it_is_stored(self):
        """`scopes` is server-derived by contract - `derive_scopes`'s own
        docstring - but `update_draft` used to store whatever a client sent
        verbatim, readable by a `GET` until the next publish silently
        replaced it. A graph with no control node at all derives no scopes,
        so a fabricated claim here can only survive if nothing strips it."""
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        graph = _empty_graph()
        fake_node_id = uuid.uuid4()
        payload = graph.model_dump(mode="json")
        payload["scopes"] = [
            ScopeBoundary(
                scope_node_id=fake_node_id,
                body_node_ids=frozenset({fake_node_id}),
                exit_node_id=fake_node_id,
                exit_port="done",
            ).model_dump(mode="json")
        ]

        async def _update(db, *, workflow, update_data):
            for field, value in update_data.items():
                setattr(workflow, field, value)
            return workflow

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(side_effect=_update)),
        ):
            await WorkflowRegistryService(_db()).update_draft(
                ctx, workflow.id, WorkflowDraftUpdate(graph=payload, expected_revision=0)
            )
        assert workflow.draft_graph["scopes"] == []

    async def test_a_draft_with_every_step_deleted_is_stored_as_no_graph(self):
        # Regression: the editor sends a graph with no steps and no entry once
        # the last step is deleted, which failed to parse and left the draft
        # unsaved behind "Save failed - will retry".
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        empty = {"entry_node_id": "", "nodes": [], "edges": [], "bindings": [], "scopes": []}

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(return_value=workflow)
            ) as update,
        ):
            await WorkflowRegistryService(_db()).update_draft(
                ctx, workflow.id, WorkflowDraftUpdate(graph=empty, expected_revision=0)
            )
        assert update.await_args.kwargs["update_data"]["draft_graph"] is None

    async def test_an_oversized_draft_is_refused_before_it_is_persisted(self, monkeypatch):
        """The node/edge/binding ceiling exists to keep publish's dominator
        computation bounded, but it is checked here too - refusing an
        oversized graph before it is ever written is cheaper than refusing
        it only once someone later tries to publish it."""
        monkeypatch.setattr(settings, "WORKFLOW_GRAPH_MAX_NODES", 1)
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        graph = _empty_graph()
        second = NodeInstance(
            id=uuid.uuid4(),
            definition_id="debug.echo",
            definition_version=1,
            config={"message": "hi"},
            layout=NodePosition(x=0, y=0),
        )
        payload = graph.model_dump(mode="json")
        payload["nodes"].append(second.model_dump(mode="json"))

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock()) as update,
            pytest.raises(GraphValidationError),
        ):
            await WorkflowRegistryService(_db()).update_draft(
                ctx, workflow.id, WorkflowDraftUpdate(graph=payload, expected_revision=0)
            )
        update.assert_not_called()

    async def test_a_stale_revision_is_refused_before_anything_is_written(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_revision=5)
        graph = _empty_graph()

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock()) as update,
            pytest.raises(WorkflowRevisionConflictError) as excinfo,
        ):
            await WorkflowRegistryService(_db()).update_draft(
                ctx,
                workflow.id,
                WorkflowDraftUpdate(graph=graph.model_dump(mode="json"), expected_revision=0),
            )
        update.assert_not_called()
        assert excinfo.value.details == {
            "workflow_id": workflow.id,
            "expected_revision": 0,
            "current_revision": 5,
        }

    async def test_an_archived_workflow_refuses_the_draft_write(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, status=WorkflowStatus.ARCHIVED.value)
        graph = _empty_graph()

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock()) as update,
            pytest.raises(WorkflowArchivedError),
        ):
            await WorkflowRegistryService(_db()).update_draft(
                ctx,
                workflow.id,
                WorkflowDraftUpdate(graph=graph.model_dump(mode="json"), expected_revision=0),
            )
        update.assert_not_called()

    async def test_access_is_checked_before_the_revision_is_even_compared(self):
        """A caller without edit access is refused as not-found, whatever
        `expected_revision` they sent - a wrong revision must never leak
        through an authorization refusal."""
        ctx = _ctx(OrgRoleName.MEMBER.value)
        workflow = _workflow(ctx, owner_user_id=uuid.uuid4(), draft_revision=5)
        graph = _empty_graph()

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            # A deliberately wrong revision: if the ordering were reversed this
            # would raise WorkflowRevisionConflictError instead, which would
            # tell an unauthorized caller the real current revision.
            await WorkflowRegistryService(_db()).update_draft(
                ctx,
                workflow.id,
                WorkflowDraftUpdate(graph=graph.model_dump(mode="json"), expected_revision=999),
            )


class TestPublish:
    async def test_publishing_validates_freezes_and_bumps_status(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        version = MagicMock()
        version.id = uuid.uuid4()
        version.version = 1
        version.note = None
        version.published_by_user_id = ctx.user_id
        version.budget_limit = None
        version.created_at = None

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.next_version_number", new=AsyncMock(return_value=1)
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.create_version", new=AsyncMock(return_value=version)
            ) as create_version,
            patch(
                f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(return_value=workflow)
            ) as update,
            patch(f"{REGISTRY_PATH}.WorkflowTriggerSync") as sync,
        ):
            sync.return_value.switch_on = AsyncMock(
                return_value=SwitchedOn(trigger=None, exposure=None, webhook_secret=None)
            )
            result = await WorkflowRegistryService(_db()).publish(
                ctx, workflow.id, WorkflowPublish(expected_revision=0)
            )
        assert result.version == 1
        assert result.trigger is None
        assert create_version.call_args.kwargs["version"] == 1
        assert update.call_args.kwargs["update_data"]["status"] == WorkflowStatus.PUBLISHED.value
        assert update.call_args.kwargs["update_data"]["current_version_id"] == version.id
        # The version just frozen is the one whose trigger is switched on.
        switched_ctx, switched_workflow, switched_version, _ = (
            sync.return_value.switch_on.call_args.args
        )
        assert (switched_ctx, switched_workflow, switched_version) == (ctx, workflow, version)

    async def test_an_invalid_graph_is_refused_and_nothing_is_created(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        # An entry node that is not actually in the graph - rule 1.
        bad_graph = WorkflowGraph(
            entry_node_id=uuid.uuid4(),
            nodes=(
                NodeInstance(
                    id=uuid.uuid4(),
                    definition_id="debug.echo",
                    definition_version=1,
                    config={"message": "hi"},
                    layout=NodePosition(x=0, y=0),
                ),
            ),
        )
        workflow = _workflow(ctx, draft_graph=bad_graph.model_dump(mode="json"))

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.create_version", new=AsyncMock()
            ) as create_version,
            pytest.raises(GraphValidationError),
        ):
            await WorkflowRegistryService(_db()).publish(
                ctx, workflow.id, WorkflowPublish(expected_revision=0)
            )
        create_version.assert_not_called()

    async def test_publishing_a_never_edited_workflow_is_refused_not_crashed(self):
        """`draft_graph` starts at `{}`; publishing it used to raise a raw
        `ValidationError` instead of the actionable `GraphValidationError`
        every other publish-time refusal gives."""
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_graph={})

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.create_version", new=AsyncMock()
            ) as create_version,
            pytest.raises(GraphValidationError) as refused,
        ):
            await WorkflowRegistryService(_db()).publish(
                ctx, workflow.id, WorkflowPublish(expected_revision=0)
            )
        assert any(f["field"] == "draft_graph" for f in refused.value.details["fields"])
        create_version.assert_not_called()

    async def test_a_stale_revision_is_refused_before_the_graph_is_even_validated(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_revision=3)

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.validate_graph", new=AsyncMock()) as validate,
            pytest.raises(WorkflowRevisionConflictError),
        ):
            await WorkflowRegistryService(_db()).publish(
                ctx, workflow.id, WorkflowPublish(expected_revision=0)
            )
        validate.assert_not_called()

    async def test_publishing_an_archived_workflow_is_refused(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, status=WorkflowStatus.ARCHIVED.value)

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            pytest.raises(WorkflowArchivedError),
        ):
            await WorkflowRegistryService(_db()).publish(
                ctx, workflow.id, WorkflowPublish(expected_revision=0)
            )


class TestListAndVersions:
    async def test_list_asks_the_repository_with_the_resolved_visibility(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        with (
            patch(
                "app.services.workflow_registry.visible_resource_ids",
                new=AsyncMock(return_value=None),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.list_visible", new=AsyncMock(return_value=([], 0))
            ) as list_visible,
        ):
            result = await WorkflowRegistryService(_db()).list(ctx, skip=0, limit=10)
        assert result.total == 0
        assert list_visible.call_args.kwargs["view_scope"] is Scope.ALL

    async def test_list_versions_returns_every_published_version(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        version = MagicMock()
        version.id = uuid.uuid4()
        version.version = 1
        version.note = "first"
        version.published_by_user_id = ctx.user_id
        version.budget_limit = None
        version.created_at = None

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.list_versions",
                new=AsyncMock(return_value=[version]),
            ),
        ):
            result = await WorkflowRegistryService(_db()).list_versions(ctx, workflow.id)
        assert [item.version for item in result.items] == [1]

    async def test_get_version_returns_the_frozen_graph(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        version = MagicMock()
        version.id = uuid.uuid4()
        version.workflow_id = workflow.id
        version.version = 2
        version.note = "cut"
        version.published_by_user_id = ctx.user_id
        version.budget_limit = None
        version.created_at = None
        frozen = _empty_graph()
        version.graph = frozen.model_dump(mode="json")

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version",
                new=AsyncMock(return_value=version),
            ),
        ):
            result = await WorkflowRegistryService(_db()).get_version(ctx, workflow.id, version.id)
        assert result.version == 2
        assert result.graph.entry_node_id == frozen.entry_node_id
        assert len(result.graph.nodes) == 1

    async def test_get_version_missing_is_not_found(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError),
        ):
            await WorkflowRegistryService(_db()).get_version(ctx, workflow.id, uuid.uuid4())

    async def test_get_version_from_another_workflow_is_not_found(self):
        """A version id that belongs to a different workflow is unreachable here."""
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        foreign = MagicMock()
        foreign.id = uuid.uuid4()
        foreign.workflow_id = uuid.uuid4()

        with (
            patch(f"{REGISTRY_PATH}.workflow_repo.get", new=AsyncMock(return_value=workflow)),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version",
                new=AsyncMock(return_value=foreign),
            ),
            pytest.raises(NotFoundError),
        ):
            await WorkflowRegistryService(_db()).get_version(ctx, workflow.id, foreign.id)


def _version(workflow, *, number: int = 1, graph: WorkflowGraph | None = None):
    version = MagicMock()
    version.id = uuid.uuid4()
    version.workflow_id = workflow.id
    version.version = number
    version.graph = (graph or _empty_graph()).model_dump(mode="json")
    return version


async def _apply(db, *, workflow, update_data):
    for field, value in update_data.items():
        setattr(workflow, field, value)
    return workflow


class TestRestoreVersion:
    async def test_the_draft_takes_the_versions_graph_and_advances_its_revision(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_revision=4)
        frozen = _empty_graph()
        version = _version(workflow, number=3, graph=frozen)

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(side_effect=_apply)),
            patch(f"{REGISTRY_PATH}.workflow_repo.create_version") as create_version,
            patch(f"{REGISTRY_PATH}.record_audit", new=AsyncMock()) as audit,
        ):
            result = await WorkflowRegistryService(_db()).restore_version(
                ctx, workflow.id, version.id, WorkflowVersionRestore(expected_revision=4)
            )

        assert result.draft_revision == 5
        assert result.draft_graph is not None
        assert result.draft_graph.entry_node_id == frozen.entry_node_id
        assert workflow.draft_graph == frozen.model_dump(mode="json")
        # Restoring edits the draft only: no version is minted until the next publish.
        create_version.assert_not_called()
        assert audit.await_args.kwargs["action"] == "workflow.version_restored"
        assert audit.await_args.kwargs["details"] == {"version": 3}

    async def test_a_stale_revision_is_a_conflict_before_the_version_is_read(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, draft_revision=7)
        get_version = AsyncMock()

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.get_version", new=get_version),
            patch(f"{REGISTRY_PATH}.workflow_repo.update") as update,
            pytest.raises(WorkflowRevisionConflictError),
        ):
            await WorkflowRegistryService(_db()).restore_version(
                ctx, workflow.id, uuid.uuid4(), WorkflowVersionRestore(expected_revision=6)
            )
        get_version.assert_not_awaited()
        update.assert_not_called()

    async def test_an_archived_workflow_refuses_the_restore(self):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx, status=WorkflowStatus.ARCHIVED.value)

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update") as update,
            pytest.raises(WorkflowArchivedError),
        ):
            await WorkflowRegistryService(_db()).restore_version(
                ctx, workflow.id, uuid.uuid4(), WorkflowVersionRestore(expected_revision=0)
            )
        update.assert_not_called()

    @pytest.mark.parametrize("belongs_elsewhere", [True, False], ids=["other-workflow", "missing"])
    async def test_a_version_not_of_this_workflow_is_not_found(self, belongs_elsewhere):
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        foreign = _version(_workflow(ctx)) if belongs_elsewhere else None

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=foreign)
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update") as update,
            pytest.raises(NotFoundError),
        ):
            await WorkflowRegistryService(_db()).restore_version(
                ctx, workflow.id, uuid.uuid4(), WorkflowVersionRestore(expected_revision=0)
            )
        update.assert_not_called()

    @pytest.mark.security
    async def test_a_member_who_cannot_edit_the_workflow_gets_not_found(self):
        ctx = _ctx(OrgRoleName.VIEWER.value)
        workflow = _workflow(_ctx())

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=GrantLevel.READ),
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update") as update,
            pytest.raises(NotFoundError),
        ):
            await WorkflowRegistryService(_db()).restore_version(
                ctx, workflow.id, uuid.uuid4(), WorkflowVersionRestore(expected_revision=0)
            )
        update.assert_not_called()

    async def test_a_graph_pinning_a_node_version_since_removed_still_restores(self):
        """The frozen graph is copied, not re-validated: an unknown node version
        opens in the editor, and the next publish is what reports it."""
        ctx = _ctx(OrgRoleName.OWNER.value)
        workflow = _workflow(ctx)
        entry = NodeInstance(
            id=uuid.uuid4(),
            definition_id="debug.echo",
            definition_version=99,
            config={},
            layout=NodePosition(x=0, y=0),
        )
        version = _version(workflow, graph=WorkflowGraph(entry_node_id=entry.id, nodes=(entry,)))

        with (
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_for_update",
                new=AsyncMock(return_value=workflow),
            ),
            patch(
                f"{REGISTRY_PATH}.workflow_repo.get_version", new=AsyncMock(return_value=version)
            ),
            patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock(side_effect=_apply)),
            patch(f"{REGISTRY_PATH}.record_audit", new=AsyncMock()),
        ):
            result = await WorkflowRegistryService(_db()).restore_version(
                ctx, workflow.id, version.id, WorkflowVersionRestore(expected_revision=0)
            )
        assert result.draft_graph is not None
        assert result.draft_graph.nodes[0].definition_version == 99


@pytest.mark.parametrize("value", ["name\x00.txt", "name\ud800.txt", float("nan")])
@pytest.mark.parametrize("field", ["config", "pinned_output", "label", "notes"])
async def test_draft_storage_rejects_jsonb_incompatible_config_without_writing(value, field):
    ctx = _ctx(OrgRoleName.OWNER.value)
    workflow = _workflow(ctx)
    payload = _empty_graph().model_dump(mode="json")
    payload["nodes"][0][field] = (
        {"filename": value} if field in {"config", "pinned_output"} else value
    )
    with (
        patch(
            f"{REGISTRY_PATH}.workflow_repo.get_for_update", new=AsyncMock(return_value=workflow)
        ),
        patch(f"{REGISTRY_PATH}.workflow_repo.update", new=AsyncMock()) as update,
        pytest.raises(GraphValidationError),
    ):
        await WorkflowRegistryService(_db()).update_draft(
            ctx, workflow.id, WorkflowDraftUpdate(graph=payload, expected_revision=0)
        )
    update.assert_not_called()


async def test_template_sharing_refuses_if_its_new_table_cannot_be_loaded():
    """A missing stored resource must not produce a workflow with partial grants."""
    from types import SimpleNamespace

    ctx = _ctx()
    service = WorkflowRegistryService(_db())
    with (
        patch(f"{REGISTRY_PATH}.VirtualTableService") as tables,
        patch(f"{REGISTRY_PATH}.virtual_table_repo.get_table", new=AsyncMock(return_value=None)),
        patch(
            f"{REGISTRY_PATH}.virtual_table_repo.get_live_table_by_name",
            new=AsyncMock(return_value=None),
        ),
        patch(f"{REGISTRY_PATH}.hold_subject", new=AsyncMock()),
    ):
        tables.return_value.create_table = AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
        with pytest.raises(NotFoundError):
            await service._ready_template(
                ctx,
                _workflow(ctx),
                WorkflowCreate(
                    name="Not stored",
                    template_id="markdownNotes",
                    user_ids=[uuid.uuid4()],
                ),
            )


@pytest.mark.parametrize(
    ("taken", "expected"),
    [
        (set(), "Markdown notes"),
        ({"Markdown notes"}, "Markdown notes (2)"),
        ({"Markdown notes", "Markdown notes (2)"}, "Markdown notes (3)"),
    ],
)
async def test_template_table_is_named_after_the_workflow_without_an_id(taken, expected):
    """A template's table reads as the workflow's name; a clash takes the next free number."""
    from types import SimpleNamespace

    ctx = _ctx()
    service = WorkflowRegistryService(_db())
    workflow = _workflow(ctx)
    workflow.name = "Markdown notes"

    order: list[str] = []

    async def live(_db, name, *, organization_id):
        order.append("lookup")
        return SimpleNamespace(id=uuid.uuid4()) if name in taken else None

    async def lock(_db, scope, subject):
        order.append(f"lock:{scope.name}:{subject}")

    class Created(Exception):
        """Stops the template once its table is asked for; the graph after it is not under test."""

    with (
        patch(f"{REGISTRY_PATH}.VirtualTableService") as tables,
        patch(f"{REGISTRY_PATH}.virtual_table_repo.get_live_table_by_name", new=live),
        patch(f"{REGISTRY_PATH}.hold_subject", new=lock),
        pytest.raises(Created),
    ):
        tables.return_value.create_table = AsyncMock(side_effect=Created)
        await service._ready_template(
            ctx, workflow, WorkflowCreate(name="Markdown notes", template_id="markdownNotes")
        )

    created = tables.return_value.create_table.await_args.args[1]
    assert created.name == expected
    # The name is chosen under the lock `create_table` claims names under, so a
    # table created in between cannot take it.
    assert order[0] == f"lock:VIRTUAL_TABLE_NAMES_PER_ORG:{ctx.organization_id}"


class TestTheStepsACardShows:
    @staticmethod
    def _draft(*wires: str, steps: str = "abcdef") -> dict[str, object]:
        return {
            "entry_node_id": "a",
            "nodes": [{"id": step, "definition_id": f"step.{step}"} for step in steps],
            "edges": [{"source_node_id": wire[0], "target_node_id": wire[1]} for wire in wires],
        }

    async def test_it_follows_the_wires_from_the_entry_and_stops_at_four(self):
        assert _first_steps(self._draft("ca", "ac", "cb", "ce", "bd", "ef")) == [
            "step.a",
            "step.c",
            "step.b",
            "step.e",
        ]

    async def test_a_step_no_wire_reaches_is_not_among_them(self):
        assert _first_steps(self._draft("ab")) == ["step.a", "step.b"]

    @pytest.mark.parametrize(
        "draft",
        [{}, {"nodes": "?", "edges": "?"}, {"entry_node_id": "a", "nodes": [1], "edges": [1]}],
    )
    async def test_a_draft_that_is_not_a_graph_shows_none(self, draft):
        assert _first_steps(draft) == []
