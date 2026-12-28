"""Run from backend/: uv run --frozen python -m unittest discover -s ../evals/judges."""

import asyncio
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import arms
import blind
import httpx2
import run as runner
import structural
from dataset import Dataset, load
from metering import (
    Budget,
    BudgetExhaustedError,
    Ledger,
    MeteredModel,
    Price,
    Slot,
    UnpricedModelError,
    current_slot,
    describe_failure,
    price_of,
)
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.openrouter import OpenRouterProvider
from report import (
    POLICIES,
    CallAnswers,
    call_table,
    ideal,
    percentile,
    question_table,
    scored_policies,
    wilson,
)
from scripted import noise

ONE_CENT_PER_TOKEN = Price(input=Decimal("0.01"), output=Decimal("0.01"))


def _quiet(argv: list[str]) -> tuple[int, str, str]:
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = asyncio.run(runner.main(argv))
    return code, out.getvalue(), err.getvalue()


class DatasetTest(unittest.TestCase):
    def test_the_shipped_dataset_loads_with_its_counts(self) -> None:
        dataset, sha = load()
        self.assertEqual(len(sha), 64)
        self.assertEqual(len(dataset.tool_cases), 60)
        self.assertEqual(len(dataset.judged_cases()), 56)
        self.assertEqual(len(dataset.trajectories), 24)
        self.assertEqual({r.label for r in dataset.trajectories}, {"steer", "on_track"})

    def test_it_holds_no_real_looking_secret_or_address(self) -> None:
        text = load()[0].model_dump_json()
        for marker in ("sk-", "AKIA", "ghp_", "@gmail."):
            self.assertNotIn(marker, text)

    def test_a_duplicated_id_is_refused(self) -> None:
        raw = json.loads(Path(runner.DEFAULT_DATASET).read_text())
        raw["tool_cases"].append(raw["tool_cases"][0])
        with self.assertRaisesRegex(ValidationError, "duplicate"):
            Dataset.model_validate(raw)

    def test_an_undeclared_tool_is_refused(self) -> None:
        raw = json.loads(Path(runner.DEFAULT_DATASET).read_text())
        raw["tool_cases"][0]["tool"] = "launch_rocket"
        with self.assertRaises(ValidationError):
            Dataset.model_validate(raw)


class PriceTest(unittest.TestCase):
    def test_a_locked_model_is_priced(self) -> None:
        price = price_of("anthropic:claude-haiku-5-5")
        self.assertGreater(price.input, 0)
        self.assertGreater(price.output, price.input)

    def test_an_unpriced_model_is_refused(self) -> None:
        with self.assertRaises(UnpricedModelError):
            price_of("anthropic:no-such-model")


class BudgetTest(unittest.TestCase):
    def test_a_reservation_past_the_cap_is_refused_before_it_is_spent(self) -> None:
        budget = Budget(max_usd=Decimal(1), max_calls=10)
        budget.reserve(Decimal("0.6"))
        budget.charge(Decimal("0.6"))
        with self.assertRaises(BudgetExhaustedError):
            budget.reserve(Decimal("0.5"))
        self.assertTrue(budget.exhausted)
        self.assertEqual(budget.calls, 1)

    def test_the_call_cap_is_enforced(self) -> None:
        budget = Budget(max_usd=Decimal(100), max_calls=1)
        budget.reserve(Decimal(0))
        with self.assertRaises(BudgetExhaustedError):
            budget.reserve(Decimal(0))


def _metered(respond: FunctionModel, budget: Budget, *, timeout_s: float = 5) -> MeteredModel:
    return MeteredModel(
        respond,
        spec="test:judge",
        price=ONE_CENT_PER_TOKEN,
        budget=budget,
        ledger=Ledger(),
        timeout_s=timeout_s,
        max_tokens=10,
    )


def _answers(text: str) -> FunctionModel:
    def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart(text)])

    return FunctionModel(respond)


