"""The three decision steps: a typed question to Jev, answered with a confidence.
The model is a `FunctionModel` standing in for `TypeSafeModel`: it answers the
one output field the way Jev's adapter does, with the per-field confidence,
distribution and rubric position in `provider_details`. What is under test is
what the steps ask, what they hand on and which port they leave by - and every
way they refuse, before or instead of asking.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from app.core.secret_kinds import ApiKeySecret, SecretKind
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed
from app.workflows.nodes import _decide
from app.workflows.nodes._decide import DecisionConfig, DecisionInput, answer_schema, check_key
from app.workflows.nodes.decide_choose._handler import ChooseConfig
from app.workflows.nodes.decide_choose._handler import handle as choose
from app.workflows.nodes.decide_choose._handler import routes as choose_routes
from app.workflows.nodes.decide_score._handler import ScoreConfig
from app.workflows.nodes.decide_score._handler import handle as score
from app.workflows.nodes.decide_score._handler import routes as score_routes
from app.workflows.nodes.decide_yes_no._handler import handle as yes_no
from app.workflows.nodes.decide_yes_no._handler import routes as yes_no_routes

pytestmark = pytest.mark.anyio
KEY = uuid.uuid4()
BASE = {"question": "Is this urgent?", "secret_id": str(KEY)}
TEXT = DecisionInput(text="The site is down for every customer.")


class _Jev:
    """Answers the one field it is asked, and records what it was asked."""

    def __init__(self, answer: Any, *, confidence: float, **details: Any) -> None:
        self.answer = answer
        self.details = {"confidence": {"answer": confidence}, **details}
        self.asked: list[dict[str, Any]] = []
        self.texts: list[str] = []
        self.settings: list[dict[str, Any] | None] = []

    def model(self, name: str, api_key: str) -> FunctionModel:
        self.name, self.key = (name, api_key)

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.settings.append(info.model_settings)
            tool = info.output_tools[0]
            self.asked.append(tool.parameters_json_schema)
            self.texts += [
                str(part.content)
                for message in messages
                for part in getattr(message, "parts", [])
                if part.part_kind == "user-prompt"
            ]
            return ModelResponse(
                parts=[ToolCallPart(tool_name=tool.name, args={"answer": self.answer})],
                provider_details=self.details,
                model_name="jev-latest",
                usage=RequestUsage(input_tokens=1000),
            )

        return FunctionModel(respond, model_name="jev-latest")


def _dispatch() -> context.DispatchContext:
    return context.DispatchContext(
        organization_id=uuid.uuid4(),
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        resumed_agent_run_id=None,
    )


@pytest.fixture
def jev(monkeypatch: pytest.MonkeyPatch):
    """Install a Jev and a usable TypeSafe key; the key is `None` to take it away."""
    key = {"row": MagicMock(sealed_secret="sealed", key_version=1)}

    @asynccontextmanager
    async def session() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(_decide, "get_worker_db_context", session)
    monkeypatch.setattr(_decide, "assert_organization_within_budget", AsyncMock())
    from app.agents.capabilities.budget import BudgetScope, SpendLimit

    monkeypatch.setattr(
        _decide.budget,
        "provider_limits",
        AsyncMock(
            side_effect=lambda _db, *, organization_id, remaining: (
                []
                if remaining is None
                else [SpendLimit(scope=BudgetScope.RUN, limit_usd=remaining)]
            )
        ),
    )
    monkeypatch.setattr(_decide, "_usable_key", AsyncMock(side_effect=lambda *_a: key["row"]))
    monkeypatch.setattr(
        _decide, "unseal_kind", lambda *_a, **_k: ApiKeySecret(api_key="ts-key-1234")
    )

    def install(answer: Any, *, confidence: float = 0.9, **details: Any) -> _Jev:
        model = _Jev(answer, confidence=confidence, **details)
        monkeypatch.setattr(_decide, "model_factory", model.model)
        return model

    install.key = key
    return install


async def _ask(handle, config: DecisionConfig) -> Any:
    with context.dispatching_as(_dispatch()):
        return await handle(config, TEXT)


class TestYesOrNo:
    async def test_a_confident_yes_leaves_by_yes(self, jev):
        model = jev(True, confidence=0.92)
        result = await _ask(yes_no, DecisionConfig.model_validate(BASE))
        assert isinstance(result, Completed)
        assert result.output.model_dump() == {"answer": True, "confidence": 0.92, "unsure": False}
        assert yes_no_routes(result.output.model_dump()) == {"yes"}
        assert model.asked[0]["properties"]["answer"] == {
            "type": "boolean",
            "description": "Is this urgent?",
        }
        assert model.texts == [TEXT.text]
        assert (model.name, model.key) == ("jev-latest", "ts-key-1234")

    async def test_a_no_below_the_floor_is_unsure(self, jev):
        jev(False, confidence=0.3)
        result = await _ask(yes_no, DecisionConfig.model_validate(BASE))
        assert result.output.unsure is True
        assert yes_no_routes(result.output.model_dump()) == {"unsure"}
        assert yes_no_routes({"answer": False, "unsure": False}) == {"no"}
        assert yes_no_routes(None) == frozenset()


class TestChooseOne:
    CONFIG = {
        **BASE,
        "question": "Which team handles this?",
        "options": [{"value": "billing", "description": "Invoices and refunds"}, {"value": "tech"}],
    }

    async def test_the_pick_comes_with_its_distribution(self, jev):
        model = jev(
            "billing", confidence=0.8, probabilities={"answer": {"billing": 0.9, "tech": 0.1}}
        )
        result = await _ask(choose, ChooseConfig.model_validate(self.CONFIG))
        assert result.output.model_dump() == {
            "choice": "billing",
            "confidence": 0.8,
            "probabilities": {"billing": 0.9, "tech": 0.1},
            "unsure": False,
        }
        assert choose_routes(result.output.model_dump()) == {"out"}
        assert model.asked[0]["properties"]["answer"]["anyOf"] == [
            {"const": "billing", "description": "Invoices and refunds"},
            {"const": "tech"},
        ]

    async def test_an_unsure_pick_leaves_by_unsure(self, jev):
        jev("tech", confidence=0.2)
        result = await _ask(choose, ChooseConfig.model_validate(self.CONFIG))
        assert choose_routes(result.output.model_dump()) == {"unsure"}
        assert result.output.probabilities == {}
        assert choose_routes(None) == frozenset()

    def test_two_options_of_one_value_are_refused(self):
        with pytest.raises(ValidationError, match="same value"):
            ChooseConfig.model_validate({**BASE, "options": [{"value": "a"}, {"value": "a"}]})


class TestScore:
    CONFIG = {**BASE, "levels": ["not urgent", "soon", "now"]}

    async def test_the_score_is_the_nearest_level_and_says_where_between(self, jev):
        model = jev(2, confidence=0.7, scores={"answer": 1.8})
        result = await _ask(score, ScoreConfig.model_validate(self.CONFIG))
        assert result.output.model_dump() == {
            "score": 2,
            "position": 1.8,
            "confidence": 0.7,
            "unsure": False,
        }
        assert score_routes(result.output.model_dump()) == {"out"}
        assert model.asked[0]["properties"]["answer"]["anyOf"][0] == {
            "const": 0,
            "description": "not urgent",
        }

    async def test_a_score_with_no_position_reported_sits_on_its_level(self, jev):
        jev(1, confidence=0.1)
        result = await _ask(score, ScoreConfig.model_validate(self.CONFIG))
        assert (result.output.position, result.output.unsure) == (1.0, True)


class TestRefusals:
    @pytest.mark.parametrize("handle", [yes_no, choose, score])
    async def test_an_unconfigured_step_asks_nothing(self, handle, jev):
        model = jev(True)
        with context.dispatching_as(_dispatch()):
            result = await handle(None, None)
        assert isinstance(result, Failed) and result.error.code == "DECISION_NOT_CONFIGURED"
        assert model.asked == []

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("handle", "config"),
        [
            (yes_no, DecisionConfig.model_validate(BASE)),
            (choose, ChooseConfig.model_validate(TestChooseOne.CONFIG)),
            (score, ScoreConfig.model_validate(TestScore.CONFIG)),
        ],
        ids=["yes-no", "choose", "score"],
    )
    async def test_a_key_no_longer_usable_stops_the_step_before_it_asks(self, jev, handle, config):
        model = jev(True)
        jev.key["row"] = None
        result = await _ask(handle, config)
        assert isinstance(result, Failed) and result.error.code == "SECRET_NOT_USABLE"
        assert model.asked == []

    async def test_a_deployment_without_the_sdk_says_so(self, jev, monkeypatch):
        jev(True)

        def missing(*_args: Any) -> Any:
            raise ImportError("typesafe")

        monkeypatch.setattr(_decide, "model_factory", missing)
        result = await _ask(yes_no, DecisionConfig.model_validate(BASE))
        assert isinstance(result, Failed) and result.error.code == "DECISION_MODEL_UNAVAILABLE"

    async def test_a_model_that_does_not_answer_is_a_retryable_failure(self, jev, monkeypatch):
        jev(True)

        def broken(*_args: Any) -> FunctionModel:
            def respond(*_a: Any) -> ModelResponse:
                raise RuntimeError("503 https://api.typesafe.ai?key=ts-key-1234")

            return FunctionModel(respond)

        monkeypatch.setattr(_decide, "model_factory", broken)
        result = await _ask(yes_no, DecisionConfig.model_validate(BASE))
        assert isinstance(result, Failed) and result.error.code == "DECISION_FAILED"
        assert result.error.retryable is True
        assert "ts-key" not in str(result.error)


class TestTheKey:
    def _row(self, **fields: Any) -> MagicMock:
        return MagicMock(kind=SecretKind.API_KEY.value, purpose="typesafe", **fields)

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("row", "readable", "usable"),
        [
            ("typesafe", True, True),
            ("other-purpose", True, False),
            ("other-kind", True, False),
            ("missing", True, False),
            ("typesafe", False, False),
        ],
    )
    async def test_only_a_typesafe_api_key_the_caller_may_read_is_used(
        self, monkeypatch, row, readable, usable
    ):
        rows = {
            "typesafe": self._row(),
            "other-purpose": MagicMock(kind=SecretKind.API_KEY.value, purpose="openai"),
            "other-kind": MagicMock(kind=SecretKind.HTTP_CREDENTIAL.value, purpose="typesafe"),
            "missing": None,
        }
        monkeypatch.setattr(
            _decide.organization_secret_repo, "get", AsyncMock(return_value=rows[row])
        )
        monkeypatch.setattr(_decide, "_authorized", AsyncMock(return_value=readable))
        ctx = Principal(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        problems = await check_key(MagicMock(), ctx, DecisionConfig.model_validate(BASE))
        assert (problems == []) is usable
        if not usable:
            assert problems[0][0] == "secret_id"

    async def test_a_config_of_another_step_is_not_this_checks_to_judge(self):
        assert await check_key(MagicMock(), MagicMock(), MagicMock()) == []


def test_the_question_is_the_one_fields_description():
    assert answer_schema("Why?", {"type": "boolean"}) == {
        "type": "object",
        "properties": {"answer": {"type": "boolean", "description": "Why?"}},
        "required": ["answer"],
        "additionalProperties": False,
    }


@pytest.mark.parametrize(
    ("definition_id", "exclusive"),
    [
        ("decide.yes_no", True),
        ("decide.choose", True),
        ("decide.score", True),
        ("ai.classify", True),
        ("control.foreach", False),
    ],
)
def test_a_merge_may_rejoin_a_decision_steps_branches(definition_id, exclusive):
    """A decision or a classification takes exactly one of its ports per run, as
    `logic.if` does, so its branches are exclusive and a merge after them
    publishes; a loop's are not."""
    from app.workflows import _registry
    from app.workflows.graph.joins import branches_exclusively
    from app.workflows.graph.model import NodeInstance, NodePosition

    node = NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config={},
        layout=NodePosition(x=0, y=0),
    )
    assert branches_exclusively(node, _registry.get(definition_id, 1)) is exclusive


