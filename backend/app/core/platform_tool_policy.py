"""Approval defaults for this deployment's own MCP tools, independent of transports.

These are tool identities, not remote annotations or permissions. Every operation
still checks the caller's live authorization before changing a resource.
"""

from collections.abc import Mapping

UNGATED: frozenset[str] = frozenset(
    {
        "set_my_language",
        "set_my_preferences",
        "set_my_console_experience",
    }
)
"""Self-only console preferences; no binding can make these wait."""

PERSONAL_READERS: frozenset[str] = frozenset(
    {
        "get_app",
        "get_column_fill",
        "get_my_agenda",
        "get_sharing",
        "get_table_import",
        "list_app_versions",
        "list_apps",
        "list_chat_apps",
        "list_groups",
        "list_my_chat_accounts",
        "list_pending_approvals",
        "inspect_project_csv",
        "list_project_files",
        "list_project_resources",
        "list_record_comments",
        "list_record_revisions",
        "read_calendar_view",
        "read_project_file",
    }
)
"""Reads of what the acting person may see and the room may not: their own day,
accounts and waiting calls, the files and linked resources of projects they belong
to, the comments on records in tables they may open and who changed those records
to what, who started a column's fill, what it cost and why it stopped, a calendar view with their own tasks and agent runs in its layers, the rows
an import of a project file refused, the apps they may open, whose
public links are bearer keys to them, with their versions and runs, the chat apps
they manage, the organization's groups with their budgets and terms, and who a
resource is shared with, which its other readers may not know. Offered only where they alone read the answer, never in
a room or a chat others read. The approval queue is the organization's for a decider
and their own calls' arguments for anyone else; a project's files are its members',
and a room's readers are not checked against them."""

ALWAYS_ASKS: frozenset[str] = frozenset(
    {
        "accept_improvement",
        "accept_skill_improvement",
        "add_document",
        "add_group_member",
        "add_skill_resource",
        "archive_agent",
        "archive_knowledge_base",
        "archive_mcp_connection",
        "archive_routine",
        "archive_skill",
        "archive_skill_fork",
        "archive_watch",
        "archive_app",
        "archive_virtual_table",
        "import_project_file_into_table",
        "import_project_files_into_knowledge_base",
        "import_project_csv_batch",
        "start_column_fill",
        # A record's older cells, or a sprint's every unfinished record, written over
        # what people hold now: shown to the person before each one.
        "restore_record_revision",
        "complete_sprint",
        "archive_workflow",
        "change_deployment",
        "change_member_role",
        "change_organization",
        "change_skill_version",
        "create_agent_environment",
        "create_app_public_link",
        "create_embedding_endpoint",
        "create_eval_suite",
        "create_knowledge_source",
        "create_model_profile",
        "create_routine",
        "create_watch",
        "deactivate_channel_bot",
        "decide_approval",
        "delete_routine",
        "delete_task",
        "delete_virtual_table_record",
        "delete_virtual_table_view",
        "delete_watch",
        "discard_agent_draft",
        "draft_knowledge_topic",
        "end_improvement",
        "end_skill_improvement",
        "import_virtual_table_records",
        "improve_again",
        "install_solution",
        "invite_member",
        "keep_resource",
        "propose_plan",
        "publish_agent",
        "publish_workflow",
        "remove_group_member",
        "remove_knowledge_document",
        "remove_knowledge_source",
        "repeat_task",
        # Restoring publishes again what archiving withdrew, and its channels and
        # public links answer again: the reverse of an always-asking archive.
        "restore_agent",
        "restore_app",
        "restore_workflow",
        "retry_skill_improvement_step",
        "return_skill_fork_to_main",
        "run_agent",
        "run_next_improvement_step",
        "run_next_skill_improvement_step",
        "run_promotion_gate",
        "run_routine_now",
        "run_workflow",
        "set_my_profile",
        "set_resource_visibility",
        "settle_inbox_case",
        "share_resource",
        "start_eval_run",
        "start_improvement",
        "start_skill_catch_up",
        "start_skill_improvement",
        "start_skill_update_check",
        "sync_knowledge_source",
        "test_agent_draft",
        "test_my_connection",
        "test_workflow_draft",
        "unshare_resource",
        "update_agent_environment",
        "update_context_file",
        "update_eval_suite",
        "update_knowledge_source",
        "update_model_profile",
        "update_proactivity_settings",
        "update_project",
        "update_routine",
        "update_skill",
        "update_virtual_table_schema",
        "update_watch",
        "use_attempt",
        "write_project_file",
        "write_current_project_file",
        "transfer_project_file",
    }
)
"""Each call needs personal approval. Explicit full web chat consent qualifies.

Except where a binding names a tool in :data:`WAIVABLE` `never`, in a conversation
with the person the agent runs for.
"""

