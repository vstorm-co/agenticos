"""Housekeeping operations: what could be put away, and putting it away on request.

Every write here is in `ALWAYS_ASKS`, so each call waits for its person's answer
on its own card, standing consent or not. Nothing here deletes: a delete
suggestion is answered with where the console does it. Pausing a routine or an
eval suite, and a routine's cadence, stay with `update_routine` and
`update_eval_suite`.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastmcp.exceptions import ToolError
from pydantic import Field, JsonValue, TypeAdapter

from app.schemas.housekeeping import HousekeepingResourceType, KeepDuration, KeepReason
from app.services.housekeeping.digest import TYPE_PATHS
from app.services.platform_mcp._api import PlatformApi

type Operation = tuple[str, Callable[..., Awaitable[dict[str, JsonValue]]], bool]
_OBJECT = TypeAdapter(dict[str, JsonValue])
_ITEMS = TypeAdapter(list[dict[str, JsonValue]])
Limit = Annotated[int, Field(ge=1, le=50)]
Skip = Annotated[int, Field(ge=0)]

REASONS: dict[str, str] = {
    "no_real_run": "Nobody has run it since params.since; Builder tests and evals do not count.",
    "output_unread": "Nobody reads what it produces.",
    "paused_long": "It has been paused a long time.",
    "fires_more_than_read": "It runs more often than its results are read.",
    "same_answer": "Its last runs all gave the same answer.",
    "not_searched": "Nobody searches it, while its scheduled syncs keep running.",
    "synced_more_than_searched": "It syncs more often than it is searched.",
    "syncs_change_nothing": "Most of its syncs change nothing.",
    "not_loaded": "No run has loaded it since params.since, and no agent that binds it ran.",
    "fork_unused": "No run was served this fork, and no agent reads it.",
    "not_called": "No agent has called its tools since params.since, and no agent that binds it ran.",
    "no_message": "Nobody has messaged it since params.since.",
    "archived_long": "It has been archived a long time.",
    "deactivated_long": "It has been switched off a long time.",
    "never_published": "It was created and never published.",
    "no_run": "It has not run for a long time.",
    "personal_not_called": "No agent has called this person's own connection since params.since.",
    "schedule_unchanged": "Its scheduled runs nearly all check an agent that has not changed.",
    "model_never_used": "No agent has used this model profile since it was created.",
    "expensive_model": "A cheaper model the organization can run would answer its runs.",
    "archived_bindings": "It still binds archived resources, listed in params.bindings.",
    "never_used": "Nobody has used this key since it was issued.",
    "unused": "Nobody has used this key for a long time.",
    "unreferenced": "Nothing refers to this secret.",
}
"""What each finding's `reason_key` means, for a reader with only the tool's answer."""

DELETE_RULES = frozenset(
    {
        "archived_long",
        "no_history",
        "workflow_no_history",
        "model_profile_no_history",
        "secret_unreferenced",
    }
)
"""Rules that suggest deleting, which only the console does."""

KEEP_ONLY_RULES = frozenset({"api_key_unused"})
"""Rules whose answer is a change made in the console: a revoked key."""

MODEL_SWITCH_ACTIONS = ("update_agent_draft", "keep_resource")
"""What a costly-model suggestion offers: the cheaper model in the agent's draft, or Keep."""

MODEL_TO_ADD_ACTIONS = ("create_model_profile", *MODEL_SWITCH_ACTIONS)
"""The same, when the cheaper model is one of the provider's no profile names yet."""

UNBIND_ACTIONS = ("update_agent_draft", "keep_resource")
"""What an agent bound to archived resources offers: a draft without them, or Keep."""

ACTIONS: dict[str, tuple[str, ...]] = {
    "agent": ("archive_agent", "keep_resource"),
    "workflow": ("archive_workflow", "keep_resource"),
    "routine": ("update_routine", "archive_routine", "keep_resource"),
    "watch": ("update_watch", "archive_watch", "keep_resource"),
    "knowledge_base": ("archive_knowledge_base", "keep_resource"),
    "skill": ("archive_skill", "keep_resource"),
    "skill_fork": ("archive_skill_fork", "keep_resource"),
    "mcp_connection": ("archive_mcp_connection", "keep_resource"),
    "channel_bot": ("deactivate_channel_bot", "keep_resource"),
    "api_key": ("keep_resource",),
    "secret": ("keep_resource",),
    "eval_suite": ("update_eval_suite", "keep_resource"),
    "model_profile": ("keep_resource",),
}
"""The tools that act on a suggestion of each resource type."""


