"""The rules for workflows nobody runs any more, and drafts nobody finished."""

from datetime import timedelta

from app.repositories import housekeeping_repo
from app.services.housekeeping.rules import Candidate, RuleInput


class WorkflowUnused:
    """A published workflow with no run for the workflow threshold → suggest archiving it.

    The threshold counts from the last run, and never from before the workflow was
    first published or its run retention last changed. An editor's test run is not
    a use; a run that failed is, since whatever started it still fires. A workflow
    whose retention may have removed a free run inside the threshold is left out,
    as its last run is not known. It carries no amount: with no run, nothing was
    spent.
    """

    key = "workflow_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.workflow
        if not threshold.enabled:
            return []
        db, organization_id = rule_input.db, rule_input.organization_id
        published = {
            workflow_id: workflow
            for workflow_id, workflow in (
                await housekeeping_repo.live_workflows(db, organization_id=organization_id)
            ).items()
            if workflow.keeps_runs_for(threshold.days)
        }
        last_runs = await housekeeping_repo.last_workflow_runs(
            db, organization_id=organization_id, workflow_ids=list(published)
        )
        cutoff = rule_input.now - timedelta(days=threshold.days)
        found: list[Candidate] = []
        for workflow_id, workflow in sorted(published.items()):
            since = max(
                moment
                for moment in (
                    workflow.first_published,
                    last_runs.get(workflow_id),
                    workflow.retention_changed,
                )
                if moment is not None
            )
            if since > cutoff:
                continue
            found.append(
                Candidate(
                    resource_type="workflow",
                    resource_id=workflow_id,
                    reason_key="no_run",
                    params={"since": since.isoformat(), "days": (rule_input.now - since).days},
                )
            )
        return found


class UnpublishedWorkflowDraft:
    """A workflow never published nor run, older than the workflow threshold → suggest
    deleting it."""

    key = "workflow_no_history"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.workflow
        if not threshold.enabled:
            return []
        rows = await housekeeping_repo.unpublished_workflow_drafts(
            rule_input.db,
            organization_id=rule_input.organization_id,
            cutoff=rule_input.now - timedelta(days=threshold.days),
        )
        return [
            Candidate(
                resource_type="workflow",
                resource_id=workflow_id,
                reason_key="never_published",
                params={
                    "since": created_at.isoformat(),
                    "days": (rule_input.now - created_at).days,
                },
            )
            for workflow_id, created_at in rows
        ]