async def test_decisions_report_provider_spend_and_honor_remaining_workflow_funds(jev):
    from dataclasses import replace
    from decimal import Decimal

    model = jev(True)
    with context.dispatching_as(_dispatch()) as scope:
        result = await yes_no(DecisionConfig.model_validate(BASE), TEXT)
    assert isinstance(result, Completed)
    assert scope.cost == Decimal("0.000042")
    assert not scope.cost_is_partial
    assert len(model.asked) == 1
    with context.dispatching_as(replace(_dispatch(), budget_remaining=Decimal(0))) as blocked:
        result = await yes_no(DecisionConfig.model_validate(BASE), TEXT)
    assert isinstance(result, Failed)
    assert result.error.code == "BUDGET_EXCEEDED" and (not result.error.bypassable)
    assert blocked.cost == 0 and len(model.asked) == 1


@pytest.mark.security
async def test_an_exhausted_organization_budget_refuses_a_decision_before_the_provider(
    jev, monkeypatch
):
    from decimal import Decimal

    from app.agents.capabilities.budget import BudgetExceeded, BudgetScope

    model = jev(True)
    monkeypatch.setattr(
        _decide,
        "assert_organization_within_budget",
        AsyncMock(
            side_effect=BudgetExceeded(
                limit_usd=Decimal("1"), spent_usd=Decimal("1"), scope=BudgetScope.ORGANIZATION
            )
        ),
    )
    result = await _ask(yes_no, DecisionConfig.model_validate(BASE))
    assert isinstance(result, Failed) and result.error.code == "BUDGET_EXCEEDED"
    assert not result.error.bypassable and (not model.asked)


