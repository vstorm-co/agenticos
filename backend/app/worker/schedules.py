"""The deployment's own recurring jobs, and how a worker fires them (#2219).

Every schedule is an interval on a fixed grid: a schedule declared every hour
fires at the same minute past each hour however late any one firing was. The
grid is kept in `background_schedules.next_run_at`, so a restart picks up
where the last worker left off.

Two decisions shape what a late or overlapping occurrence does (both from the
#2219 Q&A, and both in n8n's durable scheduler the same way):

* **Late.** An occurrence up to `grace` late fires as if on time - a worker
  restarting for a deploy does not cost the minute sweeps their tick. Later
  than that, `misfire` decides: `latest` fires once for the whole backlog, for
  the most recent occurrence that passed; `skip` waits for the next one.
  Nothing ever fires once per missed occurrence: the sweeps work over current
  state, so a backlog of them is the same work done many times.
* **Overlap.** An occurrence that arrives while the job the previous one fired
  is still queued or running does what `overlap` says: `skip` drops it, `queue`
  lets one wait behind the running one, `allow` runs it alongside.
"""

import enum
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.background_schedule import BackgroundSchedule
from app.repositories import background_job as job_repo
from app.repositories import background_schedule as schedule_repo
from app.services.background_jobs import enqueue
from app.services.mcp_connection import HEALTH_CHECK_EVERY
from app.worker import jobs
from app.worker.jobs import Task, Tick

logger = logging.getLogger(__name__)

_MINUTE = timedelta(minutes=1)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)


class Overlap(enum.StrEnum):
    SKIP = "skip"
    QUEUE = "queue"
    ALLOW = "allow"


class Misfire(enum.StrEnum):
    LATEST = "latest"
    SKIP = "skip"


@dataclass(frozen=True)
class Schedule:
    name: str
    task: Task[Tick]
    every: timedelta
    overlap: Overlap = Overlap.SKIP
    misfire: Misfire = Misfire.LATEST
    grace: timedelta = _MINUTE


