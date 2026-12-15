"""What one audit entry says happened, as housekeeping's history reads it."""

import subprocess
import sys
import uuid
from unittest.mock import AsyncMock

import pytest

from app.db.models.audit_log import AppAdminAuditLog
from app.services.housekeeping.history import RESOURCE_ACTIONS, counted, entry


def _row(action: str, *, actor: uuid.UUID | None = None, **fields: object) -> AppAdminAuditLog:
    return AppAdminAuditLog(action=action, actor_user_id=actor, **fields)


def test_a_settings_change_names_no_resource() -> None:
    read = entry(
        _row(
            "housekeeping.settings_updated",
            actor=uuid.uuid4(),
            target_type="organization",
            target_id=str(uuid.uuid4()),
        )
    )

    assert (read.kind, read.resource_type, read.resource_id) == ("settings_updated", None, None)


def test_a_routine_is_read_from_the_id_its_agents_entry_carries() -> None:
    routine = uuid.uuid4()

    read = entry(
        _row(
            "agent.trigger_archived",
            target_type="agent",
            target_id=str(uuid.uuid4()),
            details={"trigger_id": str(routine)},
        )
    )

    assert (read.kind, read.resource_type, read.resource_id) == ("archived", "routine", routine)


@pytest.mark.parametrize(
    ("actor", "details", "kind"),
    [
        (None, {"policy": "housekeeping.key_auto_revoke_policy"}, "revoked_by_policy"),
        (uuid.uuid4(), {"policy": "housekeeping.key_auto_revoke_policy"}, "revoked"),
        (None, {"name": "ci"}, "revoked"),
    ],
)
def test_only_a_revocation_nobody_made_under_the_policy_is_the_policys(
    actor: uuid.UUID | None, details: dict[str, object], kind: str
) -> None:
    read = entry(
        _row(
            "api_key.revoked",
            actor=actor,
            target_type="api_key",
            target_id=str(uuid.uuid4()),
            details=details,
        )
    )

    assert read.kind == kind


@pytest.mark.parametrize("recorded", [None, "not-an-id", 42])
def test_an_id_the_entry_did_not_record_as_one_names_no_resource(recorded: object) -> None:
    read = entry(
        _row(
            "eval_suite.paused",
            target_type="agent",
            target_id=str(uuid.uuid4()),
            details={"suite_id": recorded},
        )
    )

    assert (read.resource_type, read.resource_id) == ("eval_suite", None)


def test_every_resource_action_names_a_type_housekeeping_suggests_about() -> None:
    from app.repositories.housekeeping import RESOURCE_MODELS

    assert {action.target.resource_type for action in RESOURCE_ACTIONS.values()} <= set(
        RESOURCE_MODELS
    )


@pytest.mark.anyio
async def test_an_entry_naming_no_real_id_records_nothing_and_reads_nothing() -> None:
    db = AsyncMock()

    added = await counted(
        db,
        organization_id=uuid.uuid4(),
        action="agent.archived",
        target_id="not-an-id",
        details={},
    )

    assert added is None
    db.execute.assert_not_awaited()


@pytest.mark.parametrize(
    "loads",
    [
        "import app.main",
        "from app.worker.handlers import production; production()",
        "from app.worker.handlers import ingest; ingest()",
        "import cli.commands",
    ],
    ids=["api", "worker", "ingest-child", "cli"],
)
def test_every_process_that_audits_records_what_housekeeping_counted(loads: str) -> None:
    """The hook is registered by importing History, which nothing in core may do: each
    process that writes entries has to have loaded it before its first entry."""
    probe = (
        f"{loads}\n"
        "from app.core.audit import _details_hooks\n"
        "names = {(hook.__module__, hook.__qualname__) for hook in _details_hooks}\n"
        "raise SystemExit(('app.services.housekeeping.history', 'counted') not in names)\n"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=False
    )
    assert loaded.returncode == 0, loaded.stderr[-2000:]
