"""One access review per routine: its sources and a setting for each tool.

A routine's sources and its approvals were overlapping models: the source
review's `follow_agent` / `restricted` mode, `action_mode`, the version-bound
`action_consents` and the per-tool `tool_settings` narrowing
(`0365_routine_tool_settings.py`). They become one review in
`agent_triggers.approved_sources` (`RoutineSourcePolicy`): mode `reviewed` or
`trust_agent`, a ceiling of sources, and `allow` / `ask` / `off` per tool
(`docs/design/routine-access.md`).

Every routine converts in place without granting unverifiable authority:

- `action_mode = agent`, or no mode under `follow_agent`, ran every tool as the
  agent allows without a permission check. It becomes `grandfathered`, which
  keeps exactly that until the creator next saves the review.
- `per_tool` keeps same-version consent keys as `ask`: their live instruction
  and intent fingerprints cannot be verified from the stored review alone.
  The creator must review them again before they can run without asking.
- `manual` keeps no `allow`.
- Delegates' effectful tools were free only under the agent's settings.
- A tool set to `off` or `ask` keeps that setting, on a review waiting for
  its creator too. A routine without a review, such as one whose creator left
  the organization, keeps its settings on a review waiting for its creator.
- `tool_settings` the previous version would have refused to read (an entry
  that is not an object, names no tool, or holds another value) leave the
  routine paused, waiting for its creator's review, with the readable `off` and
  `ask` settings kept, rather than runnable with fewer restrictions.

Reviews converted here carry no `intent_hash`, so a later prompt edit is not
detected until they are saved again. Parked runs' snapshots convert the same
way so they can resume. `organizations.routines_may_trust_agent` is new and off.

`downgrade()` restores the columns and keeps `ask` / `off` tool settings.
Grandfathered reviews return to `action_mode = agent`. Other reviews and their
parked snapshots return to `per_tool` without consents, so those routines ask.
"""

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0411_routine_access_review"
down_revision: str | None = "0401_oidc_vouch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNFINISHED = ("running", "awaiting_approval", "awaiting_answer")


def _key(entry: dict[str, Any]) -> dict[str, Any] | None:
    """A consent's or setting's tool, as the review keys it, or None if unreadable."""
    tool = entry.get("tool_id")
    if not isinstance(tool, str):
        return None
    if entry.get("kind") == "platform":
        return {"kind": "platform", "tool_id": tool}
    if isinstance(entry.get("capability_id"), str):
        return {"capability_id": entry["capability_id"], "tool_id": tool}
    if isinstance(entry.get("connection_id"), str):
        return {"connection_id": entry["connection_id"], "tool_id": tool}
    return None