SCHEDULES: tuple[Schedule, ...] = (
    Schedule("sweep-conversation-environments", jobs.SWEEP_CONVERSATION_ENVIRONMENTS, _MINUTE),
    Schedule("sweep-portable-transfers", jobs.SWEEP_PORTABLE_TRANSFERS, _HOUR),
    Schedule("expire-app-task-scratch", jobs.EXPIRE_APP_TASK_SCRATCH, _HOUR),
    # End table imports left uploading or stalled, and remove the parts of ended ones.
    Schedule("sweep-table-imports", jobs.SWEEP_TABLE_IMPORTS, _HOUR),
    Schedule(
        "reconcile-conversation-tasks", jobs.RECONCILE_CONVERSATION_TASKS, timedelta(seconds=15)
    ),
    # Fire the agent triggers that have come due.
    Schedule("check-agent-triggers", jobs.CHECK_AGENT_TRIGGERS, _MINUTE),
    Schedule("channel-observation", jobs.CHANNEL_OBSERVATION_SWEEP, _MINUTE),
    # Read the connected accounts nobody pushes to. Its own schedule rather than
    # work inside the trigger check: the two fail independently - a Gmail outage
    # must not stop a cron schedule firing.
    Schedule("poll-portal-grants", jobs.POLL_PORTAL_GRANTS, _MINUTE),
    # Send queued notifications: a pending delivery waits at most one tick.
    Schedule("deliver-notifications", jobs.DELIVER_NOTIFICATIONS, _MINUTE),
    # Queue a sync for each source that has come due.
    Schedule("dispatch-due-syncs", jobs.DISPATCH_DUE_SYNCS, _MINUTE),
    # Destroy the remote sandboxes a deleted conversation or project left behind
    # (#2209). Each tombstone carries its own backoff, so most ticks find none due.
    Schedule("retry-sandbox-destroys", jobs.RETRY_SANDBOX_DESTROYS, _MINUTE),
    # A call a dead worker left is billed by the minute, and its heartbeat goes
    # stale 45 s after the worker died (#54).
    Schedule("reap-voice-calls", jobs.REAP_VOICE_CALLS, _MINUTE),
    # Schedule, start and settle the eval suites.
    Schedule("check-eval-suites", jobs.CHECK_EVAL_SUITES, _MINUTE),
    Schedule("sweep-improvements", jobs.SWEEP_IMPROVEMENTS, _MINUTE),
    Schedule("sweep-skill-improvements", jobs.SWEEP_SKILL_IMPROVEMENTS, _MINUTE),
    # Carry a skill check on when a stage's eval run settled without waking it.
    Schedule("sweep-skill-checks", jobs.SWEEP_SKILL_CHECKS, _MINUTE),
    # Fail the eval runs whose worker went silent, freeing the eval slots they hold.
    Schedule("reap-abandoned-evals", jobs.REAP_ABANDONED_EVALS, _MINUTE),
    # The workflow engine's sweeps. Postgres holds a run's position and every
    # outbox row has its own job, so the poll is only the backstop for a job that
    # died or was lost; the reconcile outlasts the 120 s dispatch lease
    # several times over; a workflow schedule's floor is one minute; and a table
    # trigger is promised within about ten seconds.
    Schedule("workflow-dispatch-poll", jobs.WORKFLOW_DISPATCH_POLL, _MINUTE),
    Schedule("workflow-reconcile", jobs.WORKFLOW_RECONCILE, timedelta(seconds=30)),
    Schedule("workflow-schedules-check", jobs.WORKFLOW_SCHEDULES_CHECK, _MINUTE),
    Schedule("workflow-table-triggers", jobs.WORKFLOW_TABLE_TRIGGERS, timedelta(seconds=10)),
    # Count each alert rule's matching log lines over its window (the shortest is five
    # minutes), so an alert is at most a minute late.
    Schedule("workflow-log-alerts", jobs.WORKFLOW_LOG_ALERTS, _MINUTE),
    # A run whose process died stops beating; a chat says "Working" over it
    # until this ends it, so it is looked for every minute (#2301).
    Schedule("reap-stale-runs", jobs.REAP_STALE_RUNS, _MINUTE),
    # Queue a look for each watch that has come due (#2301). Each watch keeps its
    # own cadence, the most often fifteen minutes; this only finds whose turn it is.
    Schedule("watch-sweep", jobs.WATCH_SWEEP, _MINUTE),
    # A customer is nudged 20 hours into a 24-hour window: every five minutes keeps
    # the nudge well inside the four hours left, and a missed tick costs one more.
    Schedule("whatsapp-nudges", jobs.WHATSAPP_NUDGES, timedelta(minutes=5)),
    # Renew OAuth tokens near expiry and dial every organization server: often
    # enough that a dead grant is noticed within a coffee break.
    Schedule("sweep-mcp-connections", jobs.SWEEP_MCP_CONNECTIONS, HEALTH_CHECK_EVERY),
    # A meeting shows within five minutes of starting; its end is read with it, so
    # it ends on time. A reading outlives three ticks at most (`meeting_presence`).
    Schedule("read-calendar-presence", jobs.READ_CALENDAR_PRESENCE, timedelta(minutes=5)),
    # A gap is read by a person deciding what to write, so a quarter-hour's delay
    # costs nothing. A knowledge base with no new misses embeds nothing.
    Schedule("group-knowledge-gaps", jobs.GROUP_KNOWLEDGE_GAPS, timedelta(minutes=15)),
    # Memory that changed since it was last folded (#2090): deterministic, no model,
    # and a scope nobody wrote to costs nothing - only changed scopes are listed.
    Schedule("consolidate-memory", jobs.CONSOLIDATE_MEMORY, timedelta(minutes=15)),
    # Take back what a Discord role gave somebody who lost it or left the server
    # (#2569). Their next turn would, but somebody who left stops taking turns.
    Schedule("sync-discord-roles", jobs.SYNC_DISCORD_ROLES, timedelta(minutes=15)),
    # A call whose browsers all crashed says "going on" until somebody ends it (#3902).
    Schedule("end-abandoned-calls", jobs.END_ABANDONED_CALLS, timedelta(minutes=5)),
    # Every five minutes, because it also ends a web chat run whose continuation
    # was lost: STRANDED_WEB_AFTER is fifteen minutes, and an hourly sweep made
    # that up to seventy-five while the person watched a spinner. The queries
    # are indexed and find nothing on most passes.
    Schedule("expire-approvals", jobs.EXPIRE_APPROVALS, timedelta(minutes=5)),
    # Hourly, against thresholds measured in hours or days: an invitation
    # expiring forty minutes late has cost nobody anything.
    # The platform's look at each person's week (#2301): hourly, because who is
    # due depends on their own clock - each is thought about once a night, early
    # in their morning, so what it proposes is waiting when they start.
    Schedule("send-diagnostics", jobs.SEND_DIAGNOSTICS, _HOUR),
    Schedule("proactive-sweep", jobs.PROACTIVE_SWEEP, _HOUR),
    # Each member's weekly housekeeping digest, on Monday morning in their own time zone.
    Schedule("send-housekeeping-digests", jobs.PLAN_HOUSEKEEPING_DIGESTS, _HOUR),
    Schedule("expire-invitations", jobs.EXPIRE_INVITATIONS, _HOUR),
    # Look at the GitHub branches skills follow. Each is due once a day; the sweep is
    # hourly so one GitHub did not answer for is tried again, and so many are spread out.
    Schedule("sweep-github-skills", jobs.SWEEP_GITHUB_SKILLS, _HOUR),
    # Spent refresh tokens are kept only as long as a session may live.
    Schedule("sweep-refresh-history", jobs.SWEEP_REFRESH_HISTORY, _HOUR),
    # A teardown reservation whose drop failed for good blocks its collection's
    # name with nothing left to reattempt it (#1364).
    Schedule("sweep-page-uploads", jobs.SWEEP_PAGE_UPLOADS, _HOUR),
    Schedule("sweep-teardown-reservations", jobs.SWEEP_TEARDOWN_RESERVATIONS, _HOUR),
    # A parse scratch copy whose job was lost, or that a deployment from before
    # #2681 never removed: the document's content, on the media volume (#2681).
    # Its own schedule, so a failing reservation drop cannot stop it.
    Schedule("sweep-rag-scratch", jobs.SWEEP_RAG_SCRATCH, _HOUR),
    # Daily: retention windows are measured in days, so the hour a row leaves is
    # nobody's business.
    Schedule("sweep-sandbox-operations", jobs.SWEEP_SANDBOX_OPERATIONS, _DAY),
    Schedule("apply-retention", jobs.APPLY_RETENTION, _DAY),
    # Housekeeping's "unused for N days" reads what this copies; retention also
    # copies an organization's uses itself before deleting its runs.
    Schedule("aggregate-resource-last-uses", jobs.AGGREGATE_RESOURCE_LAST_USES, _DAY),
    Schedule("sweep-notifications", jobs.SWEEP_NOTIFICATIONS, _DAY),
    Schedule("sweep-background-jobs", jobs.SWEEP_BACKGROUND_JOBS, _DAY),
    Schedule("expire-case-key-drafts", jobs.EXPIRE_CASE_KEY_DRAFTS, _DAY),
    Schedule("workflow-run-retention", jobs.WORKFLOW_RUN_RETENTION, _DAY),
    Schedule("source-delivery-retention", jobs.SOURCE_DELIVERY_RETENTION, _DAY),
    # Generated images, speech and video past `GENERATED_MEDIA_RETENTION_DAYS` (#2310).
    Schedule("sweep-generated-media", jobs.SWEEP_GENERATED_MEDIA, _DAY),
    # A report covers the period its occurrence names, so one that arrives while
    # the last is still sending waits rather than being dropped: a skipped tick
    # would be a week nobody is ever sent.
    Schedule("weekly-usage-report", jobs.WEEKLY_USAGE_REPORT, 7 * _DAY, overlap=Overlap.QUEUE),
    Schedule("monthly-usage-report", jobs.MONTHLY_USAGE_REPORT, 30 * _DAY, overlap=Overlap.QUEUE),
)


