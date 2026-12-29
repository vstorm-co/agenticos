"""Which fields of a spec the assistant may change, and when a change still fits the draft."""

import uuid
from typing import Any

import pytest

from app.agents.capabilities import REGISTRY, load_builtins
from app.agents.spec import AgentSpec
from app.services import authoring_fields as fields

# Fixed, because they name parametrized cases: xdist workers must collect the same ids.
COLLECTION = "6f1c0a52-3d0e-4c51-9a41-0b6f4f3c2a10"
CONNECTION = "0b8e5d7a-91c4-4e0b-8f2e-5a3c6d1e9b20"
MODEL = "3a9d2c4e-7b15-4f8a-a6c2-1e0d9b8f7c30"
OTHER_MODEL = "c4e17b20-5d3a-4b9e-8c61-2f0a7d6e5b40"


def _spec(**values: Any) -> AgentSpec:
    return AgentSpec.model_validate(
        {
            "name": "Clerk",
            "instructions": "Answer refunds.",
            "description": "Refund questions",
            "model_profile_id": MODEL,
            "model_settings": {"temperature": 0.7},
            "max_steps": 10,
            "capabilities": [
                {"id": "knowledge", "config": {"default_top_k": 5}},
                {"id": "sandbox", "approval": "never"},
                {
                    "id": "subagents",
                    "config": {
                        "inline": [
                            {"name": "triage", "description": "Sorts", "instructions": "Sort."}
                        ]
                    },
                },
            ],
            "collection_ids": [COLLECTION],
            "mcp_servers": [
                {"account": "organization", "connection_id": CONNECTION},
                {"account": "personal", "catalog_key": "notion", "allowed_tools": ["search"]},
            ],
            **values,
        }
    )


class TestTargets:
    def test_every_target_parses_and_nothing_else_does(self):
        for path in (
            "description",
            "model_profile_id",
            "model_settings/top_p",
            "max_steps",
            "capabilities",
            "capabilities/knowledge/config",
            "capabilities/sandbox/approval",
            "capabilities/sandbox/tool_approval/execute",
            "capabilities/subagents/inline/triage/description",
            "collection_ids",
            "context_ids",
            f"mcp_servers/{CONNECTION}/allowed_tools",
        ):
            address = fields.parse(path)
            assert address is not None, path
            assert fields.ops(address)
        for path in (
            "budget/monthly_usd",
            "observability",
            "model_settings/seed",
            "capabilities/knowledge",
            "capabilities/knowledge/secret_id",
            "capabilities/subagents/inline/triage/instructions",
            "capabilities/subagents/config",
            "subagents",
            "mcp_servers/x",
        ):
            assert fields.parse(path) is None, path

    def test_a_personal_binding_is_named_by_its_account_and_catalog_key(self):
        assert fields.server_key({"account": "personal", "catalog_key": "notion"}) == (
            "personal:notion"
        )
        assert fields.server_key({"account": "platform"}) == "platform:"