async def test_cancelling_a_decision_preserves_cancellation_and_marks_unknown_fees_partial(
    jev, monkeypatch
):
    import asyncio

    jev(True)

    async def cancelled(_messages, _info):
        raise asyncio.CancelledError()

    monkeypatch.setattr(_decide, "model_factory", lambda *_a: FunctionModel(cancelled))
    with context.dispatching_as(_dispatch()) as scope, pytest.raises(asyncio.CancelledError):
        await yes_no(DecisionConfig.model_validate(BASE), TEXT)
    assert scope.cost == 0 and scope.cost_is_partial


@pytest.mark.security
@pytest.mark.parametrize("late", [False, True])
async def test_a_decision_checks_the_shared_source_before_calling_typesafe(jev, monkeypatch, late):
    from app.repositories import conversation_repo

    model = jev(True)
    read = AsyncMock(side_effect=[False, True] if late else [True])
    monkeypatch.setattr(conversation_repo, "message_refusal", read)
    current = replace(_dispatch(), chat_source=context.ChatSource(uuid.uuid4(), uuid.uuid4()))
    with context.dispatching_as(current):
        result = await yes_no(DecisionConfig.model_validate(BASE), TEXT)
    assert isinstance(result, Failed)
    assert result.error.code == "AGENT_GUARDRAIL_BLOCKED"
    assert result.error.bypassable is False
    assert model.texts == []