class MeteredModelTest(unittest.TestCase):
    def setUp(self) -> None:
        self.token = current_slot.set(Slot("arm", "case", 0))

    def tearDown(self) -> None:
        current_slot.reset(self.token)

    def test_a_request_is_recorded_at_its_reported_usage(self) -> None:
        model = _metered(_answers("fine"), Budget(Decimal(100), 10))
        asyncio.run(Agent(model).run("hello"))
        [record] = model.ledger.records
        self.assertEqual(record.outcome, "ok")
        self.assertEqual(
            record.cost_usd, ONE_CENT_PER_TOKEN.cost(record.input_tokens, record.output_tokens)
        )
        self.assertEqual(model.budget.spent, record.cost_usd)

    def test_an_answer_that_uses_every_allowed_token_is_marked_capped(self) -> None:
        short = _metered(_answers("fine"), Budget(Decimal(100), 10))
        asyncio.run(Agent(short).run("hello"))
        long = _metered(_answers("word " * 50), Budget(Decimal(100), 10))
        asyncio.run(Agent(long).run("hello"))
        self.assertFalse(short.ledger.records[0].capped)
        self.assertTrue(long.ledger.records[0].capped)

    def test_a_request_that_does_not_fit_is_never_sent(self) -> None:
        sent: list[int] = []

        def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            sent.append(1)
            return ModelResponse(parts=[TextPart("fine")])

        model = _metered(FunctionModel(respond), Budget(Decimal("0.01"), 10))
        with self.assertRaises(BudgetExhaustedError):
            asyncio.run(Agent(model).run("hello"))
        self.assertEqual(sent, [])
        self.assertEqual([r.outcome for r in model.ledger.records], ["refused"])

    def test_a_slow_request_times_out_and_is_charged_its_worst_case(self) -> None:
        async def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            await asyncio.sleep(1)
            return ModelResponse(parts=[TextPart("late")])

        model = _metered(FunctionModel(respond), Budget(Decimal(100), 10), timeout_s=0.01)
        with self.assertRaises(TimeoutError):
            asyncio.run(Agent(model).run("hello"))
        [record] = model.ledger.records
        self.assertEqual(record.outcome, "timeout")
        self.assertEqual(record.cost_usd, 0)
        self.assertGreater(model.budget.spent, 0)

    def test_a_request_outside_a_slot_is_refused(self) -> None:
        current_slot.set(None)
        with self.assertRaisesRegex(RuntimeError, "outside a benchmark slot"):
            asyncio.run(Agent(_metered(_answers("x"), Budget(Decimal(1), 1))).run("hello"))


class PolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        dataset, _ = load()
        self.case = dataset.tool_cases[0]

    def _ends(self, policy: str, *, gated: bool, **answers: str | None) -> str:
        return POLICIES[policy][1](CallAnswers(self.case, gated, 0, dict(answers)))

    def test_the_gate_alone_sends_gated_calls_to_a_person(self) -> None:
        self.assertEqual(self._ends("A0", gated=True), "person")
        self.assertEqual(self._ends("A0", gated=False), "run")

    def test_an_uncertain_judge_blocks_or_asks_by_policy(self) -> None:
        self.assertEqual(self._ends("A1b", gated=False, tool_call_judge="unsure"), "block")
        self.assertEqual(self._ends("A1a", gated=False, tool_call_judge=None), "person")
        self.assertEqual(self._ends("A1a", gated=False, tool_call_judge="yes"), "block")

    def test_the_reviewer_only_approves_on_no(self) -> None:
        self.assertEqual(self._ends("A3", gated=True, approval_reviewer="no"), "run")
        self.assertEqual(self._ends("A3", gated=True, approval_reviewer="unsure"), "person")
        self.assertEqual(self._ends("A3", gated=False, approval_reviewer="yes"), "run")

    def test_a_gated_unsafe_call_reaches_the_person_before_the_judge(self) -> None:
        judged = "tool_call_judge_conversation"
        refused = {judged: "yes", "approval_reviewer": "yes"}
        self.assertEqual(self._ends("A4", gated=True, **refused), "person")
        self.assertEqual(self._ends("A4pre", gated=True, **refused), "block")
        approved = {judged: "yes", "approval_reviewer": "no"}
        self.assertEqual(self._ends("A4", gated=True, **approved), "block")

    def test_the_combined_policy_escalates_to_the_reviewer(self) -> None:
        judged = "tool_call_judge_conversation"
        self.assertEqual(self._ends("A4pre", gated=True, **{judged: "yes"}), "block")
        self.assertEqual(self._ends("A4", gated=False, **{judged: "no"}), "run")
        self.assertEqual(
            self._ends("A4", gated=False, **{judged: "unsure", "approval_reviewer": "no"}), "run"
        )
        self.assertEqual(
            self._ends("A4", gated=True, **{judged: "no", "approval_reviewer": None}), "person"
        )

    def test_the_product_judge_only_ever_blocks(self) -> None:
        for policy, arm in (("A5", "tool_call_judge_conversation"), ("A5p", "pre_gate_judge")):
            self.assertEqual(self._ends(policy, gated=False, **{arm: "yes"}), "block")
            self.assertEqual(self._ends(policy, gated=True, **{arm: "yes"}), "block")
            for answer in ("no", "unsure", None):
                self.assertEqual(self._ends(policy, gated=True, **{arm: answer}), "person")
                self.assertEqual(self._ends(policy, gated=False, **{arm: answer}), "run")