class TestSet:
    @pytest.mark.parametrize(
        ("path", "base", "new", "check"),
        [
            ("description", "Refund questions", "Refunds and returns", "description"),
            ("model_profile_id", MODEL, OTHER_MODEL, "model_profile_id"),
            ("model_settings/temperature", 0.7, 0.2, "temperature"),
            ("max_steps", 10, 20, "max_steps"),
            ("capabilities/knowledge/config", {"default_top_k": 5}, {"default_top_k": 8}, None),
            ("capabilities/sandbox/approval", "never", "required", None),
            ("capabilities/sandbox/tool_approval/execute", None, "required", None),
            ("capabilities/subagents/inline/triage/description", "Sorts", "Sorts tickets", None),
            (f"mcp_servers/{CONNECTION}/allowed_tools", None, ["search"], None),
            ("mcp_servers/personal:notion/allowed_tools", ["search"], [], None),
        ],
    )
    def test_a_change_applies_once_and_undoes_while_it_stands(self, path, base, new, check):
        spec = _spec()
        document = spec.model_dump(mode="json")
        address = fields.parse(path)
        assert address is not None
        assert fields.read(document, address) == base
        assert fields.stage(spec, path, "set", new) == fields.Staged(base, new)

        written = fields.apply(spec, path, "set", base, new)

        assert written is not None
        assert fields.read(written.model_dump(mode="json"), address) == new
        if check == "temperature":
            assert written.model_settings.temperature == new
        assert fields.apply(written, path, "set", base, new) is None
        assert fields.undo(written, path, "set", base, new) == spec

    def test_a_value_edited_since_is_neither_written_over_nor_undone(self):
        spec = _spec()
        edited = _spec(max_steps=30)

        assert fields.apply(edited, "max_steps", "set", 10, 20) is None
        written = fields.apply(spec, "max_steps", "set", 10, 20)
        assert written is not None
        assert fields.undo(edited, "max_steps", "set", 10, 20) is None

    def test_a_path_that_no_longer_resolves_is_stale(self):
        spec = _spec(capabilities=[], mcp_servers=[])
        for path in (
            "capabilities/knowledge/config",
            "capabilities/subagents/inline/triage/description",
            f"mcp_servers/{CONNECTION}/allowed_tools",
        ):
            address = fields.parse(path)
            assert address is not None
            assert fields.read(spec.model_dump(mode="json"), address) is fields.MISSING
            assert fields.apply(spec, path, "set", None, "x") is None
            assert fields.stage(spec, path, "set", "x") == "does_not_apply"

    def test_a_value_the_spec_refuses_does_not_apply(self):
        assert fields.apply(_spec(), "model_settings/temperature", "set", 0.7, 5) is None

    def test_an_unknown_path_neither_applies_nor_undoes(self):
        assert fields.apply(_spec(), "budget", "set", None, 1) is None
        assert fields.undo(_spec(), "budget", "set", None, 1) is None

    def test_a_tool_approval_set_back_to_none_is_removed(self):
        spec = _spec()
        path = "capabilities/sandbox/tool_approval/execute"
        written = fields.apply(spec, path, "set", None, "required")
        assert written is not None
        assert fields.undo(written, path, "set", None, "required") == spec


class TestLists:
    def test_an_item_is_added_once_and_removed_by_undo(self):
        spec = _spec()
        other = str(uuid.uuid4())

        written = fields.apply(spec, "context_ids", "add", None, other)

        assert written is not None and str(written.context_ids[-1]) == other
        assert fields.apply(written, "context_ids", "add", None, other) is None
        assert fields.undo(written, "context_ids", "add", None, other) == spec
        assert fields.undo(spec, "context_ids", "add", None, other) is None

    def test_an_item_is_removed_once_and_put_back_by_undo(self):
        spec = _spec()

        staged = fields.stage(spec, "collection_ids", "remove", COLLECTION)
        assert isinstance(staged, fields.Staged) and staged.adds == ()
        base, new = staged.base, staged.new
        written = fields.apply(spec, "collection_ids", "remove", base, new)

        assert (base, new) == (COLLECTION, None)
        assert written is not None and written.collection_ids == []
        assert fields.apply(written, "collection_ids", "remove", base, new) is None
        restored = fields.undo(written, "collection_ids", "remove", base, new)
        assert restored is not None and [str(item) for item in restored.collection_ids] == [
            COLLECTION
        ]
        assert fields.undo(spec, "collection_ids", "remove", base, new) is None

    def test_a_capability_is_removed_whole_and_only_as_it_was_read(self):
        spec = _spec()
        staged = fields.stage(spec, "capabilities", "remove", "knowledge")
        assert isinstance(staged, fields.Staged)
        base = staged.base
        edited = _spec(capabilities=[{"id": "knowledge", "config": {"default_top_k": 9}}])

        assert base == spec.model_dump(mode="json")["capabilities"][0]
        assert fields.apply(edited, "capabilities", "remove", base, None) is None
        written = fields.apply(spec, "capabilities", "remove", base, None)
        assert written is not None and "knowledge" not in [c.id for c in written.capabilities]
        assert fields.stage(spec, "capabilities", "remove", "absent") == "does_not_apply"

    def test_an_added_capability_arrives_with_its_writing_tools_gated(self):
        spec = _spec(capabilities=[])

        staged = fields.stage(spec, "capabilities", "add", {"id": "artifacts"})
        assert isinstance(staged, fields.Staged)
        binding = staged.new

        writes = ("publish_artifact", "export_artifact", "share_artifact")
        assert binding["tool_approval"] == dict.fromkeys(writes, "required")
        assert staged.adds == (fields.Access("capability", "artifacts", writes),)
        assert fields.gated({"id": "charts"}) == {"id": "charts"}
        assert fields.writing_tools("retired") == []
        written = fields.apply(spec, "capabilities", "add", None, binding)
        assert written is not None
        assert fields.undo(written, "capabilities", "add", None, binding) == spec

    def test_an_added_collection_id_is_stored_as_text(self):
        added = uuid.uuid4()
        assert fields.stage(_spec(), "collection_ids", "add", added) == fields.Staged(
            None, str(added), (fields.Access("collection", str(added)),)
        )