def _suggestion(finding: dict[str, JsonValue]) -> dict[str, JsonValue]:
    resource_type = str(finding["resource_type"])
    rule = str(finding["rule"])
    reason_key = str(finding["reason_key"])
    params = finding["params"]
    deletes = rule in DELETE_RULES
    actions: list[JsonValue] = []
    if rule in KEEP_ONLY_RULES:
        actions.append("keep_resource")
    elif rule == "agent_archived_bindings":
        actions.extend(UNBIND_ACTIONS)
    elif rule == "agent_expensive_model":
        to_add = isinstance(params, dict) and params.get("cheaper_model") is not None
        actions.extend(MODEL_TO_ADD_ACTIONS if to_add else MODEL_SWITCH_ACTIONS)
    elif not deletes:
        actions.extend(ACTIONS.get(resource_type, ()))
    if isinstance(params, dict) and params.get("is_default") is True:
        # The organization's default knowledge base cannot be archived.
        actions = [action for action in actions if action != "archive_knowledge_base"]
    if (
        not deletes
        and isinstance(params, dict)
        and (params.get("source_id") or params.get("source_ids"))
    ):
        actions.insert(0, "update_knowledge_source")
    suggestion: dict[str, JsonValue] = {
        "id": finding["id"],
        "resource_type": resource_type,
        "resource_id": finding["resource_id"],
        "parent_id": finding.get("parent_id"),
        "name": finding["resource_name"],
        "rule": rule,
        "reason": REASONS.get(reason_key, reason_key),
        "params": params,
        "estimated_monthly_usd": finding.get("estimated_monthly_usd"),
        "personal": finding["personal"],
        "since": finding["first_seen_at"],
        "snoozed_until": finding.get("snoozed_until"),
        "actions": actions,
        "link": TYPE_PATHS.get(resource_type),
    }
    if deletes:
        suggestion["delete_in_console"] = True
    return suggestion