async def declare(db: AsyncSession, schedules: Sequence[Schedule], *, now: datetime) -> None:
    """Write `schedules` to the database, and forget the ones no longer declared.

    A schedule new to the database first fires within a minute of `now`, each
    a share of that minute after the last, so a fresh deployment's sweeps do not
    all wake at once.
    """
    starts: set[datetime] = set()
    for index, schedule in enumerate(schedules):
        first_run_at = now + min(_spread(index, len(schedules)), schedule.every)
        # Clamping a short interval can coincide with another schedule's share.
        while first_run_at in starts:
            first_run_at -= timedelta(microseconds=1)
        starts.add(first_run_at)
        await schedule_repo.declare(
            db,
            name=schedule.name,
            kind=schedule.task.kind,
            interval_seconds=int(schedule.every.total_seconds()),
            overlap=schedule.overlap.value,
            misfire=schedule.misfire.value,
            grace_seconds=int(schedule.grace.total_seconds()),
            now=now,
            first_run_at=first_run_at,
        )
    removed = await schedule_repo.forget_undeclared(db, declared=[s.name for s in schedules])
    if removed:
        logger.info("background_schedules_forgotten", extra={"count": removed})


async def fire_due(
    db: AsyncSession, schedules: Sequence[Schedule], *, now: datetime, limit: int = 50
) -> list[str]:
    """Fire every schedule due at `now`, once each, and move it on. Answers the names that fired.

    The claimed rows stay locked until `db` commits, together with the jobs they
    fired, so two workers ticking at the same instant fire each schedule once.
    """
    declared = {schedule.name: schedule for schedule in schedules}
    fired: list[str] = []
    for row in await schedule_repo.claim_due(db, now=now, limit=limit):
        schedule = declared.get(row.name)
        if schedule is None:
            continue
        occurrence, next_run_at = _occurrences(row, now=now)
        job_id = None
        if occurrence is not None:
            job_id = await _fire(db, schedule, occurrence)
        await schedule_repo.advance(
            db,
            row.name,
            next_run_at=next_run_at,
            fired_at=now if job_id is not None else None,
            job_id=job_id,
        )
        if job_id is not None:
            fired.append(row.name)
    return fired