WAIVABLE: frozenset[str] = frozenset(
    {
        # Their own automations, tests and settings: seen and undone in the console.
        "create_routine",
        "update_routine",
        "run_routine_now",
        "repeat_task",
        "create_watch",
        "update_watch",
        "test_agent_draft",
        "test_workflow_draft",
        "test_my_connection",
        "set_my_profile",
        "settle_inbox_case",
        # Work on shared things the person may already change, each reversible.
        "run_agent",
        "update_project",
        "write_project_file",
        "write_current_project_file",
        "transfer_project_file",
        "import_virtual_table_records",
        "import_project_file_into_table",
        "add_document",
        "sync_knowledge_source",
        # Changes the instructions should still confirm in chat unless clearly asked.
        "update_skill",
        "update_context_file",
        "delete_routine",
        "delete_watch",
        "run_workflow",
    }
)
"""Always-asking tools a binding's `never` releases, and only in a conversation with
the person the agent runs for (#3959).

The person is there to see each call and undo it. A routine, a trigger, a workflow
step, a group chat and a delegate keep asking, as does every tool not listed here:
publishing, sharing, visibility, roles, the organization, evaluation and improvement.
"""

WAIVED_FOR_OWN: frozenset[str] = frozenset({"delete_routine"})
"""Waivable only for the person's own row; anyone else's still asks.

A watch needs no check: `delete_watch` reaches only the caller's own.
"""

DEFAULT_APPROVAL_FREE: frozenset[str] = frozenset(
    {
        "add_dataset_case",
        "add_virtual_table_record",
        "answer_agent_questions",
        "comment_on_record",
        "create_agent_draft",
        "create_context_file",
        "create_conversation",
        "create_dataset",
        "create_knowledge_base",
        "create_project",
        "create_skill",
        "create_task",
        "copy_task",
        "create_virtual_table",
        "create_workflow_draft",
        "ensure_task_board",
        "prepare_solution",
        "publish_inbox_finding",
        "prepare_workflow_draft",
        "report_run_outcome",
        "update_agent_draft",
        "update_task",
        "update_virtual_table_record",
        "update_workflow_draft",
        "upsert_virtual_table_record",
        "create_virtual_table_view",
        "update_virtual_table_view",
        "restore_virtual_table",
        "set_default_virtual_table_view",
        "stop_column_fill",
        "keep_filled_cell",
        "stop_table_import",
        "link_project_resources",
        "unlink_project_resource",
        "set_agent_budget",
        "create_group",
    }
)
"""Authorized draft/record writes run by default; explicit required/all policies still ask."""

FREE_ONLY_WITH_THE_PERSON: frozenset[str] = frozenset({"report_run_outcome"})
"""Default approval-free only in a conversation with the person the agent runs for.

What these write becomes evaluation evidence, so anywhere else - a project chat, a
chat shared to edit, a routine - each call asks, past any binding's `never`: text a
collaborator planted must not label runs good or bad under the person's name (#3959).
"""

CONDITIONAL_EXECUTION: frozenset[str] = frozenset(
    {
        "create_task",
        "copy_task",
        "update_task",
        "add_virtual_table_record",
        "update_virtual_table_record",
        "upsert_virtual_table_record",
    }
)
"""Default-free writes that still ask when they may schedule fresh agent work."""


_IRREVERSIBLE = ("delete_", "discard_", "end_", "publish_")


def confirms_with_its_person(name: str) -> bool:
    """Whether a client should confirm this call with its person before making it.

    Every call that always asks inside AgenticOS, every write that asks when it may
    start agent work - an annotation cannot depend on the arguments - and every
    delete, discard, end or publish. A client outside AgenticOS has no approval gate
    of ours, so the platform server marks these `destructiveHint` for it to ask on.
    """
    return name in ALWAYS_ASKS or name in CONDITIONAL_EXECUTION or name.startswith(_IRREVERSIBLE)


_PLAN_ASKS_AGAIN_PREFIXES = (*_IRREVERSIBLE, "remove_")

PLAN_ASKS_AGAIN: frozenset[str] = frozenset(
    {
        # Who may reach what: a plan card names a step, not its subject and grant.
        "add_group_member",
        "share_resource",
        "unshare_resource",
        "change_deployment",
        "change_member_role",
        "change_organization",
        "create_app_public_link",
        "create_embedding_endpoint",
        "create_model_profile",
        "decide_approval",
        "install_solution",
        "invite_member",
        "propose_plan",
        "restore_agent",
        "restore_app",
        "restore_workflow",
        "run_agent",
        "set_resource_visibility",
        # One paid agent run per cell, priced by an estimate the plan card does not show.
        "start_column_fill",
    }
)
"""Writes one approved plan never covers: authority, exposure, credentials and spend."""


_PLAN_SPEND_ARGUMENTS: dict[str, frozenset[str]] = {
    "update_routine": frozenset({"monthly_budget_usd", "clear_budget"}),
}
"""Arguments that change a live budget at once, by the tool taking them: a step
passing one asks again, as spend is never a plan's to approve (Codex on #3959)."""


def plan_may_cover(name: str, arguments: Mapping[str, object] | None = None) -> bool:
    """Whether a person's approval of a plan may stand in for their click on this tool (#3904).

    A plan approval covers a listed platform write called with exactly the
    arguments the plan showed. What cannot be undone - a delete, discard, end,
    publish or removal - what changes who holds authority or what is exposed,
    and a step that changes a live budget ask again, and the plan card says so
    before the person approves it.
    """
    if name in PLAN_ASKS_AGAIN or name.startswith(_PLAN_ASKS_AGAIN_PREFIXES):
        return False
    given = arguments or {}
    return not any(
        given.get(key) not in (None, False) for key in _PLAN_SPEND_ARGUMENTS.get(name, ())
    )