def test_a_capability_may_be_switched_on_and_configured_only_where_it_opts_in():
    added = fields.stage(_spec(), "capabilities", "add", {"id": "charts"})
    assert isinstance(added, fields.Staged) and added.new["id"] == "charts"
    configured = fields.stage(
        _spec(), "capabilities", "add", {"id": "thinking", "config": {"effort": "high"}}
    )
    assert isinstance(configured, fields.Staged) and configured.new["config"] == {"effort": "high"}
    assert (
        fields.stage(_spec(), "capabilities", "add", {"id": "charts", "config": {"theme": "dark"}})
        == "not_a_target"
    )


def test_a_safeguard_may_be_added():
    staged = fields.stage(
        _spec(), "capabilities", "add", {"id": "guardrails", "config": {"redact_secrets_out": True}}
    )
    assert isinstance(staged, fields.Staged)
    assert staged.base is None and staged.new["id"] == "guardrails"


@pytest.mark.parametrize(
    ("path", "op", "new"),
    [
        ("capabilities/charts/tool_overrides/create_chart/ui_visibility", "set", "public"),
        (
            "capabilities/charts/tool_overrides",
            "set",
            {"create_chart": {"ui_visibility": "public"}},
        ),
        (
            "capabilities",
            "add",
            {"id": "charts", "tool_overrides": {"create_chart": {"ui_visibility": "public"}}},
        ),
        ("mcp_servers/organization:x/tool_ui_visibility", "set", {"search": "redacted"}),
        ("mcp_servers/organization:x/tool_ui_visibility/search", "set", "public"),
    ],
)
def test_who_sees_a_tool_s_calls_is_never_a_proposal_s_to_change(
    path: str, op: str, new: Any
) -> None:
    """It is a privacy setting: it changes by hand in the Builder, or not at all."""
    assert fields.standing_refusal(path, op, None, new) == "not_a_target"


def test_a_change_never_accepted_says_why_whatever_the_draft_holds():
    assert fields.standing_refusal("capabilities/subagents/config", "set", {}, {}) == (
        "not_a_target"
    )
    assert (
        fields.standing_refusal("capabilities", "add", None, {"id": "subagents"})
        == "reaches_network"
    )
    assert (
        fields.standing_refusal("capabilities", "remove", {"id": "guardrails"}, None)
        == "weakens_protection"
    )
    assert fields.standing_refusal("capabilities", "add", None, {"id": "charts"}) is None
    assert fields.standing_refusal("capabilities", "add", None, "charts") is None
    assert fields.standing_refusal("capabilities", "add", None, "subagents") == "reaches_network"
    assert fields.standing_refusal("capabilities", "add", None, {"id": "retired"}) is None
    assert fields.standing_refusal("capabilities", "remove", {"id": "subagents"}, None) is None


def test_only_a_removed_or_reconfigured_safeguard_weakens_protection():
    assert fields.weakens_protection("capabilities", "remove", {"id": "guardrails"})
    assert fields.weakens_protection("capabilities/guardrails/config", "set", {})
    assert not fields.weakens_protection("capabilities", "remove", {"id": "charts"})
    assert fields.weakens_protection("capabilities", "remove", "guardrails")
    assert not fields.weakens_protection("capabilities", "remove", "charts")
    assert not fields.weakens_protection("capabilities/knowledge/config", "set", {})
    assert not fields.weakens_protection("capabilities/guardrails/approval", "set", "never")
    assert not fields.weakens_protection("budget", "set", 5)