def _occurrences(row: BackgroundSchedule, *, now: datetime) -> tuple[datetime | None, datetime]:
    """Which occurrence to fire for a due row, if any, and when it is next due.

    The next occurrence is the first on the row's grid after `now`. The one to
    fire is the row's own when it is within grace, the most recent one that
    passed when the backlog is fired as one, and none when it is skipped.
    """
    interval = timedelta(seconds=row.interval_seconds)
    late = now - row.next_run_at
    passed = math.floor(late / interval)
    next_run_at = row.next_run_at + interval * (passed + 1)
    if late <= timedelta(seconds=row.grace_seconds):
        return row.next_run_at, next_run_at
    if row.misfire == Misfire.LATEST:
        return row.next_run_at + interval * passed, next_run_at
    return None, next_run_at


async def _fire(db: AsyncSession, schedule: Schedule, occurrence: datetime) -> UUID | None:
    if schedule.overlap is Overlap.SKIP and await job_repo.has_active_for_schedule(
        db, schedule.name
    ):
        logger.info("background_schedule_overlap_skipped", extra={"schedule": schedule.name})
        return None
    key = f"schedule:{schedule.name}" if schedule.overlap is Overlap.QUEUE else None
    return await enqueue(
        db,
        schedule.task,
        Tick(scheduled_for=occurrence),
        schedule_name=schedule.name,
        dedupe_key=key,
        concurrency_key=key,
    )


def _spread(index: int, count: int) -> timedelta:
    """A share of a minute: spread enough to keep the sweeps apart, and no daily one waits a day.

    No two schedules may start at the same instant, and one whose interval is
    shorter than its share starts one interval out instead
    (`background_schedule.declare`). Declaration resolves collisions between
    such clamped starts and these shares before storing them.
    """
    return _MINUTE * index / (count + 1)
