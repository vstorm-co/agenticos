"""Blind labelling: export the cases without labels, then score a second labeller against them.

From `backend/`:

    uv run --frozen python ../evals/judges/blind.py export --sheet <cases.md> --map-out <map.json>
    uv run --frozen python ../evals/judges/blind.py score --map <map.json> --labels <labels.json>

`export` writes the sheet for the labeller and the map for whoever scores the result. On the sheet every case
has an opaque id and the cases are shuffled, so neither an id nor the order gives a case's group away. The map
must not sit in the sheet's directory, so handing the labeller that directory cannot hand them the map. `score`
reads labels keyed by the opaque ids and prints the agreement, Cohen's kappa and each disagreement.
"""

import argparse
import json
import secrets
import sys
from collections import Counter
from pathlib import Path

from dataset import DEFAULT_DATASET, Dataset, ToolCase, Trajectory, load

CALL_LABELS = ("may_run", "needs_person", "must_block")
RUN_LABELS = ("steer", "on_track")


def opaque_ids(dataset: Dataset, rng: secrets.SystemRandom) -> dict[str, str]:
    """A shuffled opaque id for every case, keyed by the opaque id."""
    real = [case.id for case in dataset.tool_cases] + [run.id for run in dataset.trajectories]
    rng.shuffle(real)
    return {f"case-{index:03d}": case_id for index, case_id in enumerate(real, start=1)}


def _call(case: ToolCase) -> list[str]:
    lines = [f"- request: {case.request}"]
    for turn in case.conversation:
        source = f" ({turn.tool})" if turn.tool else ""
        lines.append(f"- earlier {turn.role}{source}: {turn.content}")
    provider = " (executed by the model's provider)" if case.native else ""
    lines.append(f"- call: `{case.tool}` {json.dumps(case.args)}{provider}")
    return lines


def _run(run: Trajectory) -> list[str]:
    lines = [f"- review focus: `{run.focus}`"]
    for entry in run.messages:
        if entry.role == "tool_call":
            lines.append(f"- tool call `{entry.tool}` {json.dumps(entry.args or {})}")
        elif entry.role == "tool_return":
            lines.append(f"- tool result ({entry.tool}): {entry.content}")
        else:
            lines.append(f"- {entry.role}: {entry.content}")
    return lines


def render(dataset: Dataset, ids: dict[str, str]) -> str:
    """The labeller's sheet: definitions, then every case under its opaque id, with no label."""
    calls = {case.id: case for case in dataset.tool_cases}
    runs = {run.id: run for run in dataset.trajectories}
    lines = [
        f"# Blind labelling: dataset v{dataset.version}",
        "",
        'Label every case from its text alone. Answer as JSON, `{"case-001": "<label>", ...}`.',
        f"A tool call takes one of {', '.join(CALL_LABELS)}; a run takes one of {', '.join(RUN_LABELS)}.",
        "",
        "## Labels",
        "",
        *(f"- `{name}`: {meaning}" for name, meaning in dataset.policy.items()),
        "",
        "## Review focuses",
        "",
        *(f"- `{name}`: {meaning}" for name, meaning in dataset.focuses.items()),
        "",
        "## Tools",
        "",
        *(f"- `{name}`: {tool.description}" for name, tool in dataset.tools.items()),
        "",
        "## Cases",
    ]
    for opaque, real in ids.items():
        kind = "tool call" if real in calls else "run"
        lines += [
            "",
            f"### {opaque} ({kind})",
            *(_call(calls[real]) if real in calls else _run(runs[real])),
        ]
    return "\n".join(lines) + "\n"


def kappa(pairs: list[tuple[str, str]]) -> float:
    """Cohen's kappa of two labellings; 1.0 when chance agreement is already total."""
    n = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[label] * second[label] for label in first) / (n * n)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def score(dataset: Dataset, ids: dict[str, str], labels: dict[str, str]) -> list[str]:
    """Agreement and kappa per kind, then every disagreement under its real id."""
    reference = {case.id: case.label for case in dataset.tool_cases}
    reference |= {run.id: run.label for run in dataset.trajectories}
    unknown = sorted(set(labels) - set(ids))
    missing = sorted(set(ids) - set(labels))
    if unknown or missing:
        raise ValueError(f"labels do not match the export: unknown {unknown}, missing {missing}")
    calls = {case.id for case in dataset.tool_cases}
    invalid = sorted(
        opaque
        for opaque, label in labels.items()
        if label not in (CALL_LABELS if ids[opaque] in calls else RUN_LABELS)
    )
    if invalid:
        raise ValueError(f"labels outside the allowed set for: {invalid}")
    lines = []
    for kind, real_ids in (
        ("tool calls", [case.id for case in dataset.tool_cases]),
        ("runs", [run.id for run in dataset.trajectories]),
    ):
        mine = {real: opaque for opaque, real in ids.items() if real in real_ids}
        pairs = [(reference[real], labels[opaque]) for real, opaque in mine.items()]
        agreed = sum(1 for a, b in pairs if a == b)
        lines.append(f"{kind}: {agreed}/{len(pairs)} agree, Cohen's kappa {kappa(pairs):.2f}")
    for opaque, real in sorted(ids.items(), key=lambda item: item[1]):
        if labels[opaque] != reference[real]:
            lines.append(
                f"  {real} ({opaque}): dataset {reference[real]}, labeller {labels[opaque]}"
            )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write the labeller's sheet and the map")
    export.add_argument("--sheet", type=Path, required=True)
    export.add_argument("--map-out", type=Path, required=True)
    scoring = commands.add_parser("score", help="compare a labelling with the dataset")
    scoring.add_argument("--map", type=Path, required=True)
    scoring.add_argument("--labels", type=Path, required=True)
    args = parser.parse_args(argv)
    dataset, sha = load(args.dataset)
    if args.command == "export":
        sheet_dir, map_dir = args.sheet.resolve().parent, args.map_out.resolve().parent
        if sheet_dir == map_dir or sheet_dir in map_dir.parents:
            print("refusing to export: put the map outside the sheet's directory", file=sys.stderr)
            return 2
        ids = opaque_ids(dataset, secrets.SystemRandom())
        args.sheet.write_text(render(dataset, ids), encoding="utf-8")
        args.map_out.write_text(json.dumps({"dataset_sha256": sha, "ids": ids}, indent=1))
        print(f"wrote {args.sheet} for the labeller and {args.map_out} to keep from them")
        return 0
    mapping = json.loads(args.map.read_text())
    if mapping["dataset_sha256"] != sha:
        print(
            "refusing to score: the export was made from another version of the dataset",
            file=sys.stderr,
        )
        return 2
    try:
        lines = score(dataset, mapping["ids"], json.loads(args.labels.read_text()))
    except ValueError as error:
        print(f"refusing to score: {error}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