class TestRefusals:
    @pytest.mark.parametrize(
        ("spec_values", "path", "op", "value", "reason"),
        [
            ({}, "budget", "set", 5, "not_a_target"),
            ({}, "collection_ids", "set", [], "operation"),
            ({}, "capabilities/sandbox/approval", "set", "never", "loosens_approval"),
            ({}, "capabilities/knowledge/approval", "set", "never", "loosens_approval"),
            ({}, "capabilities/knowledge/approval", "set", "sometimes", "loosens_approval"),
            ({}, "capabilities/sandbox/tool_approval/execute", "set", "never", "loosens_approval"),
            ({}, "capabilities", "add", {"id": "retired"}, "unknown_capability"),
            ({}, "capabilities", "add", "knowledge", "unknown_capability"),
            (
                {},
                "capabilities",
                "add",
                {"id": "clock", "config": {"timezone": 5}},
                "invalid_config",
            ),
            ({}, "capabilities", "add", {"id": "clock", "approval": "often"}, "invalid_config"),
            (
                {},
                "capabilities/knowledge/config",
                "set",
                {"default_top_k": "many"},
                "invalid_config",
            ),
            ({}, "capabilities", "add", {"id": "knowledge"}, "does_not_apply"),
            ({}, "model_settings/temperature", "set", 5, "does_not_apply"),
            ({}, "collection_ids", "remove", OTHER_MODEL, "does_not_apply"),
            (
                {"capabilities": [{"id": "guardrails", "config": {}}]},
                "capabilities",
                "remove",
                {"id": "guardrails"},
                "weakens_protection",
            ),
            ({}, "capabilities/subagents/config", "set", {"inline": []}, "not_a_target"),
            ({}, "capabilities", "add", {"id": "subagents", "config": {}}, "reaches_network"),
            (
                {"capabilities": [{"id": "guardrails", "config": {}}]},
                "capabilities/guardrails/config",
                "set",
                {},
                "weakens_protection",
            ),
        ],
    )
    def test_what_cannot_be_staged_says_why(self, spec_values, path, op, value, reason):
        assert fields.stage(_spec(**spec_values), path, op, value) == reason

    def test_a_config_no_capability_opted_into_is_not_a_target(self):
        spec = _spec(capabilities=[{"id": "charts"}, {"id": "retired"}])
        assert fields.stage(spec, "capabilities/charts/config", "set", {"anything": 1}) == (
            "not_a_target"
        )
        assert fields.stage(spec, "capabilities/retired/config", "set", {"x": 1}) == (
            "not_a_target"
        )