async def test_native_profile_preserves_the_selected_model_settings(
    jev, monkeypatch: pytest.MonkeyPatch
):
    from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential

    model = jev(True)
    profile_id = uuid.uuid4()
    resolved = ModelRequestSpec(
        profile_id=profile_id,
        label="Native classifier",
        provider="typesafe",
        model="jev-1.14.0",
        params={"timeout": 12},
        credential=ResolvedCredential(
            provider="typesafe", secret=ApiKeySecret(api_key="test-key"), api="decisions"
        ),
        fallbacks=[],
    )
    monkeypatch.setattr(
        ModelRequestSpec, "build", lambda _self: model.model("jev-1.14.0", "test-key")
    )
    monkeypatch.setattr(
        _decide.ModelProfileService,
        "profile_for_organization",
        AsyncMock(return_value=MagicMock(provider="typesafe", api="decisions")),
    )
    resolve = AsyncMock(return_value=resolved)
    monkeypatch.setattr(_decide.ModelProfileService, "resolve", resolve)
    result = await _ask(
        yes_no, DecisionConfig(question="Is it urgent?", model_profile_id=profile_id)
    )
    assert isinstance(result, Completed)
    assert model.settings == [{"timeout": 12}]
    assert resolve.call_args.kwargs == {"profile_id": profile_id, "decision": True}


async def test_profile_validation_reports_unusable_or_conversational_models(monkeypatch):
    config = DecisionConfig(question="Urgent?", model_profile_id=uuid.uuid4())
    problems = AsyncMock(return_value=["Key missing"])
    monkeypatch.setattr(_decide.AgentRegistryService, "model_profile_problems", problems)
    assert await check_key(MagicMock(), _dispatch().auth, config) == [
        ("model_profile_id", "Key missing")
    ]
    problems.return_value = []
    profile = MagicMock(provider="openai", api=None)
    monkeypatch.setattr(
        _decide.ModelProfileService, "profile_for_organization", AsyncMock(return_value=profile)
    )
    assert await check_key(MagicMock(), _dispatch().auth, config) == [
        ("model_profile_id", "Select a native decision API profile")
    ]
    profile.api = "decisions"
    assert await check_key(MagicMock(), _dispatch().auth, config) == []


async def test_run_refuses_a_profile_changed_from_decision_to_chat(jev, monkeypatch):
    monkeypatch.setattr(
        _decide.ModelProfileService,
        "profile_for_organization",
        AsyncMock(return_value=MagicMock(provider="openai", api=None)),
    )
    result = await _ask(yes_no, DecisionConfig(question="Urgent?", model_profile_id=uuid.uuid4()))
    assert isinstance(result, Failed)
    assert result.error.code == "DECISION_MODEL_REQUIRED"


@pytest.mark.parametrize("fields", [{}, {"secret_id": KEY, "model_profile_id": uuid.uuid4()}])
def test_a_decision_chooses_exactly_one_credential_source(fields):
    with pytest.raises(ValidationError, match="not both"):
        DecisionConfig(question="Urgent?", **fields)


async def test_a_removed_decision_profile_is_a_workflow_refusal(jev, monkeypatch):
    from app.core.exceptions import NotFoundError

    monkeypatch.setattr(
        _decide.ModelProfileService,
        "profile_for_organization",
        AsyncMock(side_effect=NotFoundError(message="Classifier removed")),
    )
    result = await _ask(yes_no, DecisionConfig(question="Urgent?", model_profile_id=uuid.uuid4()))
    assert isinstance(result, Failed)
    assert result.error.message == "Classifier removed"
