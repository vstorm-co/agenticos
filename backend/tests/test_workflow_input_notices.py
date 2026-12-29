"""A workflow waiting on a person tells them, on the channels they chose (#3938).
A step's approval and an agent step's question are both `workflow_input_requested`
notices: written for each recipient's own preferences rather than the console
alone, and worded so a chat or an email says which workflow waits.
"""

import dataclasses
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.db.models.notification import Notification, NotificationChannel, NotificationEventType
from app.schemas.notification import NotificationRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import context
from app.workflows.nodes import _approvals as approvals

pytestmark = pytest.mark.anyio
ORG = uuid.uuid4()
PERSON = uuid.uuid4()
WORKFLOW = uuid.uuid4()


def _dispatch(**changes: Any) -> context.DispatchContext:
    current = context.DispatchContext(
        organization_id=ORG,
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=Principal(
            user_id=PERSON,
            organization_id=ORG,
            active_member_role="member",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        resumed_agent_run_id=None,
        workflow_id=WORKFLOW,
        idempotency_key="node-key",
    )
    return dataclasses.replace(current, **changes)


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    writes: list[dict[str, Any]] = []

    async def write(**kwargs: Any) -> list[Any]:
        writes.append(kwargs)
        return []

    monkeypatch.setattr(
        approvals, "NotificationCenterService", lambda _db: SimpleNamespace(write=write)
    )
    monkeypatch.setattr(
        approvals.agent_repo, "get", AsyncMock(return_value=SimpleNamespace(name="Lead scorer"))
    )
    monkeypatch.setattr(
        approvals.workflow_repo,
        "get",
        AsyncMock(return_value=SimpleNamespace(name="Inbound leads")),
    )
    return writes


def _parked(*questions: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(), agent_id=uuid.uuid4(), paused_state={"questions": list(questions)}
    )


class TestAStepsApproval:
    async def test_is_its_own_kind_on_every_channel_the_approver_keeps_on(self, written):
        with context.dispatching_as(_dispatch()):
            await approvals.notify_approvers(MagicMock(), title="Send it?", approvers=[PERSON])
        (notice,) = written
        assert notice["event_type"] is NotificationEventType.WORKFLOW_INPUT_REQUESTED
        assert notice["channels"] is None
        assert notice["recipients"] == [PERSON]
        assert notice["summary"] == "Approval needed: Send it?"
        assert notice["render_context"] == {"approval_title": "Send it?"}

    @pytest.mark.security
    async def test_a_run_from_a_public_link_is_told_in_the_console_only(self, written):
        """Anyone with the link could otherwise mail and push approvers at the form's rate."""
        with context.dispatching_as(_dispatch(public_origin=True)):
            await approvals.notify_approvers(MagicMock(), title="Send it?", approvers=[PERSON])
        (notice,) = written
        assert notice["channels"] == {NotificationChannel.IN_APP}


class TestAnAgentStepsQuestion:
    async def test_tells_the_person_it_is_put_to_and_opens_the_workflow_run(self, written):
        current = _dispatch()
        run = _parked("ask-1")
        with context.dispatching_as(current):
            await approvals.notify_question(MagicMock(), run)
        (notice,) = written
        assert notice["recipients"] == [PERSON]
        assert notice["event_type"] is NotificationEventType.WORKFLOW_INPUT_REQUESTED
        assert notice["summary"] == "Lead scorer asks you a question in Inbound leads"
        assert (
            notice["context_url"]
            == f"/workflows/{WORKFLOW}/runs/{current.workflow_run_id}?org={ORG}"
        )
        assert notice["render_context"] == {
            "wording": "workflow_question",
            "agent_name": "Lead scorer",
            "workflow_name": "Inbound leads",
        }
        assert notice["use_savepoint"] is True
        assert "channels" not in notice

    async def test_a_new_question_on_the_same_run_is_a_new_notice(self, written):
        run = _parked("ask-1")
        with context.dispatching_as(_dispatch()):
            await approvals.notify_question(MagicMock(), run)
            await approvals.notify_question(MagicMock(), run)
            run.paused_state = {"questions": ["ask-2"]}
            await approvals.notify_question(MagicMock(), run)
        first, again, new = (notice["occurrence_id"] for notice in written)
        assert first == again
        assert new != first

    async def test_names_something_when_the_agent_or_workflow_is_gone(self, written, monkeypatch):
        monkeypatch.setattr(approvals.agent_repo, "get", AsyncMock(return_value=None))
        monkeypatch.setattr(approvals.workflow_repo, "get", AsyncMock(return_value=None))
        with context.dispatching_as(_dispatch()):
            await approvals.notify_question(MagicMock(), _parked("ask-1"))
        assert written[0]["summary"] == "An agent asks you a question in a workflow"
        assert written[0]["render_context"] == {}

    @pytest.mark.security
    @pytest.mark.parametrize(
        "changes",
        [
            {"public_origin": True},
            {
                "auth": Principal(
                    user_id=None,
                    organization_id=ORG,
                    active_member_role="member",
                    account_is_app_admin=False,
                    execution=Execution.REQUEST,
                    credential=Credential.SESSION,
                    impersonator_id=None,
                    key_scopes=None,
                    deployment_admin_granted=False,
                )
            },
            {"workflow_id": None},
        ],
    )
    async def test_nobody_is_told_where_nobody_may_answer(self, written, changes):
        with context.dispatching_as(_dispatch(**changes)):
            await approvals.notify_question(MagicMock(), _parked("ask-1"))
        assert written == []

    async def test_a_run_parked_on_no_question_tells_nobody(self, written):
        with context.dispatching_as(_dispatch()):
            await approvals.notify_question(MagicMock(), _parked())
        assert written == []


def _read(event_type: NotificationEventType, render_context: dict[str, Any]) -> NotificationRead:
    row = Notification(
        id=uuid.uuid4(),
        recipient_user_id=PERSON,
        organization_id=ORG,
        event_type=event_type.value,
        occurrence_id="x",
        summary="s",
        context_url=None,
        render_context=render_context,
        read_at=None,
        created_at=datetime.now(UTC),
    )
    return NotificationRead.from_row(row, strip_context_url=False)


def test_the_console_words_both_in_the_readers_language():
    approval = _read(NotificationEventType.WORKFLOW_INPUT_REQUESTED, {"approval_title": "Send it?"})
    question = _read(
        NotificationEventType.WORKFLOW_INPUT_REQUESTED,
        {"wording": "workflow_question", "agent_name": "Scorer", "workflow_name": "Leads"},
    )
    assert approval.params == {"approval_title": "Send it?"}
    assert question.wording_params == {
        "wording": "workflow_question",
        "agent_name": "Scorer",
        "workflow_name": "Leads",
    }