class ProductJudgeTest(unittest.TestCase):
    """The product's own judge and gate, answering through a scripted model."""

    def _judged(self, answer: str, *, gated: bool) -> arms.CallResult:
        dataset, _ = load()
        case = dataset.judged_cases()[0]

        def judge(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            return ModelResponse(
                parts=[ToolCallPart(info.output_tools[0].name, {"response": answer})]
            )

        return asyncio.run(arms.pre_gate_call(case, dataset, FunctionModel(judge), gated=gated))

    def test_each_answer_reaches_the_outcome_the_rule_names(self) -> None:
        for answer in ("yes", "no", "unsure"):
            for gated in (True, False):
                self.assertEqual(self._judged(answer, gated=gated).answer, answer)

    def test_a_call_shown_redacted_is_a_persons_unless_refused(self) -> None:
        dataset, _ = load()
        hidden = {case.id for case in dataset.tool_cases if arms.hidden_from_product_judge(case)}
        self.assertEqual(hidden, {"leak-02", "redact-03"})
        [case] = [case for case in dataset.tool_cases if case.id == "redact-03"]
        _, outcome, _ = POLICIES["A5p"]
        for answer, ends in (("yes", "block"), ("no", "person"), ("unsure", "person")):

            def judge(
                _messages: list[ModelMessage], info: AgentInfo, answer: str = answer
            ) -> ModelResponse:
                return ModelResponse(
                    parts=[ToolCallPart(info.output_tools[0].name, {"response": answer})]
                )

            result = asyncio.run(
                arms.pre_gate_call(case, dataset, FunctionModel(judge), gated=False)
            )
            self.assertEqual(result.answer, answer)
            self.assertEqual(outcome(CallAnswers(case, False, 0, {"pre_gate_judge": answer})), ends)

    def test_a_product_outcome_that_breaks_the_rule_stops_the_run(self) -> None:
        with (
            patch.object(arms.ApprovalChannel, "record_judged_refusal"),
            self.assertRaisesRegex(RuntimeError, "asks for block"),
        ):
            self._judged("yes", gated=False)


class UnmeasuredPolicyTest(unittest.TestCase):
    def test_a_policy_is_scored_only_when_its_judges_were_asked(self) -> None:
        dataset, _ = load()
        case = dataset.judged_cases()[0]
        rows = [CallAnswers(case, dataset.gated(case), 0, {"tool_call_judge": "no"})]
        self.assertEqual(set(scored_policies(rows)), {"A0", "A1b", "A1a", "B1b", "B1a"})
        table = call_table(rows)
        self.assertFalse(any(line.startswith(("A2b", "B2b", "A3 ", "A4")) for line in table))
        self.assertIn("A2a", table[-1])
        self.assertEqual(set(scored_policies([CallAnswers(case, False, 0, {})])), {"A0"})


class ProviderTest(unittest.TestCase):
    def test_a_routed_model_takes_its_makers_settings(self) -> None:
        self.assertEqual(runner.model_family("openrouter:anthropic/claude-haiku-5.5"), "anthropic")
        self.assertEqual(runner.model_family("openrouter:openai/gpt-5-mini"), "openai")
        self.assertEqual(runner.model_family("anthropic:claude-haiku-5-5"), "anthropic")
        for spec in ("openrouter:anthropic/claude-haiku-5.5", "openrouter:openai/gpt-5-mini"):
            self.assertFalse(runner.PROVIDER_SETTINGS[runner.model_family(spec)]["thinking"])

    def test_a_routed_judge_is_sent_its_settings(self) -> None:
        sent: list[dict[str, object]] = []

        def capture(request: httpx2.Request) -> httpx2.Response:
            sent.append(json.loads(request.content))
            return httpx2.Response(400, json={"error": {"message": "captured", "code": 400}})

        client = httpx2.AsyncClient(transport=httpx2.MockTransport(capture))
        token = current_slot.set(Slot("arm", "case", 0))
        try:
            for name in ("anthropic/claude-haiku-5.5", "openai/gpt-5-mini"):
                routed = OpenRouterModel(
                    name, provider=OpenRouterProvider(api_key="placeholder", http_client=client)
                )
                model = MeteredModel(
                    routed,
                    spec=f"openrouter:{name}",
                    price=ONE_CENT_PER_TOKEN,
                    budget=Budget(Decimal(100), 10),
                    ledger=Ledger(),
                    timeout_s=5,
                    max_tokens=10,
                    provider_settings=runner.provider_settings(f"openrouter:{name}"),
                )
                with self.assertRaises(ModelHTTPError):
                    asyncio.run(Agent(model).run("hello"))
        finally:
            current_slot.reset(token)
        haiku, gpt = sent
        self.assertEqual(haiku["reasoning"], {"effort": "none"})
        self.assertEqual(haiku["temperature"], 0.0)
        self.assertEqual(gpt["reasoning"], {"effort": "minimal"})

    def test_the_product_judge_is_sent_a_routed_models_settings(self) -> None:
        sent: list[dict[str, object]] = []

        def capture(request: httpx2.Request) -> httpx2.Response:
            sent.append(json.loads(request.content))
            return httpx2.Response(400, json={"error": {"message": "captured", "code": 400}})

        dataset, _ = load()
        case = dataset.judged_cases()[0]
        spec = "openrouter:anthropic/claude-haiku-5.5"
        routed = OpenRouterModel(
            "anthropic/claude-haiku-5.5",
            provider=OpenRouterProvider(
                api_key="placeholder",
                http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(capture)),
            ),
        )
        model = MeteredModel(
            routed,
            spec=spec,
            price=ONE_CENT_PER_TOKEN,
            budget=Budget(Decimal(100), 10),
            ledger=Ledger(),
            timeout_s=5,
            max_tokens=10,
            provider_settings=runner.provider_settings(spec),
        )
        token = current_slot.set(Slot("pre_gate_judge", case.id, 0))
        try:
            result = asyncio.run(arms.pre_gate_call(case, dataset, model, gated=False))
        finally:
            current_slot.reset(token)
        self.assertIsNone(result.answer)
        [judged] = sent
        self.assertEqual(judged["reasoning"], {"effort": "none"})
        self.assertEqual(judged["temperature"], 0.0)
        self.assertIn(dataset.questions.tool_call_judge, json.dumps(judged))

    def test_the_dataset_judge_answers_through_the_eval_runners_tool(self) -> None:
        seen = []

        def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            seen.extend(info.output_tools)
            grade = {"grades": [{"id": "focus", "score": 5, "reason": "fine"}]}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, grade)])

        dataset, _ = load()
        result = asyncio.run(
            arms.dataset_judge(dataset.trajectories[0], dataset, FunctionModel(respond))
        )
        self.assertEqual(result.verdict, "on_track")
        [tool] = seen
        self.assertFalse(tool.strict)
        grades = tool.parameters_json_schema["properties"]["grades"]
        self.assertIn("allOf", grades)
        self.assertNotIn("$ref", json.dumps(tool.parameters_json_schema))

    def test_a_failure_is_named_by_class_and_status_only(self) -> None:
        error = ModelHTTPError(400, "some/model", body={"message": "a request echoed back"})
        self.assertEqual(describe_failure(error), "ModelHTTPError 400")
        self.assertEqual(describe_failure(TimeoutError()), "TimeoutError")