def _reviewed(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    converted = {key: item for key, item in value.items() if key != "mode"}
    converted["mode"] = "reviewed"
    return converted


def _restrictions(settings: object) -> tuple[dict[str, dict[str, Any]], bool]:
    """The `ask` / `off` settings by tool, and whether every entry could be read.

    The previous version refused a routine whose `tool_settings` it could not
    read, so an unreadable entry is not skipped as though it said nothing.
    """
    if not isinstance(settings, list):
        return {}, False
    tools: dict[str, dict[str, Any]] = {}
    readable = True
    for setting in settings:
        key = _key(setting) if isinstance(setting, dict) else None
        if key is None or setting.get("setting") not in ("ask", "off"):
            readable = False
            continue
        tools[json.dumps(key, sort_keys=True)] = {**key, "setting": setting["setting"]}
    return tools, readable


def _pending(policy: dict[str, Any] | None, tools: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A review waiting for the creator, keeping the restrictions they chose."""
    pending: dict[str, Any] = {"pending_review": True, "unavailable_sources": []}
    if policy is not None:
        pending.update((key, item) for key, item in policy.items() if key not in ("mode", "tools"))
    if tools:
        pending["tools"] = [tools[name] for name in sorted(tools)]
    return pending


def _review(
    policy: dict[str, Any] | None,
    action_mode: str | None,
    consents: object,
    settings: object,
) -> dict[str, Any] | None:
    if policy is not None and not isinstance(policy, dict):
        return policy
    tools, readable = _restrictions(settings)
    if policy is None:
        return _pending(None, tools) if tools or not readable else None
    if policy.get("pending_review") is True:
        return _pending(policy, tools)
    if not readable:
        return _pending(None, tools)
    mode = action_mode or ("agent" if policy.get("mode") == "follow_agent" else "per_tool")
    review = _reviewed(policy)
    assert review is not None
    if isinstance(policy.get("approved_ceiling"), dict):
        review["approved_ceiling"] = _reviewed(policy["approved_ceiling"])
    if mode == "agent":
        review["grandfathered"] = True
        review["delegates"] = "allow"
    else:
        review["delegates"] = "ask"
    if mode == "per_tool" and isinstance(consents, list):
        for consent in consents:
            # An unreadable consent is dropped: it could only have released a tool.
            key = _key(consent) if isinstance(consent, dict) else None
            if key is None or consent.get("version_id") != policy.get("version_id"):
                continue
            # The old runtime checked actor, intent and instruction fingerprints
            # on every call. A matching version alone cannot preserve that authority.
            tools.setdefault(json.dumps(key, sort_keys=True), {**key, "setting": "ask"})
    review["tools"] = [tools[name] for name in sorted(tools)]
    return review


def _legacy(policy: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str]:
    """A review as the previous schema reads it, and the action mode it ran under."""
    if not isinstance(policy, dict):
        return policy, "per_tool"
    if policy.get("pending_review") is True:
        # Its tools return as `tool_settings`; once approved on the previous
        # version, the routine asks before what changes something.
        pending = {key: item for key, item in policy.items() if key != "tools"}
        return {**pending, "mode": "restricted"}, "per_tool"
    action_mode = "agent" if policy.get("grandfathered") else "per_tool"

    def sources(value: dict[str, Any]) -> dict[str, Any]:
        kept = {
            key: item
            for key, item in value.items()
            if key not in ("tools", "delegates", "intent_hash", "grandfathered", "platform")
        }
        kept["mcp_sources"] = {
            key: {
                name: field
                for name, field in account.items()
                if name not in ("account", "personal")
            }
            for key, account in (value.get("mcp_sources") or {}).items()
        }
        if isinstance(value.get("input_source"), dict):
            kept["input_source"] = {
                name: field
                for name, field in value["input_source"].items()
                if name not in ("account", "personal")
            }
        return kept

    ceiling = policy.get("approved_ceiling")
    legacy = sources(policy)
    if isinstance(ceiling, dict) and ceiling.get("behavior") is not None:
        legacy["mode"] = "follow_agent"
        legacy["approved_ceiling"] = {**sources(ceiling), "mode": "follow_agent"}
    else:
        legacy["mode"] = "restricted"
        legacy["behavior"] = None
        legacy.pop("approved_ceiling", None)
    return legacy, action_mode


def _legacy_settings(policy: object) -> list[dict[str, Any]]:
    if not isinstance(policy, dict) or not isinstance(policy.get("tools"), list):
        return []
    return list(_restrictions(policy["tools"])[0].values())


def _run_snapshots(bind: sa.Connection) -> list[sa.Row[Any]]:
    return list(
        bind.execute(
            sa.text(
                "SELECT id, routine_policy FROM agent_runs WHERE routine_kind = 'trigger' "
                "AND routine_policy ? 'approved_sources' AND status IN :unfinished"
            ).bindparams(sa.bindparam("unfinished", expanding=True)),
            {"unfinished": list(_UNFINISHED)},
        )
    )


def _write_snapshot(bind: sa.Connection, run_id: UUID, snapshot: dict[str, Any]) -> None:
    bind.execute(
        sa.text("UPDATE agent_runs SET routine_policy = :snapshot WHERE id = :id").bindparams(
            sa.bindparam("snapshot", type_=postgresql.JSONB)
        ),
        {"snapshot": snapshot, "id": run_id},
    )


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, approved_sources, action_mode, action_consents, tool_settings "
            "FROM agent_triggers "
            "WHERE approved_sources IS NOT NULL OR tool_settings <> '[]'::jsonb"
        )
    ).all()
    for row in rows:
        review = _review(
            row.approved_sources, row.action_mode, row.action_consents, row.tool_settings
        )
        # A routine that now waits for its creator's review does not fire meanwhile.
        paused = isinstance(review, dict) and review.get("pending_review") is True
        bind.execute(
            sa.text(
                "UPDATE agent_triggers SET approved_sources = :review, "
                "is_active = is_active AND NOT :paused WHERE id = :id"
            ).bindparams(sa.bindparam("review", type_=postgresql.JSONB)),
            {"review": review, "paused": paused, "id": row.id},
        )
    for run in _run_snapshots(bind):
        snapshot = dict(run.routine_policy)
        settings = snapshot.pop("tool_settings", None)
        consents = snapshot.pop("action_consents", None)
        action_mode = snapshot.pop("action_mode", None)
        if snapshot.get("approved_sources") is not None:
            snapshot["approved_sources"] = _review(
                snapshot["approved_sources"],
                action_mode,
                consents,
                [] if settings is None else settings,
            )
        _write_snapshot(bind, run.id, snapshot)
    # `delivery_conversation_id` is a deferred foreign key: an upgrade that ran an
    # earlier revision rewriting these rows in the same transaction leaves its
    # checks pending, and Postgres refuses to alter a table that has any.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    op.drop_constraint("ck_trigger_action_mode", "agent_triggers", type_="check")
    op.drop_column("agent_triggers", "action_mode")
    op.drop_column("agent_triggers", "action_consents")
    op.drop_column("agent_triggers", "tool_settings")
    op.add_column(
        "organizations",
        sa.Column("routines_may_trust_agent", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("organizations", "routines_may_trust_agent")
    op.add_column(
        "agent_triggers",
        sa.Column(
            "tool_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column(
        "agent_triggers",
        sa.Column("action_mode", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "agent_triggers",
        sa.Column(
            "action_consents",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_trigger_action_mode",
        "agent_triggers",
        "action_mode IS NULL OR action_mode IN ('agent', 'manual', 'per_tool')",
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, approved_sources FROM agent_triggers WHERE approved_sources IS NOT NULL"
        )
    ).all()
    for row in rows:
        legacy, action_mode = _legacy(row.approved_sources)
        settings = _legacy_settings(row.approved_sources)
        bind.execute(
            sa.text(
                "UPDATE agent_triggers SET approved_sources = :legacy, action_mode = :mode, "
                "tool_settings = :settings WHERE id = :id"
            ).bindparams(
                sa.bindparam("legacy", type_=postgresql.JSONB),
                sa.bindparam("settings", type_=postgresql.JSONB),
            ),
            {"legacy": legacy, "mode": action_mode, "settings": settings, "id": row.id},
        )
    for run in _run_snapshots(bind):
        snapshot = dict(run.routine_policy)
        policy = snapshot["approved_sources"]
        legacy, action_mode = _legacy(policy)
        snapshot.update(
            approved_sources=legacy,
            action_mode=action_mode,
            action_consents=[],
            tool_settings=_legacy_settings(policy),
        )
        _write_snapshot(bind, run.id, snapshot)