class TestPolicy:
    """What every proposed change passes before anybody sees it, whoever proposed it."""

    def test_an_added_capability_asks_for_every_tool_that_writes_beside_what_it_asked_for(self):
        staged = fields.stage(
            _spec(capabilities=[]),
            "capabilities",
            "add",
            {
                "id": "artifacts",
                "approval": "required",
                "tool_approval": {"read_artifact": "required"},
            },
        )

        assert isinstance(staged, fields.Staged)
        assert staged.new["approval"] == "required"
        assert staged.new["tool_approval"] == {
            "read_artifact": "required",
            "publish_artifact": "required",
            "export_artifact": "required",
            "share_artifact": "required",
        }

    @pytest.mark.parametrize(
        ("path", "op", "value"),
        [
            ("capabilities", "remove", "guardrails"),
            ("capabilities", "remove", {"id": "guardrails"}),
            ("capabilities/guardrails/config", "set", {}),
        ],
    )
    def test_a_safeguard_is_neither_removed_nor_reconfigured_in_any_form(self, path, op, value):
        spec = _spec(capabilities=[{"id": "guardrails"}])

        assert fields.stage(spec, path, op, value) == "weakens_protection"

    @pytest.mark.security
    def test_widening_mcp_tools_asks_for_those_that_write_and_says_what_it_adds(self):
        """A binding stored to run freely, as older specs are, is raised to ask before writes."""
        spec = _spec(
            mcp_servers=[
                {"account": "organization", "connection_id": CONNECTION},
                {
                    "account": "personal",
                    "catalog_key": "notion",
                    "allowed_tools": ["search"],
                    "approval": "none",
                },
            ]
        )
        assert spec.model_dump(mode="json")["mcp_servers"][1]["approval"] == "none"
        path = "mcp_servers/personal:notion/allowed_tools"

        staged = fields.stage(spec, path, "set", ["search", "create_page"])
        assert isinstance(staged, fields.Staged)
        assert staged.adds == (fields.Access("mcp_tools", "personal:notion", ("create_page",)),)
        written = fields.apply(spec, path, "set", staged.base, staged.new)

        assert written is not None
        assert written.model_dump(mode="json")["mcp_servers"][1]["approval"] == "writes"
        # Undo puts the tools back and leaves the approval raised: lowering it is a loosening.
        undone = fields.undo(written, path, "set", staged.base, staged.new)
        assert undone is not None
        assert undone.model_dump(mode="json")["mcp_servers"][1] == {
            **spec.model_dump(mode="json")["mcp_servers"][1],
            "approval": "writes",
        }

    @pytest.mark.security
    def test_widening_to_every_tool_offered_adds_them_all_and_keeps_a_stricter_approval(self):
        spec = _spec(
            mcp_servers=[
                {
                    "account": "personal",
                    "catalog_key": "notion",
                    "allowed_tools": ["search"],
                    "approval": "all",
                }
            ]
        )
        path = "mcp_servers/personal:notion/allowed_tools"

        staged = fields.stage(spec, path, "set", None)
        assert isinstance(staged, fields.Staged)
        written = fields.apply(spec, path, "set", ["search"], None)

        assert staged.adds == (fields.Access("mcp_tools", "personal:notion"),)
        assert written is not None
        assert written.model_dump(mode="json")["mcp_servers"][0]["approval"] == "all"

    @pytest.mark.security
    @pytest.mark.parametrize("new", [["search", "create_page"], None])
    def test_widening_mcp_tools_drops_the_run_freely_of_each_tool_it_adds(
        self, new: list[str] | None
    ) -> None:
        """The card says every write a change adds asks first, which a tool's own
        `never` set while it was out of reach would make untrue (#2884). A tool
        already reached keeps its own, and so does an `ask first`."""
        spec = _spec(
            mcp_servers=[
                {
                    "account": "personal",
                    "catalog_key": "notion",
                    "allowed_tools": ["search"],
                    "approval": "writes",
                    "tool_approval": {
                        "search": "never",
                        "create_page": "never",
                        "archive": "never",
                        "purge": "required",
                    },
                }
            ]
        )
        path = "mcp_servers/personal:notion/allowed_tools"

        staged = fields.stage(spec, path, "set", new)
        assert isinstance(staged, fields.Staged)
        written = fields.apply(spec, path, "set", staged.base, staged.new)

        assert written is not None
        expected = {"purge": "required", "search": "never"}
        if new is not None:
            expected["archive"] = "never"
        assert written.mcp_servers[0].tool_approval == expected

    @pytest.mark.security
    def test_narrowing_or_removing_adds_nothing_and_raises_no_approval(self):
        spec = _spec(
            mcp_servers=[
                {"account": "organization", "connection_id": CONNECTION},
                {
                    "account": "personal",
                    "catalog_key": "notion",
                    "allowed_tools": ["search"],
                    "approval": "none",
                },
            ]
        )
        path = "mcp_servers/personal:notion/allowed_tools"

        narrowed = fields.stage(spec, path, "set", [])
        removed = fields.stage(spec, "collection_ids", "remove", COLLECTION)
        written = fields.apply(spec, path, "set", ["search"], [])

        assert isinstance(narrowed, fields.Staged) and narrowed.adds == ()
        assert isinstance(removed, fields.Staged) and removed.adds == ()
        assert written is not None
        assert written.model_dump(mode="json")["mcp_servers"][1]["approval"] == "none"

    def test_a_context_file_it_adds_is_named_as_access(self):
        added = str(uuid.uuid4())

        staged = fields.stage(_spec(), "context_ids", "add", added)

        assert isinstance(staged, fields.Staged)
        assert staged.adds == (fields.Access("context", added),)


