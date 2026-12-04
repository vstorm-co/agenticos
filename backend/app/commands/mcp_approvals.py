"""Move stored MCP bindings that run changes unasked to ask before writes."""

import asyncio
import unicodedata
from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

import click

from app.commands import command
from app.core.exceptions import NotFoundError
from app.db.session import get_db_context
from app.repositories import organization_repo
from app.services.mcp_approval_upgrade import AgentChange, McpApprovalUpgradeService, UpgradeReport


@command("mcp-approvals", help="Move MCP bindings that run changes unasked to ask before writes")
@click.option(
    "--org", "org_id", type=click.UUID, help="Organization ID; defaults to all organizations"
)
@click.option("--dry-run", is_flag=True, help="Report what would change without writing")
@click.option(
    "--published-before",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    help="Leave versions published, and drafts saved, on or after this date (UTC) as they are",
)
@click.option(
    "--skip-agent",
    "skip_agents",
    type=click.UUID,
    multiple=True,
    help="Leave this agent as it is; repeat for several",
)
@click.option("--yes", is_flag=True, help="Change agents without asking for confirmation")
def mcp_approvals(
    org_id: UUID | None,
    dry_run: bool,
    published_before: datetime | None,
    skip_agents: tuple[UUID, ...],
    yes: bool,
) -> None:
    asyncio.run(
        _run(
            org_id,
            dry_run=dry_run,
            published_before=published_before.replace(tzinfo=UTC) if published_before else None,
            skip_agents=frozenset(skip_agents),
            yes=yes,
        )
    )


async def _run(
    org_id: UUID | None,
    *,
    dry_run: bool,
    published_before: datetime | None,
    skip_agents: frozenset[UUID],
    yes: bool = False,
) -> None:
    """Report, or ask with what a run would change and then change it.

    A run that writes and was not given `--yes` first works out what it would do,
    shows it, and asks: the counts and the routines are the decision, and the
    versions it publishes are not undone automatically. The write then reaches only
    agents whose planned changes still match the preview.
    """
    async with get_db_context() as db:
        organizations = (
            [await organization_repo.get_by_id(db, org_id)]
            if org_id is not None
            else await organization_repo.list_all(db)
        )
        targets = [(org.id, org.name) for org in organizations if org is not None]
    if org_id is not None and not targets:
        raise NotFoundError(
            message="Organization not found", details={"organization_id": str(org_id)}
        )
    if not dry_run and not yes:
        previews = [
            (
                name,
                await _report(
                    target_id,
                    dry_run=True,
                    published_before=published_before,
                    skip_agents=skip_agents,
                ),
            )
            for target_id, name in targets
        ]
        for name, report in previews:
            for line in report_lines(name, report):
                click.echo(line)
        question = confirmation([report for _, report in previews])
        if question is None:
            click.echo("Nothing to change.")
            return
        click.confirm(question, abort=True)
        previewed = {
            report.organization_id: {
                change.agent_id: change for change in report.changes if change.skipped is None
            }
            for _, report in previews
        }
    else:
        previewed = {}
    for target_id, name in targets:
        report = await _report(
            target_id,
            dry_run=dry_run,
            published_before=published_before,
            skip_agents=skip_agents,
            confirmed=previewed.get(target_id),
        )
        for line in report_lines(name, report):
            click.echo(line)
    if dry_run:
        click.echo("Dry run: nothing written.")


async def _report(
    organization_id: UUID,
    *,
    dry_run: bool,
    published_before: datetime | None,
    skip_agents: frozenset[UUID],
    confirmed: Mapping[UUID, AgentChange] | None = None,
) -> UpgradeReport:
    async with get_db_context() as db:
        return await McpApprovalUpgradeService(db).run(
            organization_id,
            dry_run=dry_run,
            published_before=published_before,
            skip_agents=skip_agents,
            confirmed=confirmed,
        )


def confirmation(reports: list[UpgradeReport]) -> str | None:
    """The question a writing run asks, or `None` when it would change nothing."""
    changes = [change for report in reports for change in report.changes if change.skipped is None]
    if not changes:
        return None
    versions = sum(change.published for change in changes)
    routines = [name for change in changes for name in change.routines]
    reviews = [name for change in changes for name in change.reviews]
    waiting = (
        f" {len(routines)} routine(s) will start waiting for approval: {_listed(routines)}."
        if routines
        else " No routine starts waiting for approval."
    )
    if reviews:
        waiting += (
            f" {len(reviews)} routine(s) will stop until their owner reviews their sources"
            f" again: {_listed(reviews)}."
        )
    return (
        f"Change {len(changes)} agent(s): {versions} new published version(s) and "
        f"{len(changes) - versions} draft(s).{waiting} This is not undone automatically. "
        "Continue?"
    )


def report_lines(name: str, report: UpgradeReport) -> list[str]:
    """What one organization's run says to the operator, every stored value made inert."""
    counts = report.counts()
    verb = "would move" if report.dry_run else "moved"
    lines = [
        f"{_inert(name)} ({report.organization_id}): {verb} {counts['bindings']} binding(s) on "
        f"{counts['agents']} agent(s), {counts['private_agents']} private agent(s) changed, "
        f"{counts['skipped']} skipped"
    ]
    lines += [f"  {_line(change, dry_run=report.dry_run)}" for change in report.changes]
    return lines


def _line(change: AgentChange, *, dry_run: bool) -> str:
    where = (
        f"version {change.version}"
        if change.version is not None
        else "new version"
        if change.published
        else "draft"
    )
    line = (
        f"{_inert(change.name)} ({change.agent_id}): {where}, bindings {_listed(change.bindings)}"
    )
    if change.private:
        line += ", another member's private agent"
    if change.skipped is not None:
        line += f" - skipped: {_inert(change.skipped)}"
        return line
    if change.routines:
        waits = "would wait" if dry_run else "now wait"
        line += f"; routines that {waits} for approval: {_listed(change.routines)}"
    if change.reviews:
        stops = "would stop" if dry_run else "now stop"
        line += f"; routines that {stops} until their sources are reviewed again: {_listed(change.reviews)}"
    if change.pinned:
        line += f"; environments still on an older version until promoted: {_listed(change.pinned)}"
    return line


def _listed(values: list[str]) -> str:
    return ", ".join(_inert(value) for value in values)


def _inert(text: str) -> str:
    """`text` with every control character written out, so a stored name cannot steer the
    operator's terminal: no escape sequence, no carriage return over the line before."""
    return "".join(
        f"\\u{{{ord(char):04X}}}" if unicodedata.category(char) in ("Cc", "Cf") else char
        for char in text
    )
