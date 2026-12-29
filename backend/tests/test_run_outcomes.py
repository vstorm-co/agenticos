"""Outcomes reported for a run after it ended (#3959): the schema, the service and the routes."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.api import deps
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import OrgRoleName, Perm
from app.main import app
from app.schemas.run_outcome import RunOutcomeCreate
from app.services import run_outcome as module
from app.services.authz import PrincipalService
from app.services.outcome import OutcomeService
from app.services.run_outcome import RunOutcomeService
from app.services.authz.types import Principal, Execution, Credential

pytestmark = pytest.mark.anyio

ORG = uuid4()
PERSON = uuid4()
ENDED = datetime(2026, 12, 9, 10, tzinfo=UTC)


def _ctx(role: OrgRoleName = OrgRoleName.OPERATOR, **fields: object) -> Principal:
    fields = dict(fields)
    fields.setdefault("account_is_app_admin", False)
    fields.setdefault("execution", Execution.REQUEST)
    fields.setdefault("credential", Credential.SESSION)
    fields.setdefault("impersonator_id", None)
    fields.setdefault("key_scopes", None)
    fields.setdefault("deployment_admin_granted", False)
    return Principal(user_id=PERSON, organization_id=ORG, active_member_role=role.value, **fields)


def _run(*, ended_at: datetime | None = ENDED, status: str = "completed") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        agent_id=uuid4(),
        ended_at=ended_at,
        status=status,
        conversation_id=None,
        was_in_room=False,
        surface="web",
        source_room_ids=None,
    )


class TestTheLabel:
    @pytest.mark.parametrize(
        ("given", "stored"),
        [
            ("deal_won", "deal_won"),
            ("Deal Won!", "deal_won"),
            ("  reply - received ", "reply_received"),
        ],
    )
    def test_is_kept_as_a_slug(self, given: str, stored: str) -> None:
        assert RunOutcomeCreate(label=given, verdict="good").label == stored

    def test_needs_a_letter_or_digit(self) -> None:
        with pytest.raises(ValidationError, match="letter or digit"):
            RunOutcomeCreate(label="!!!", verdict="bad")

    def test_verdict_is_one_of_three(self) -> None:
        with pytest.raises(ValidationError):
            RunOutcomeCreate.model_validate({"label": "x", "verdict": "great"})


class TestReporting:
    @staticmethod
    async def _report(
        ctx: Principal,
        run: SimpleNamespace | None,
        data: RunOutcomeCreate,
        labels: frozenset[str] = frozenset(),
    ) -> AsyncMock:
        put = AsyncMock(return_value="report")
        get_run = AsyncMock(return_value=run)
        with (
            patch.object(module.agent_run_repo, "get_run", get_run),
            patch.object(module.run_outcome_repo, "labels", AsyncMock(return_value=set(labels))),
            patch.object(module.run_outcome_repo, "put", put),
        ):
            assert await RunOutcomeService(AsyncMock()).report(ctx, uuid4(), data) == "report"
        assert get_run.await_args.kwargs["for_update"] is True
        return put

    async def test_an_integration_reports_as_the_api(self) -> None:
        run = _run()
        observed = datetime(2026, 12, 9, 15, tzinfo=UTC)

        put = await self._report(
            _ctx(),
            run,
            RunOutcomeCreate(
                label="deal_won", verdict="good", value=Decimal("1200.5"), observed_at=observed
            ),
        )

        kwargs = put.await_args.kwargs
        assert kwargs["organization_id"] == ORG
        assert (kwargs["run_id"], kwargs["agent_id"]) == (run.id, run.agent_id)
        assert (kwargs["label"], kwargs["verdict"], kwargs["value"]) == (
            "deal_won",
            "good",
            Decimal("1200.5"),
        )
        assert (kwargs["source"], kwargs["reported_by_user_id"]) == ("api", PERSON)
        assert kwargs["observed_at"] == observed

    async def test_an_agents_tool_reports_as_the_tool(self) -> None:
        put = await self._report(
            _ctx(key_internal=True, source_run_id=uuid4()),
            _run(),
            RunOutcomeCreate(label="reply_bounced", verdict="bad", note=""),
        )

        assert put.await_args.kwargs["source"] == "tool"
        assert put.await_args.kwargs["note"] is None
        assert put.await_args.kwargs["observed_at"].tzinfo is UTC

    async def test_a_run_still_going_has_no_outcome_yet(self) -> None:
        with pytest.raises(BadRequestError, match="not ended"):
            await self._report(
                _ctx(), _run(ended_at=None), RunOutcomeCreate(label="x", verdict="bad")
            )

    @pytest.mark.parametrize("status", ["awaiting_approval", "awaiting_answer", "running"])
    async def test_a_parked_run_has_no_outcome_though_it_has_an_end_time(self, status) -> None:
        # #3959 review: a parked run carries `ended_at`, and resumes on the same row.
        with pytest.raises(BadRequestError, match="not ended"):
            await self._report(
                _ctx(), _run(status=status), RunOutcomeCreate(label="x", verdict="bad")
            )

    async def test_a_new_label_past_the_runs_limit_is_refused_and_a_held_one_replaced(
        self,
    ) -> None:
        full = frozenset(f"label_{at}" for at in range(module.MAX_OUTCOMES_PER_RUN))

        with pytest.raises(BadRequestError, match="as many outcomes") as refused:
            await self._report(
                _ctx(), _run(), RunOutcomeCreate(label="one_more", verdict="bad"), full
            )
        assert refused.value.details["max_outcomes"] == module.MAX_OUTCOMES_PER_RUN

        put = await self._report(
            _ctx(), _run(), RunOutcomeCreate(label="label_0", verdict="good"), full
        )
        assert put.await_args.kwargs["label"] == "label_0"

    async def test_another_organizations_run_reads_as_absent(self) -> None:
        with pytest.raises(NotFoundError):
            await self._report(_ctx(), None, RunOutcomeCreate(label="x", verdict="bad"))

    async def test_the_list_is_the_runs_own(self) -> None:
        run = _run()
        for_run = AsyncMock(return_value=["a", "b"])
        with (
            patch.object(module.agent_run_repo, "get_run", AsyncMock(return_value=run)),
            patch.object(module.run_outcome_repo, "for_run", for_run),
        ):
            assert await RunOutcomeService(AsyncMock()).list_for_run(_ctx(), run.id) == ["a", "b"]
        assert for_run.await_args.kwargs == {"organization_id": ORG}


@asynccontextmanager
async def _client(service: MagicMock, ctx: Principal) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    app.dependency_overrides[deps.get_run_outcome_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _report_row(run_id: object) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        run_id=run_id,
        agent_id=uuid4(),
        label="deal_won",
        verdict="good",
        value=Decimal("10.000000"),
        note=None,
        source="api",
        reported_by_user_id=PERSON,
        observed_at=ENDED,
        created_at=ENDED,
    )


class TestTheRoutes:
    async def test_a_report_is_answered_with_what_was_stored(self) -> None:
        run_id = uuid4()
        service = MagicMock(report=AsyncMock(return_value=_report_row(run_id)))

        async with _client(service, _ctx()) as client:
            response = await client.post(
                f"/api/v1/runs/{run_id}/outcomes", json={"label": "Deal won", "verdict": "good"}
            )

        assert response.status_code == 200, response.text
        assert response.json()["label"] == "deal_won"
        assert service.report.await_args.args[2].label == "deal_won"

    async def test_the_list_counts_what_it_holds(self) -> None:
        run_id = uuid4()
        service = MagicMock(list_for_run=AsyncMock(return_value=[_report_row(run_id)]))

        async with _client(service, _ctx()) as client:
            response = await client.get(f"/api/v1/runs/{run_id}/outcomes")

        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1

    async def test_reporting_needs_runs_view(self) -> None:
        service = MagicMock(report=AsyncMock())
        ctx = _ctx(OrgRoleName.MEMBER)
        assert not PrincipalService.holds(ctx, Perm.RUNS_VIEW)

        async with _client(service, ctx) as client:
            response = await client.post(
                f"/api/v1/runs/{uuid4()}/outcomes", json={"label": "x", "verdict": "bad"}
            )

        assert response.status_code == 403
        service.report.assert_not_awaited()

    @pytest.mark.parametrize(
        "scopes",
        [
            # The Read-only key preset: everything it holds is a view.
            frozenset({Perm.RUNS_VIEW, Perm.AGENTS_VIEW}),
            frozenset({Perm.AGENTS_RUN}),
        ],
    )
    async def test_reporting_needs_agents_run_beside_runs_view(
        self, scopes: frozenset[Perm]
    ) -> None:
        service = MagicMock(report=AsyncMock())

        async with _client(service, _ctx(key_scopes=scopes)) as client:
            response = await client.post(
                f"/api/v1/runs/{uuid4()}/outcomes", json={"label": "x", "verdict": "bad"}
            )

        assert response.status_code == 403
        service.report.assert_not_awaited()


@pytest.mark.security
async def test_inbox_still_counts_tool_approvals_when_the_workflow_queue_is_denied() -> None:
    with (
        patch("app.services.outcome.suggestion_repo.list_open", new=AsyncMock(return_value=[])),
        patch(
            "app.services.approvals.ApprovalService.list_approvals",
            new=AsyncMock(return_value=([], 2)),
        ),
        patch(
            "app.services.workflow_execution.approvals.WorkflowApprovalService.queue",
            new=AsyncMock(side_effect=AuthorizationError(message="No queue")),
        ),
    ):
        result = await OutcomeService(MagicMock()).inbox_items(_ctx())
    assert result.pending_approvals == 2