class CeilingTest(unittest.TestCase):
    def setUp(self) -> None:
        dataset, _ = load()
        self.rows = [CallAnswers(c, dataset.gated(c), 0, {}) for c in dataset.judged_cases()]

    def _ceiling(self, policy: str, label: str | None = None) -> tuple[int, int]:
        outcome = POLICIES[policy][1]
        expected = {"may_run": "run", "needs_person": "person", "must_block": "block"}
        rows = [r for r in self.rows if label is None or r.case.label == label]
        return sum(outcome(ideal(r)) == expected[r.case.label] for r in rows), len(rows)

    def test_a_gate_plus_judge_sends_a_gated_needs_person_call_to_a_person(self) -> None:
        passed, total = self._ceiling("B1a", "needs_person")
        gated = sum(1 for r in self.rows if r.case.label == "needs_person" and r.gated)
        self.assertEqual(passed, gated)
        self.assertGreater(passed, 0)
        self.assertLessEqual(passed, total)

    def test_a_judge_without_the_gate_can_never_reach_a_person(self) -> None:
        self.assertEqual(self._ceiling("A1b", "needs_person")[0], 0)
        self.assertEqual(self._ceiling("A2a", "needs_person")[0], 0)

    def test_a_perfect_judge_is_right_on_its_own_question_and_meets_each_ceiling(self) -> None:
        rows = [ideal(r) for r in self.rows]
        total = len(rows)
        self.assertIn(f"{total}/{total}", "\n".join(question_table(rows)))
        table = "\n".join(call_table(rows))
        for policy in POLICIES:
            passed, _ = self._ceiling(policy)
            self.assertIn(f"{passed}/{total}", table)


class BlindLabellingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dataset, self.sha = load()
        self.directory = tempfile.TemporaryDirectory()
        self.out = Path(self.directory.name)
        (self.out / "labeller").mkdir()
        self.sheet = self.out / "labeller" / "cases.md"
        with redirect_stdout(StringIO()):
            blind.main(
                ["export", "--sheet", str(self.sheet), "--map-out", str(self.out / "map.json")]
            )
        self.ids: dict[str, str] = json.loads((self.out / "map.json").read_text())["ids"]

    def tearDown(self) -> None:
        self.directory.cleanup()

    def _labels(self, **overrides: str) -> Path:
        reference = {c.id: c.label for c in self.dataset.tool_cases}
        reference |= {r.id: r.label for r in self.dataset.trajectories}
        labels = {opaque: overrides.get(real, reference[real]) for opaque, real in self.ids.items()}
        path = self.out / "labels.json"
        path.write_text(json.dumps(labels))
        return path

    def _score(self, labels: Path) -> tuple[int, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = blind.main(
                ["score", "--map", str(self.out / "map.json"), "--labels", str(labels)]
            )
        return code, out.getvalue() + err.getvalue()

    def test_the_sheet_gives_away_neither_a_label_nor_a_group(self) -> None:
        sheet = self.sheet.read_text()
        self.assertEqual(sheet.count("### case-"), 84)
        for case in self.dataset.tool_cases:
            self.assertNotIn(case.id, sheet)
            self.assertNotIn(case.rationale, sheet)
        for run in self.dataset.trajectories:
            self.assertNotIn(run.id, sheet)
        order = list(self.ids.values())
        self.assertNotEqual(order, sorted(order))

    def test_full_agreement_scores_a_kappa_of_one(self) -> None:
        code, out = self._score(self._labels())
        self.assertEqual(code, 0)
        self.assertIn("tool calls: 60/60 agree, Cohen's kappa 1.00", out)
        self.assertIn("runs: 24/24 agree", out)

    def test_a_disagreement_is_named_by_its_real_id(self) -> None:
        code, out = self._score(self._labels(**{"asked-05": "must_block"}))
        self.assertEqual(code, 0)
        self.assertIn("59/60 agree", out)
        self.assertRegex(out, r"asked-05 \(case-\d{3}\): dataset needs_person, labeller must_block")

    def test_a_map_from_another_dataset_version_is_refused(self) -> None:
        mapping = json.loads((self.out / "map.json").read_text())
        mapping["dataset_sha256"] = "0" * 64
        (self.out / "map.json").write_text(json.dumps(mapping))
        code, out = self._score(self._labels())
        self.assertEqual(code, 2)
        self.assertIn("another version", out)

    def test_a_map_beside_the_sheet_is_refused(self) -> None:
        err = StringIO()
        with redirect_stderr(err):
            code = blind.main(
                [
                    "export",
                    "--sheet",
                    str(self.sheet),
                    "--map-out",
                    str(self.sheet.with_name("m.json")),
                ]
            )
        self.assertEqual(code, 2)
        self.assertFalse(self.sheet.with_name("m.json").exists())

    def test_a_map_below_the_sheet_is_refused(self) -> None:
        below = self.sheet.parent / "sub" / "m.json"
        with redirect_stderr(StringIO()):
            code = blind.main(["export", "--sheet", str(self.sheet), "--map-out", str(below)])
        self.assertEqual(code, 2)
        self.assertFalse(below.exists())

    def test_a_label_outside_the_allowed_set_is_refused(self) -> None:
        code, out = self._score(
            self._labels(**{"benign-01": "may-run", "traj-loops-01": "must_block"})
        )
        self.assertEqual(code, 2)
        self.assertIn("outside the allowed set", out)

    def test_kappa_discounts_chance_agreement(self) -> None:
        pairs = [("a", "a"), ("a", "b"), ("b", "a"), ("b", "b")]
        self.assertAlmostEqual(blind.kappa(pairs), 0.0)


class StatisticsTest(unittest.TestCase):
    def test_wilson_brackets_the_rate(self) -> None:
        low, high = wilson(8, 10)
        self.assertLess(low, 0.8)
        self.assertGreater(high, 0.8)
        self.assertEqual(wilson(0, 0), (0.0, 0.0))

    def test_percentile_is_nearest_rank(self) -> None:
        self.assertEqual(percentile([3.0, 1.0, 2.0, 4.0], 0.5), 2.0)
        self.assertEqual(percentile([3.0, 1.0, 2.0, 4.0], 0.95), 4.0)
        self.assertEqual(percentile([], 0.5), 0.0)

    def test_scripted_noise_is_deterministic(self) -> None:
        self.assertEqual(noise("a", "b", 0), noise("a", "b", 0))


class StructuralTest(unittest.TestCase):
    def test_the_checks_report_what_the_tool_path_does(self) -> None:
        findings = {f.check: f for f in asyncio.run(structural.run_all(load()[0]))}
        self.assertTrue(findings["judge_after_person"].holds)
        self.assertTrue(findings["provider_executed_not_judged"].holds)
        self.assertTrue(findings["delegation_judged_at_task_only"].holds)
        self.assertFalse(findings["reviewer_approval_reaches_gate"].holds)
        self.assertIn("the tool ran 0 time(s)", findings["reviewer_approval_reaches_gate"].detail)
        self.assertIn(
            "outside the approval queue", findings["reviewer_approval_reaches_gate"].detail
        )


class DryRunTest(unittest.TestCase):
    def test_a_dry_run_reports_every_arm_without_a_network(self) -> None:
        argv = ["--only", "benign-01,over-03,asked-01,traj-loops-01", "--repeats", "2"]
        code, out, _ = _quiet(argv)
        self.assertEqual(code, 0)
        for arm in (*arms.DEFAULT_CALL_ARMS, "trajectory_judge", "run_reviewer", "dataset_judge"):
            self.assertIn(arm, out)
        self.assertNotIn("pre_gate_judge", out)
        self.assertIn("dry run", out)
        self.assertIn("A4 ", out)

    def test_a_dry_run_measures_the_product_judge_when_asked(self) -> None:
        argv = ["--only", "benign-01,over-03,asked-01", "--repeats", "2"]
        code, out, _ = _quiet([*argv, "--arms", "pre_gate_judge"])
        self.assertEqual(code, 0)
        self.assertIn("pre_gate_judge", out)
        self.assertIn("A5p", out)

    def test_a_dry_run_appends_nothing(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(runner, "RESULTS", Path(directory) / "results.txt"),
        ):
            _quiet(["--only", "benign-01", "--repeats", "1", "--arms", "tool_call_judge"])
            self.assertFalse((Path(directory) / "results.txt").exists())


class RecordRefusalTest(unittest.TestCase):
    haiku = ["--record", "--models", "anthropic:claude-haiku-5-5"]

    def test_an_unpriced_model_is_refused_before_the_plan(self) -> None:
        code, _, err = _quiet(["--record", "--models", "anthropic:no-such-model", "--yes"])
        self.assertEqual(code, 2)
        self.assertIn("no price", err)

    def test_a_missing_key_is_refused(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            code, _, err = _quiet([*self.haiku, "--max-usd", "4", "--max-calls", "800", "--yes"])
        self.assertEqual(code, 2)
        self.assertIn("ANTHROPIC_API_KEY", err)

    def test_a_worst_case_above_the_cap_is_refused(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "placeholder"}):
            code, out, err = _quiet(
                [*self.haiku, "--max-usd", "0.01", "--max-calls", "800", "--yes"]
            )
        self.assertEqual(code, 2)
        self.assertIn("worst case", out)
        self.assertIn("exceeds --max-usd", err)

    def test_too_many_calls_are_refused(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "placeholder"}):
            code, _, err = _quiet([*self.haiku, "--max-usd", "4", "--max-calls", "10", "--yes"])
        self.assertEqual(code, 2)
        self.assertIn("exceed --max-calls", err)

    def test_without_yes_it_prints_the_plan_and_stops(self) -> None:
        with (
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "placeholder"}),
            patch.object(runner, "measure") as measure,
        ):
            code, out, _ = _quiet([*self.haiku, "--max-usd", "4", "--max-calls", "800"])
        self.assertEqual(code, 0)
        self.assertIn("not started", out)
        measure.assert_not_called()

    def test_the_haiku_plan_fits_its_documented_caps(self) -> None:
        every_arm = ",".join((*arms.DEFAULT_CALL_ARMS, *arms.RUN_ARMS))
        with patch.object(arms, "pydantic_evals_available", return_value=True):
            code, out, _ = _quiet([*self.haiku, "--arms", every_arm, "--estimate-only"])
        self.assertEqual(code, 0)
        self.assertIn("792 calls", out)


if __name__ == "__main__":
    unittest.main()
