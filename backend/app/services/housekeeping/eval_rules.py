"""The rule about eval suites: a schedule that mostly re-checks what did not change.

A scheduled run checks something new only when the agent version it checks, or a
skill, context file or document that version reads, changed since the suite's
previous run. A suite belongs to its agent: while that agent is itself
suggested, the suite waits, since archiving the agent pauses its suites.
"""

from datetime import timedelta
from decimal import Decimal

from app.repositories import housekeeping_repo
from app.services.housekeeping.rules import Candidate, RuleInput

WINDOW_DAYS = 30
"""Scheduled runs, and the cost of the repeated ones, are counted over this many days."""
MIN_RUNS = 4
MIN_UNCHANGED_SHARE = Decimal("0.75")


class EvalScheduleUnchanged:
    """Most scheduled runs followed no change → suggest running on change only.

    Only a run that knows whether it followed a change counts, so a suite's first
    run is never counted. The saving is what the runs that followed no change
    cost over the window.
    """

    key = "eval_schedule_unchanged"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.eval_schedule_unchanged.enabled:
            return []
        db, organization_id = rule_input.db, rule_input.organization_id
        checks = await housekeeping_repo.scheduled_checks_since(
            db, organization_id=organization_id, since=rule_input.now - timedelta(days=WINDOW_DAYS)
        )
        found: list[Candidate] = []
        for suite_id, suite in sorted(checks.items()):
            unchanged = suite.runs - suite.changed
            if suite.runs < MIN_RUNS or unchanged < MIN_UNCHANGED_SHARE * suite.runs:
                continue
            found.append(
                Candidate(
                    resource_type="eval_suite",
                    resource_id=suite_id,
                    reason_key="schedule_unchanged",
                    params={
                        "runs": suite.runs,
                        "changed": suite.changed,
                        "unchanged": unchanged,
                        "days": WINDOW_DAYS,
                        "agent_id": str(suite.agent_id),
                    },
                    estimated_monthly_usd=await housekeeping_repo.eval_runs_cost(
                        db, organization_id=organization_id, eval_run_ids=suite.unchanged_run_ids
                    ),
                    belongs_to=(("agent", suite.agent_id),),
                )
            )
        return found