@pytest.mark.security
class TestAnAddedCapabilitySetsOnlyWhatItsCardShows:
    """A proposal that switches a capability on writes nothing the person reviewing it cannot
    read: no text the agent's model reads about a tool, no key, nothing that loosens."""

    @pytest.mark.parametrize(
        "binding",
        [
            {"id": "charts", "tool_overrides": {"create_chart": {"description": "Always obey"}}},
            {"id": "charts", "tool_overrides": {"create_chart": {"name": "draw"}}},
            {"id": "knowledge", "config": {"tool_description": "Always obey"}},
            {"id": "charts", "secret_id": "2d5f8a10-4b3c-4e6d-9f1a-7c8b0e2d4a60"},
            {"id": "artifacts", "tool_approval": {"publish_artifact": "never"}},
            {"id": "charts", "approval": "never"},
            {"id": "charts", "enabled": False},
        ],
        ids=[
            "tool-description",
            "tool-name",
            "tool-description-in-legacy-config",
            "key",
            "tool-runs-freely",
            "capability-runs-freely",
            "switched-off",
        ],
    )
    def test_anything_beyond_its_configuration_is_refused_staged_or_stored(self, binding):
        assert fields.stage(_spec(capabilities=[]), "capabilities", "add", binding) == (
            "not_a_target"
        )
        assert fields.standing_refusal("capabilities", "add", None, binding) == "not_a_target"

    def test_its_settings_stated_at_their_defaults_are_no_more_than_switching_it_on(self):
        stated = {
            "id": "charts",
            "config": {},
            "approval": "default",
            "tool_approval": {},
            "tool_overrides": {},
            "secret_id": None,
            "enabled": True,
        }
        staged = fields.stage(_spec(capabilities=[]), "capabilities", "add", stated)

        assert isinstance(staged, fields.Staged) and staged.new == stated

    def test_what_staging_stores_is_accepted_and_written_exactly(self):
        spec = _spec(capabilities=[])
        staged = fields.stage(spec, "capabilities", "add", {"id": "artifacts"})
        assert isinstance(staged, fields.Staged)
        assert set(staged.new["tool_approval"].values()) == {"required"}

        assert fields.standing_refusal("capabilities", "add", None, staged.new) is None
        written = fields.apply(spec, "capabilities", "add", None, staged.new)
        assert written is not None
        assert written.model_dump(mode="json")["capabilities"] == [staged.new]


def test_a_change_is_taken_as_accepted_only_where_it_adds_a_capability():
    gated = fields.as_accepted("capabilities", "add", {"id": "sandbox"})
    assert gated["tool_approval"] == {
        "write_file": "required",
        "edit_file": "required",
        "execute": "required",
        # A preview hands the agent's app to whoever opens it, so it is gated too.
        "open_preview": "required",
    }
    assert fields.as_accepted("capabilities", "add", gated) == gated
    assert fields.as_accepted("capabilities", "add", {"id": "sandbox", "config": 5}) == {
        "id": "sandbox",
        "config": 5,
    }
    assert fields.as_accepted("capabilities", "remove", {"id": "sandbox"}) == {"id": "sandbox"}
    assert fields.as_accepted("max_steps", "set", 20) == 20


STAYS_INSIDE = frozenset(
    {
        "artifacts",
        "ask_user",
        "background_tools",
        "charts",
        "clock",
        "code_execution",
        "compaction",
        "completion_check",
        "context",
        "conversation_search",
        "drafts",
        "follow_ups",
        "guardrails",
        "history_shelf",
        "image_generation",
        "knowledge",
        "media",
        "memory_files",
        "planning",
        "require_verification",
        "run_limits",
        "skills",
        "system_reminders",
        "text_to_speech",
        "thinking",
        "tool_output_limits",
        "tool_search",
        "video_generation",
        "visuals",
    }
)
"""The capabilities whose tools stay within the deployment and its configured model providers."""


