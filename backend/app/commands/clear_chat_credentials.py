"""Clear credentials from chat text stored before they were cleared on arrival.

Text a person writes - a chat turn, an answer to an agent's question, a note on a
decision - is cleared of credentials before it is stored. What was stored before
keeps them, along with the copies made of it. This command walks those stores a
batch at a time and replaces each credential with the placeholder the live path
writes. It cannot be undone.
"""

import asyncio
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import UUID

import click

from app.commands import command, info, success, warning
from app.db.session import get_db_context
from app.repositories.stored_credentials import Window
from app.services.stored_credentials import Store, StoredCredentialSweep


@dataclass
class Report:
    """What a sweep read, and what it cleared per organization and per store."""

    read: int = 0
    cleared: defaultdict[UUID | None, Counter[Store]] = field(
        default_factory=lambda: defaultdict(Counter)
    )


def _resume_point(value: str | None) -> tuple[Store, UUID | None]:
    if value is None:
        return next(iter(Store)), None
    store, _, after = value.partition(":")
    try:
        return Store(store), UUID(after)
    except ValueError:
        raise click.BadParameter(
            "Use the <store>:<id> an interrupted sweep printed", param_hint="--resume"
        ) from None


async def _sweep(window: Window, *, start: Store, after: UUID | None, dry_run: bool) -> Report:
    report = Report()
    stores = list(Store)
    for store in stores[stores.index(start) :]:
        while True:
            async with get_db_context() as db:
                batch = await StoredCredentialSweep(db).clear_batch(
                    store, replace(window, after=after), dry_run=dry_run
                )
            if batch.last_id is None:
                break
            report.read += batch.read
            for organization_id, count in batch.cleared.items():
                report.cleared[organization_id][store] += count
            after = batch.last_id
            if not dry_run:
                info(
                    f"Cleared up to {store}:{after} - to carry on from here, --resume {store}:{after}"
                )
        after = None
    return report


def _moment(value: datetime | None) -> datetime | None:
    return None if value is None else value.replace(tzinfo=UTC)


@command(
    "clear-chat-credentials",
    help="Replace credentials in chat text stored before they were cleared on arrival",
)
@click.option("--dry-run", is_flag=True, help="Count what would be cleared, and change nothing")
@click.option("--org", "organization_id", type=click.UUID, help="Only this organization")
@click.option(
    "--since",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    help="Only what was written on or after this date (UTC)",
)
@click.option(
    "--until",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    help="Only what was written before this date (UTC)",
)
@click.option(
    "--batch-size",
    type=click.IntRange(1, 5000),
    default=500,
    show_default=True,
    help="Rows a batch",
)
@click.option(
    "--resume", help="Carry on where an interrupted sweep stopped: the <store>:<id> it printed"
)
@click.option("--yes", "-y", is_flag=True, help="Skip the confirmation")
def clear_chat_credentials(
    dry_run: bool,
    organization_id: UUID | None,
    since: datetime | None,
    until: datetime | None,
    batch_size: int,
    resume: str | None,
    yes: bool,
) -> None:
    """Replace every credential in stored chat text with the placeholder the live path writes.

    Reads person-written chat turns and the answers and steers kept in a turn's
    parts, question-card answers, conversation titles, run manifests, paused run
    state, approval notes, workflow approval notes, approved versions and step
    output, and the payloads of finished channel-message and API-run jobs. Only
    the credential in a text is replaced, and a JSON document keeps its shape.

    Each batch commits on its own and records one audit entry per organization
    with counts only. A run that stops prints where to carry on; running again
    from the start is also safe, because a cleared text holds nothing left to clear.

    Example:
        agenticos cmd clear-chat-credentials --dry-run
        agenticos cmd clear-chat-credentials --org 6f1c... --since 2026-01-01 --yes
        agenticos cmd clear-chat-credentials --resume messages:0b9e... --yes
    """
    start, after = _resume_point(resume)
    if not dry_run and not yes:
        click.confirm(
            "Credentials in stored chat text will be replaced with placeholders. "
            "This cannot be undone. Continue?",
            abort=True,
        )
    window = Window(
        after=None,
        limit=batch_size,
        organization_id=organization_id,
        since=_moment(since),
        until=_moment(until),
        lock=not dry_run,
    )
    report = asyncio.run(_sweep(window, start=start, after=after, dry_run=dry_run))
    verb = "would be cleared (dry run)" if dry_run else "cleared"
    for owner, counts in sorted(report.cleared.items(), key=lambda item: str(item[0])):
        label = f"organization {owner}" if owner else "no organization"
        info(
            f"{label}: " + ", ".join(f"{store} {counts[store]}" for store in Store if counts[store])
        )
    total = sum(sum(counts.values()) for counts in report.cleared.values())
    if total:
        success(f"{total} of {report.read} rows read {verb}")
    else:
        warning(f"Nothing to clear in {report.read} rows read")