def housekeeping_operations(api: PlatformApi) -> tuple[Operation, ...]:
    """Bind the housekeeping operations to the caller."""

    async def call(
        method: str,
        path: str,
        *,
        body: dict[str, JsonValue] | None = None,
        params: dict[str, str | int] | None = None,
    ) -> dict[str, JsonValue]:
        return _OBJECT.validate_python(await api.request(method, path, json=body, params=params))

    async def list_housekeeping_suggestions(
        resource_type: HousekeepingResourceType | None = None,
        limit: Limit = 10,
        skip: Skip = 0,
    ) -> dict[str, JsonValue]:
        """What could be cleaned up: unused or mismatched resources this person may act on.

        `by_type` counts every suggestion; `items` is one page, each with its
        `reason`, the numbers behind it in `params`, its estimated monthly saving
        when this person may see spending, the `actions` (tools) that act on it,
        and the console `link`. A suggestion with `delete_in_console` is only
        deleted there. Listing changes nothing. `enabled` false means the
        organization has housekeeping switched off, so nothing is suggested at all.
        """
        params: dict[str, str | int] = {"limit": limit, "skip": skip}
        if resource_type is not None:
            params["resource_type"] = resource_type
        summary = await call("GET", "/housekeeping/summary")
        page = await call("GET", "/housekeeping/findings", params=params)
        items = [_suggestion(item) for item in _ITEMS.validate_python(page["items"])]
        total = page["total"]
        answer: dict[str, JsonValue] = {
            "as_of": summary["as_of"],
            "money_visible": summary["money_visible"],
            "enabled": summary["enabled"],
            "by_type": summary["items"],
            "total": total,
            "items": list(items),
        }
        if isinstance(total, int) and skip + len(items) < total:
            answer["next_skip"] = skip + len(items)
        return answer

    async def archive_agent(agent_id: UUID) -> dict[str, JsonValue]:
        """Archive an agent nobody uses, on its person's request. Needs `agents:edit` on it.

        Its routines and watches are archived, its eval suites paused and its
        channel bindings and embeds turned off; the card lists them. Restoring
        brings back the agent alone.
        """
        return await call("POST", f"/agents/{agent_id}/archive")

    async def archive_routine(agent_id: UUID, routine_id: UUID) -> dict[str, JsonValue]:
        """Archive a routine that is no longer needed, on its person's request.

        Its provider webhook is unregistered; restored, it comes back paused. To
        stop it for a while, `update_routine` with `active` false instead. Needs
        to be its creator, or `agents:edit` on its agent.
        """
        return await call("POST", f"/agents/{agent_id}/triggers/{routine_id}/archive")

    async def archive_knowledge_base(kb_id: UUID) -> dict[str, JsonValue]:
        """Archive a knowledge base, on its person's request: syncs stop, nothing is deleted.

        Agents that bind it skip it until it is restored. Needs `collections:edit`
        on it.
        """
        return await call("POST", f"/kb/{kb_id}/archive")

    async def archive_skill(skill_id: UUID) -> dict[str, JsonValue]:
        """Archive a skill, on its person's request. Needs `skills:edit` on it.

        Agents that bind it skip it until it is restored.
        """
        return await call("POST", f"/skills/{skill_id}/archive")

    async def archive_mcp_connection(connection_id: UUID, personal: bool) -> dict[str, JsonValue]:
        """Archive an MCP connection, on its person's request: kept whole, used by nothing.

        `personal` is the suggestion's own flag: the person's connection, or the
        organization's server, which needs `mcp:manage`.
        """
        prefix = "/me/mcp-connections" if personal else "/mcp-connections"
        return await call("POST", f"{prefix}/{connection_id}/archive")

    async def archive_skill_fork(skill_id: UUID, fork_id: UUID) -> dict[str, JsonValue]:
        """Archive a skill's fork, on its person's request: it keeps its versions and takes no new ones.

        `skill_id` is the suggestion's `parent_id`. A fork an agent still reads is
        refused, naming the agents to move first. Needs `skills:edit` on the skill.
        """
        return await call("POST", f"/skills/{skill_id}/forks/{fork_id}/archive")

    async def deactivate_channel_bot(bot_id: UUID) -> dict[str, JsonValue]:
        """Switch off a channel bot nobody messages, on its person's request.

        It stops answering and keeps its settings and credential; it is switched
        back on in the console. Needs `channels:manage`.
        """
        return await call("POST", f"/channels/bots/{bot_id}/deactivate")

    async def archive_watch(watch_id: UUID) -> dict[str, JsonValue]:
        """Archive one of the person's own watches, on their request: switched off, history kept.

        Only its own person, deciding in person, may. To stop it for a while,
        `update_watch` with `active` false instead.
        """
        return await call("POST", f"/me/watches/{watch_id}/archive")

    async def archive_workflow(workflow_id: UUID) -> dict[str, JsonValue]:
        """Archive a workflow, on its person's request; its triggers pause.

        Needs `workflows:edit` on it.
        """
        return await call("POST", f"/workflows/{workflow_id}/archive")

    async def update_knowledge_source(
        kb_id: UUID,
        source_id: UUID,
        active: bool | None = None,
        schedule_minutes: Annotated[int, Field(ge=0)] | None = None,
    ) -> dict[str, JsonValue]:
        """Pause or resume a knowledge base's sync source, or change how often it syncs.

        `schedule_minutes` 0 syncs only by hand. Its name, settings and
        credential change only in the console. Needs `collections:edit` on the base.
        """
        body: dict[str, JsonValue] = {}
        if active is not None:
            body["is_active"] = active
        if schedule_minutes is not None:
            body["schedule_minutes"] = schedule_minutes
        if not body:
            raise ToolError("Pass active, schedule_minutes or both")
        return await call("PATCH", f"/kb/{kb_id}/sync-sources/{source_id}", body=body)

    async def keep_resource(
        resource_type: HousekeepingResourceType,
        resource_id: UUID,
        reason: KeepReason,
        duration: KeepDuration,
        note: Annotated[str, Field(max_length=500)] | None = None,
    ) -> dict[str, JsonValue]:
        """Record that a suggested resource is needed, for the whole organization.

        Its suggestions close until the keep expires (`3m`, `6m` or `never`).
        Needs edit access to the resource.
        """
        body: dict[str, JsonValue] = {
            "resource_type": resource_type,
            "resource_id": str(resource_id),
            "reason": reason,
            "duration": duration,
        }
        if note is not None:
            body["note"] = note
        return await call("POST", "/housekeeping/keeps", body=body)

    operations = (
        (list_housekeeping_suggestions, False),
        (archive_agent, True),
        (archive_routine, True),
        (archive_knowledge_base, True),
        (archive_skill, True),
        (archive_mcp_connection, True),
        (archive_workflow, True),
        (archive_skill_fork, True),
        (deactivate_channel_bot, True),
        (archive_watch, True),
        (update_knowledge_source, True),
        (keep_resource, True),
    )
    return tuple((function.__name__, function, writes) for function, writes in operations)
