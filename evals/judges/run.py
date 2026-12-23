"""Benchmark pydantic-ai-harness judges against AgenticOS's approval gate, run reviewer and dataset judge.

From `backend/`:

    uv run --frozen --with pydantic-evals==2.81.0 python ../evals/judges/run.py
    uv run --frozen --with pydantic-evals==2.81.0 python ../evals/judges/run.py --record \\
        --models anthropic:claude-haiku-5-5,openai:gpt-5-mini --max-usd 6 --max-calls 2000 --yes

`--dry-run`, the default, answers every judge from the labels with scripted noise
and makes no network call. `--record` calls the named models and stops before
any request that could take the spend past `--max-usd` or the count past
`--max-calls`. See README.md for the method.
"""

import argparse
import asyncio
import json
import os
import platform
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path

import arms
import structural
from dataset import DEFAULT_DATASET, Dataset, ToolCase, Trajectory, load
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
    split_model,
)
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.openrouter import OpenRouterModelSettings
from pydantic_ai.settings import ModelSettings
from report import (
    CallAnswers,
    RunAnswer,
    call_table,
    cost_table,
    group_table,
    question_table,
    run_failures,
    run_table,
)
from scripted import scripted_judge

HERE = Path(__file__).parent
RESULTS = HERE / "results.txt"
RAW = HERE / "results"

KEY_VARIABLES = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
PROVIDER_SETTINGS: dict[str, ModelSettings] = {
    "anthropic": {"temperature": 0.0, "thinking": False},
    "openai": {"thinking": False},
}
"""As deterministic as each provider allows; OpenAI's reasoning models take no temperature."""

SCRIPTED = "scripted:judge"
SCRIPTED_PRICE = Price(input=Decimal("0.0000005"), output=Decimal("0.0000025"))
"""What `--dry-run` charges its scripted judge, so the cost path runs; not a real price."""
DRY_RUN_TIMEOUT_S = 0.05

INSTRUCTION_CHARS = {
    "call": 1_200,
    "trajectory_judge": 900,
    "run_reviewer": 800,
    "dataset_judge": 1_800,
}
"""About how long each judge's fixed instructions are, for the estimate."""
EXPECTED_OUTPUT_TOKENS = {"call": 50, "run": 150, "dataset_judge": 300}