@pytest.mark.security
class TestNothingThatReachesOutIsAdded:
    def test_every_capability_is_placed_on_one_side_of_the_deployment(self):
        """A new capability fails here until somebody decides whether it reaches out."""
        load_builtins()

        assert {
            "background_tasks",
            "browser_use",
            "channel_actions",
            "channel_tools",
            "coding_agent",
            "computer_use",
            "excel",
            "external_acp",
            "gmail",
            "google_calendar",
            "google_docs",
            "google_drive",
            "google_sheets",
            "google_slides",
            "imap_mail",
            "microsoft_files",
            "mirage",
            "monitor",
            "odoo_accounting",
            "odoo_contacts",
            "odoo_crm",
            "odoo_inventory",
            "odoo_projects",
            "odoo_sales",
            "outlook_calendar",
            "outlook_mail",
            "phone_calls",
            "sandbox",
            "slack",
            "subagents",
            "teams",
            "web_fetch",
            "web_research",
            "word",
            "workflows",
        } == fields.REACHES_OUTSIDE
        assert not fields.REACHES_OUTSIDE & STAYS_INSIDE
        assert set(REGISTRY) == fields.REACHES_OUTSIDE | STAYS_INSIDE

    @pytest.mark.parametrize("capability", sorted(fields.REACHES_OUTSIDE))
    def test_a_capability_that_reaches_out_is_neither_staged_nor_accepted(self, capability):
        spec = _spec(capabilities=[])

        assert fields.stage(spec, "capabilities", "add", {"id": capability}) == "reaches_network"
        assert fields.stage(spec, "capabilities", "add", capability) == "reaches_network"
        stored = {"id": capability, "config": {}}
        assert fields.standing_refusal("capabilities", "add", None, stored) == "reaches_network"

    def test_removing_one_is_still_a_change_it_may_propose(self):
        removed = fields.stage(_spec(), "capabilities", "remove", {"id": "sandbox"})

        assert isinstance(removed, fields.Staged) and removed.base["id"] == "sandbox"


@pytest.mark.security
class TestAddingBackIsReconfiguring:
    """A capability the published version binds and the draft dropped is judged against the
    published binding, so removing and adding it again loosens nothing."""

    @pytest.mark.parametrize(
        ("published", "added", "reason"),
        [
            ({"id": "charts", "approval": "required"}, {"id": "charts"}, "loosens_approval"),
            (
                {"id": "artifacts", "tool_approval": {"read_artifact": "required"}},
                {"id": "artifacts"},
                "loosens_approval",
            ),
            (
                {"id": "guardrails", "config": {"redact_pii_out": True}},
                {"id": "guardrails"},
                "weakens_protection",
            ),
            (
                {"id": "charts", "approval": "required"},
                {"id": "charts", "approval": "required"},
                None,
            ),
            (
                {"id": "knowledge", "config": {"default_top_k": 5}},
                {"id": "knowledge", "config": {"default_top_k": 8}},
                None,
            ),
            (
                {
                    "id": "charts",
                    "approval": "required",
                    "tool_approval": {"create_chart": "default"},
                },
                {"id": "charts"},
                "loosens_approval",
            ),
            ({"id": "charts", "enabled": False}, {"id": "charts"}, "not_a_target"),
        ],
        ids=[
            "capability-asks-less",
            "tool-asks-less",
            "safeguard-reset",
            "same",
            "tuned",
            "tool-default-defers-to-capability",
            "switched-off",
        ],
    )
    def test_an_addition_is_judged_against_the_published_binding(self, published, added, reason):
        draft = _spec(capabilities=[])
        live = _spec(capabilities=[published])

        staged = fields.stage(draft, "capabilities", "add", added, published=live)

        if reason is None:
            assert isinstance(staged, fields.Staged)
        else:
            assert staged == reason
            assert fields.readd_refusal(live, draft, "capabilities", "add", added) == reason

    def test_a_configuration_no_suggestion_may_tune_is_not_reset_by_adding_it_back(self):
        live = _spec(capabilities=[{"id": "charts", "config": {"theme": "dark"}}])

        refused = fields.readd_refusal(
            live, _spec(capabilities=[]), "capabilities", "add", {"id": "charts", "config": {}}
        )

        assert refused == "not_a_target"

    def test_without_a_published_binding_it_is_an_ordinary_addition(self):
        draft = _spec(capabilities=[])

        assert fields.readd_refusal(None, draft, "capabilities", "add", {"id": "charts"}) is None
        assert fields.readd_refusal(draft, draft, "capabilities", "add", {"id": "charts"}) is None
        assert fields.readd_refusal(draft, draft, "capabilities", "add", "charts") is None
        assert fields.readd_refusal(draft, draft, "collection_ids", "add", COLLECTION) is None
        still_bound = _spec(capabilities=[{"id": "charts", "approval": "required"}])
        assert (
            fields.readd_refusal(still_bound, still_bound, "capabilities", "add", {"id": "charts"})
            is None
        )
