"""The operator moves one organization's MCP bindings, or all of them, or sees what would move."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from click.testing import CliRunner

from app.commands.mcp_approvals import _run, confirmation, mcp_approvals, report_lines
from app.core.exceptions import NotFoundError
from app.services.mcp_approval_upgrade import AgentChange, UpgradeReport

pytestmark = [pytest.mark.anyio, pytest.mark.security]
PATH = "app.commands.mcp_approvals"


@asynccontextmanager
async def session():
    yield object()


def _report(*, dry_run: bool) -> UpgradeReport:
    org = uuid4()
    return UpgradeReport(
        organization_id=org,
        dry_run=dry_run,
        changes=[
            AgentChange(
                agent_id=uuid4(),
                name="Support",
                bindings=["linear"],
                published=True,
                version=None if dry_run else 4,
                routines=["Morning digest"],
                pinned=["production"],
            ),
            AgentChange(
                agent_id=uuid4(),
                name="Drafty\x1b]52;c;QQ==\x07",
                bindings=["notion"],
                private=True,
                reviews=["Weekly\rforged"],
            ),
            AgentChange(
                agent_id=uuid4(), name="Broken", bindings=["jira"], skipped="Model missing"
            ),
        ],
    )


@pytest.mark.parametrize("one", [True, False])
@pytest.mark.parametrize("dry_run", [True, False])
async def test_it_reports_each_organization_and_passes_the_options(one, dry_run, capsys):
    org = SimpleNamespace(id=uuid4(), name="Acme")
    since = datetime(2026, 12, 1, tzinfo=UTC)
    skip = frozenset({uuid4()})
    with (
        patch(f"{PATH}.get_db_context", session),
        patch(f"{PATH}.organization_repo.get_by_id", AsyncMock(return_value=org)),
        patch(f"{PATH}.organization_repo.list_all", AsyncMock(return_value=[org])),
        patch(
            f"{PATH}.McpApprovalUpgradeService.run",
            AsyncMock(return_value=_report(dry_run=dry_run)),
        ) as run,
    ):
        await _run(
            org.id if one else None,
            dry_run=dry_run,
            published_before=since,
            skip_agents=skip,
            yes=True,
        )

    assert run.call_args.args == (org.id,)
    assert run.call_args.kwargs == {
        "dry_run": dry_run,
        "published_before": since,
        "skip_agents": skip,
        "confirmed": None,
    }
    output = capsys.readouterr().out
    assert "Acme" in output and "Support" in output
    assert ("Dry run: nothing written." in output) == dry_run


async def test_an_unknown_organization_fails_explicitly():
    with (
        patch(f"{PATH}.get_db_context", session),
        patch(f"{PATH}.organization_repo.get_by_id", AsyncMock(return_value=None)),
        pytest.raises(NotFoundError, match="Organization not found"),
    ):
        await _run(uuid4(), dry_run=True, published_before=None, skip_agents=frozenset())


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_report_says_what_moved_what_waits_and_what_was_skipped(dry_run):
    lines = report_lines("Acme", _report(dry_run=dry_run))

    verb = "would move" if dry_run else "moved"
    assert f"{verb} 2 binding(s) on 2 agent(s), 1 private agent(s) changed, 1 skipped" in lines[0]
    support, drafty, broken = lines[1:]
    assert ("new version" if dry_run else "version 4") in support
    waits = "would wait" if dry_run else "now wait"
    assert f"routines that {waits} for approval: Morning digest" in support
    assert "still on an older version until promoted: production" in support
    assert "draft, bindings notion, another member's private agent" in drafty
    stops = "would stop" if dry_run else "now stop"
    assert f"routines that {stops} until their sources are reviewed again: Weekly" in drafty
    assert broken.endswith("skipped: Model missing")


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_stored_name_cannot_steer_the_operators_terminal(dry_run):
    lines = report_lines("Acme\x1b[2J", _report(dry_run=dry_run))
    shown = "\n".join(lines)

    assert "\x1b" not in shown and "\x07" not in shown and "\r" not in shown
    assert "Acme\\u{001B}[2J" in lines[0]
    assert "Drafty\\u{001B}]52;c;QQ==\\u{0007}" in shown
    assert "Weekly\\u{000D}forged" in shown


def test_the_command_reads_its_options():
    agent = uuid4()
    with patch(f"{PATH}._run", AsyncMock()) as run:
        result = CliRunner().invoke(
            mcp_approvals,
            ["--dry-run", "--published-before", "2026-12-01", "--skip-agent", str(agent)],
        )

    assert result.exit_code == 0, result.output
    assert run.call_args.args == (None,)
    assert run.call_args.kwargs == {
        "dry_run": True,
        "published_before": datetime(2026, 12, 1, tzinfo=UTC),
        "skip_agents": frozenset({agent}),
        "yes": False,
    }


def test_the_command_runs_without_a_date():
    with patch(f"{PATH}._run", AsyncMock()) as run:
        result = CliRunner().invoke(mcp_approvals, ["--yes"])

    assert result.exit_code == 0, result.output
    assert run.call_args.kwargs["published_before"] is None
    assert run.call_args.kwargs["yes"] is True


def _patched(report: UpgradeReport):
    org = SimpleNamespace(id=report.organization_id, name="Acme")
    run = AsyncMock(return_value=report)
    return (
        org,
        run,
        (
            patch(f"{PATH}.get_db_context", session),
            patch(f"{PATH}.organization_repo.list_all", AsyncMock(return_value=[org])),
            patch(f"{PATH}.McpApprovalUpgradeService.run", run),
        ),
    )


def test_declining_at_the_prompt_writes_nothing():
    _, run, patches = _patched(_report(dry_run=True))
    with patches[0], patches[1], patches[2]:
        result = CliRunner().invoke(mcp_approvals, [], input="n\n")

    assert result.exit_code == 1 and "Aborted" in result.output
    assert "Change 2 agent(s): 1 new published version(s) and 1 draft(s)." in result.output
    assert "1 routine(s) will stop until their owner reviews their sources again" in result.output
    assert "\x1b" not in result.output and "\r" not in result.output
    assert "Morning digest" in result.output and "not undone automatically" in result.output
    assert [call.kwargs["dry_run"] for call in run.await_args_list] == [True]


def test_agreeing_at_the_prompt_writes_only_what_the_preview_named():
    preview = _report(dry_run=True)
    _, run, patches = _patched(preview)
    with patches[0], patches[1], patches[2]:
        result = CliRunner().invoke(mcp_approvals, [], input="y\n")

    assert result.exit_code == 0, result.output
    assert [call.kwargs["dry_run"] for call in run.await_args_list] == [True, False]
    assert [call.kwargs["confirmed"] for call in run.await_args_list] == [
        None,
        {change.agent_id: change for change in preview.changes if change.skipped is None},
    ]


def test_yes_writes_without_a_preview():
    _, run, patches = _patched(_report(dry_run=False))
    with patches[0], patches[1], patches[2]:
        result = CliRunner().invoke(mcp_approvals, ["--yes"])

    assert result.exit_code == 0, result.output
    assert "Continue?" not in result.output
    assert [call.kwargs["dry_run"] for call in run.await_args_list] == [False]


def test_nothing_to_change_asks_nothing_and_writes_nothing():
    _, run, patches = _patched(UpgradeReport(organization_id=uuid4(), dry_run=True))
    with patches[0], patches[1], patches[2]:
        result = CliRunner().invoke(mcp_approvals, [])

    assert result.exit_code == 0, result.output
    assert "Nothing to change." in result.output and "Continue?" not in result.output
    assert [call.kwargs["dry_run"] for call in run.await_args_list] == [True]


def test_the_question_says_when_no_routine_starts_waiting():
    report = UpgradeReport(
        organization_id=uuid4(),
        changes=[AgentChange(agent_id=uuid4(), name="A", bindings=["x"], published=True)],
    )

    question = confirmation([report])

    assert question is not None
    assert "1 new published version(s) and 0 draft(s). No routine starts waiting" in question