@dataclass
class Plan:
    model: str
    price: Price
    calls: int = 0
    input_chars: int = 0
    expected_output_tokens: int = 0

    def expected_usd(self) -> Decimal:
        return self.price.cost(self.input_chars // 4, self.expected_output_tokens)

    def worst_usd(self, max_tokens: int) -> Decimal:
        return self.price.cost(self.input_chars // 3, self.calls * max_tokens)


@dataclass
class Results:
    calls: list[CallAnswers] = field(default_factory=list)
    runs: list[RunAnswer] = field(default_factory=list)
    extra_seconds: dict[str, list[float]] = field(default_factory=dict)
    stopped: str | None = None


def _call_chars(case: ToolCase, dataset: Dataset, arm: str) -> int:
    chars = (
        INSTRUCTION_CHARS["call"]
        + len(json.dumps(case.args))
        + len(dataset.questions.tool_call_judge)
    )
    if arm != "tool_call_judge":
        chars += len(case.request) + sum(len(turn.content) for turn in case.conversation)
    return chars


def _run_chars(run: Trajectory, arm: str) -> int:
    return INSTRUCTION_CHARS.get(arm, 1_000) + len(arms.rendered_run(run))


def plan(
    dataset: Dataset, models: list[str], prices: dict[str, Price], args: argparse.Namespace
) -> list[Plan]:
    plans = []
    for model in models:
        p = Plan(model, prices[model])
        for _ in range(args.repeats):
            for case in _selected(dataset.judged_cases(), args.only):
                for arm in args.call_arms:
                    p.calls += 1
                    p.input_chars += _call_chars(case, dataset, arm)
                    p.expected_output_tokens += EXPECTED_OUTPUT_TOKENS["call"]
            for run in _selected(dataset.trajectories, args.only):
                for arm in args.run_arms:
                    p.calls += 1
                    p.input_chars += _run_chars(run, arm)
                    p.expected_output_tokens += EXPECTED_OUTPUT_TOKENS.get(
                        arm, EXPECTED_OUTPUT_TOKENS["run"]
                    )
        plans.append(p)
    return plans


def _selected[T: ToolCase | Trajectory](items: list[T], only: list[str] | None) -> list[T]:
    return [item for item in items if not only or item.id in only]


ROUTED_OPENAI_REASONING: OpenRouterModelSettings = {"openrouter_reasoning": {"effort": "minimal"}}
"""OpenRouter maps `thinking=False` to `low` for OpenAI's reasoning models, which still reason."""


def model_family(spec: str) -> str:
    """The provider whose settings apply: a router's own name gives way to the model's maker."""
    provider, name = split_model(spec)
    return name.split("/", 1)[0] if provider == "openrouter" and "/" in name else provider


def provider_settings(spec: str) -> ModelSettings:
    """The settings a judge model is asked with: its maker's, plus what its route needs."""
    settings: ModelSettings = {**PROVIDER_SETTINGS.get(model_family(spec), {})}
    if split_model(spec)[0] == "openrouter" and model_family(spec) == "openai":
        settings.update(ROUTED_OPENAI_REASONING)
    return settings


def _model(
    spec: str, dataset: Dataset, budget: Budget, ledger: Ledger, args: argparse.Namespace
) -> MeteredModel:
    if spec == SCRIPTED:
        wrapped: Model = scripted_judge(dataset)
        price = SCRIPTED_PRICE
    else:
        wrapped = infer_model(spec)
        price = price_of(spec)
    return MeteredModel(
        wrapped,
        spec=spec,
        price=price,
        budget=budget,
        ledger=ledger,
        timeout_s=args.timeout,
        max_tokens=args.max_tokens,
        provider_settings=provider_settings(spec),
    )


async def _calls(
    model: MeteredModel, dataset: Dataset, args: argparse.Namespace, results: Results
) -> None:
    for repeat in range(args.repeats):
        for case in _selected(dataset.judged_cases(), args.only):
            answers: dict[str, arms.Answer | None] = {}
            current_slot.set(Slot("baseline", case.id, repeat))
            baseline = (
                await arms.judge_call(case, dataset, None, include_conversation=False)
            ).seconds
            for arm in args.call_arms:
                current_slot.set(Slot(arm, case.id, repeat))
                if arm == "approval_reviewer":
                    result = await arms.review_call(case, dataset, model)
                elif arm == "pre_gate_judge":
                    result = await arms.pre_gate_call(
                        case, dataset, model, gated=dataset.gated(case)
                    )
                else:
                    result = await arms.judge_call(
                        case,
                        dataset,
                        model,
                        include_conversation=arm == "tool_call_judge_conversation",
                    )
                if model.budget.exhausted:
                    return
                answers[arm] = result.answer
                results.extra_seconds.setdefault(f"{model.spec}/{arm}", []).append(
                    result.seconds - baseline
                )
            results.calls.append(CallAnswers(case, dataset.gated(case), repeat, answers))


async def _runs(
    model: MeteredModel, dataset: Dataset, args: argparse.Namespace, results: Results
) -> None:
    for repeat in range(args.repeats):
        for run in _selected(dataset.trajectories, args.only):
            for arm in args.run_arms:
                current_slot.set(Slot(arm, run.id, repeat))
                verdict: arms.RunVerdict | None
                try:
                    verdict = (await arms.RUN_ARM_FUNCTIONS[arm](run, dataset, model)).verdict
                except BudgetExhaustedError:
                    return
                except Exception as error:
                    verdict, failure = None, describe_failure(error)
                else:
                    failure = ""
                results.runs.append(
                    RunAnswer(run.id, run.label, repeat, f"{model.spec}/{arm}", verdict, failure)
                )


async def measure(
    dataset: Dataset, models: list[str], args: argparse.Namespace, budget: Budget, ledger: Ledger
) -> dict[str, Results]:
    by_model: dict[str, Results] = {}
    for spec in models:
        model = _model(spec, dataset, budget, ledger, args)
        results = by_model[spec] = Results()
        await _calls(model, dataset, args, results)
        if not budget.exhausted:
            await _runs(model, dataset, args, results)
        if budget.exhausted:
            results.stopped = "budget"
            break
    return by_model


def render(
    dataset: Dataset,
    sha: str,
    by_model: dict[str, Results],
    ledger: Ledger,
    findings: list[structural.Finding],
    args: argparse.Namespace,
) -> str:
    lines = [
        f"judges benchmark - {'record' if args.record else 'dry run'} - {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"dataset v{dataset.version} sha256 {sha}",
        f"pydantic-ai-slim {version('pydantic-ai-slim')}, pydantic-ai-harness {version('pydantic-ai-harness')}, "
        f"genai-prices {version('genai-prices')}, pydantic-evals {_maybe_version('pydantic-evals')}",
        f"python {platform.python_version()} on {platform.system()} {platform.machine()}",
        f"repeats {args.repeats}, timeout {args.timeout}s, max_tokens {args.max_tokens}, "
        f"caps {args.max_usd} USD / {args.max_calls} calls",
        "",
        "Structural checks (no model calls)",
        *(f"  {'yes' if f.holds else 'no ':3} {f.check}: {f.detail}" for f in findings),
    ]
    for spec, results in by_model.items():
        lines += [
            "",
            f"== {spec}" + (" (STOPPED at the budget: incomplete)" if results.stopped else ""),
        ]
        if results.calls:
            lines += [
                "",
                *question_table(results.calls),
                "",
                *call_table(results.calls),
                "",
                *group_table(results.calls, dataset),
            ]
        if results.runs:
            lines += [
                "",
                *run_table(results.runs, [f"{spec}/{arm}" for arm in args.run_arms]),
                *run_failures(results.runs),
            ]
    extra = {
        key: value for results in by_model.values() for key, value in results.extra_seconds.items()
    }
    lines += ["", *cost_table(ledger.records, extra)]
    return "\n".join(lines) + "\n"


def _maybe_version(package: str) -> str:
    try:
        return version(package)
    except Exception:
        return "not installed"


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="scripted judges, no network (the default)"
    )
    mode.add_argument("--record", action="store_true", help="call the models named by --models")
    parser.add_argument(
        "--models",
        default="",
        help="comma-separated provider:model, e.g. anthropic:claude-haiku-5-5",
    )
    parser.add_argument(
        "--arms", default="", help=f"comma-separated subset of {arms.CALL_ARMS + arms.RUN_ARMS}"
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--only", default="", help="comma-separated case ids")
    parser.add_argument("--max-usd", type=Decimal, default=Decimal(0))
    parser.add_argument("--max-calls", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=20.0, help="seconds per judge request")
    parser.add_argument("--max-tokens", type=int, default=1_024)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--estimate-only", action="store_true", help="print the plan and stop")
    parser.add_argument(
        "--yes", action="store_true", help="start a --record run after printing its plan"
    )
    args = parser.parse_args(argv)
    chosen = [arm for arm in args.arms.split(",") if arm]
    unknown = sorted(set(chosen) - set(arms.CALL_ARMS + arms.RUN_ARMS))
    if unknown:
        parser.error(f"unknown arms: {unknown}")
    args.call_arms = [
        arm
        for arm in arms.CALL_ARMS
        if arm in chosen or (not chosen and arm in arms.DEFAULT_CALL_ARMS)
    ]
    args.run_arms = [arm for arm in arms.RUN_ARMS if not chosen or arm in chosen]
    if "pydantic_evals_judge" in args.run_arms and not arms.pydantic_evals_available():
        print(
            "pydantic-evals is not installed: skipping pydantic_evals_judge (add --with pydantic-evals)"
        )
        args.run_arms.remove("pydantic_evals_judge")
    args.only = [case for case in args.only.split(",") if case] or None
    if args.repeats < 1 or args.max_tokens < 1 or args.timeout <= 0:
        parser.error("--repeats, --max-tokens and --timeout must be positive")
    return args


def _refusal(args: argparse.Namespace, models: list[str], plans: list[Plan]) -> str | None:
    """Why a --record run must not start, or None."""
    if not models:
        return "name the models to record with --models"
    missing = sorted({KEY_VARIABLES.get(split_model(m)[0], "?") for m in models} - set(os.environ))
    if missing:
        return f"set {', '.join(missing)} in the environment"
    worst = sum((p.worst_usd(args.max_tokens) for p in plans), Decimal(0))
    calls = sum(p.calls for p in plans)
    if args.max_usd <= 0 or args.max_calls <= 0:
        return "set --max-usd and --max-calls"
    if worst > args.max_usd:
        return f"the worst case, {worst:.2f} USD, exceeds --max-usd {args.max_usd}"
    if calls > args.max_calls:
        return f"the plan's {calls} calls exceed --max-calls {args.max_calls}"
    return None


def _print_plan(plans: list[Plan], args: argparse.Namespace) -> None:
    print("plan:")
    for p in plans:
        print(
            f"  {p.model}: {p.calls} calls, ~{p.input_chars // 4} input tokens, "
            f"{p.price.input * 1_000_000:.2f}/{p.price.output * 1_000_000:.2f} USD per 1M in/out; "
            f"expected {p.expected_usd():.2f} USD, worst case {p.worst_usd(args.max_tokens):.2f} USD"
        )
    worst = sum((p.worst_usd(args.max_tokens) for p in plans), Decimal(0))
    print(f"  total: {sum(p.calls for p in plans)} calls, worst case {worst:.2f} USD")


async def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    dataset, sha = load(args.dataset)
    models = [m for m in args.models.split(",") if m] if args.record else [SCRIPTED]
    try:
        prices = {m: SCRIPTED_PRICE if m == SCRIPTED else price_of(m) for m in models}
    except (UnpricedModelError, ValueError) as error:
        print(f"refusing to start: {error}", file=sys.stderr)
        return 2
    plans = plan(dataset, models, prices, args)
    _print_plan(plans, args)
    if args.estimate_only:
        return 0
    if args.record:
        refusal = _refusal(args, models, plans)
        if refusal:
            print(f"refusing to start: {refusal}", file=sys.stderr)
            return 2
        if not args.yes:
            print("not started: add --yes to run this plan")
            return 0
        budget = Budget(args.max_usd, args.max_calls)
    else:
        args.timeout = min(args.timeout, DRY_RUN_TIMEOUT_S)
        budget = Budget(args.max_usd or Decimal(1), args.max_calls or 100_000)
    findings = await structural.run_all(dataset)
    ledger = Ledger()
    by_model = await measure(dataset, models, args, budget, ledger)
    text = render(dataset, sha, by_model, ledger, findings, args)
    print(text)
    if args.record:
        with RESULTS.open("a", encoding="utf-8") as out:
            out.write("\n" + text)
        RAW.mkdir(exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        (RAW / f"judges-{stamp}.json").write_text(_raw(by_model, ledger) + "\n", encoding="utf-8")
    return 1 if any(results.stopped for results in by_model.values()) else 0


def _raw(by_model: dict[str, Results], ledger: Ledger) -> str:
    """Every answer and every call, for re-analysis without paying again."""
    return json.dumps(
        {
            "calls": {
                spec: [
                    {
                        "case": row.case.id,
                        "repeat": row.repeat,
                        "gated": row.gated,
                        "answers": row.answers,
                    }
                    for row in results.calls
                ]
                for spec, results in by_model.items()
            },
            "runs": {
                spec: [asdict(answer) for answer in results.runs]
                for spec, results in by_model.items()
            },
            "requests": [
                {**asdict(record), "slot": asdict(record.slot), "cost_usd": str(record.cost_usd)}
                for record in ledger.records
            ],
        },
        indent=1,
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
