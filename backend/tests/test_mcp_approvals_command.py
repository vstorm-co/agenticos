"""The operator moves one organization's MCP bindings, or all of them, or sees what would move."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from click.testing import CliRunner

from app.commands.mcp_approvals import _run, mcp_approvals, report_lines
from app.core.exceptions import NotFoundError
from app.services.mcp_approval_upgrade import AgentChange, UpgradeReport

pytestmark = pytest.mark.anyio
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
            AgentChange(agent_id=uuid4(), name="Drafty", bindings=["notion"], private=True),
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
            org.id if one else None, dry_run=dry_run, published_before=since, skip_agents=skip
        )

    assert run.call_args.args == (org.id,)
    assert run.call_args.kwargs == {
        "dry_run": dry_run,
        "published_before": since,
        "skip_agents": skip,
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
    assert broken.endswith("skipped: Model missing")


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
    }


def test_the_command_runs_without_a_date():
    with patch(f"{PATH}._run", AsyncMock()) as run:
        result = CliRunner().invoke(mcp_approvals, ["--yes"])

    assert result.exit_code == 0, result.output
    assert run.call_args.kwargs["published_before"] is None


@pytest.mark.parametrize(
    ("options", "where"),
    [([], "every organization"), (["--org", str(uuid4())], "this organization")],
)
def test_writing_asks_first_and_a_no_changes_nothing(options, where):
    with patch(f"{PATH}._run", AsyncMock()) as run:
        result = CliRunner().invoke(mcp_approvals, options, input="n\n")

    assert result.exit_code == 1 and "Aborted" in result.output
    assert f"agents in {where}" in result.output
    run.assert_not_called()


def test_a_yes_at_the_prompt_runs_it():
    with patch(f"{PATH}._run", AsyncMock()) as run:
        result = CliRunner().invoke(mcp_approvals, [], input="y\n")

    assert result.exit_code == 0, result.output
    run.assert_called_once()
