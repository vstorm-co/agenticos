"""How one parse is scored against its truth, and a run against its baseline.

Pure functions over strings: no parser, no model, no I/O. A parse gives the
markdown of each page (what the processor stores before chunking) and how many
pictures it asked the describer about; the truth (`spec.Truth`) says what the
document holds. Every number is a share between 0 and 1 except the picture
error, and is computed on words (`text_similarity.tokens`, case folded), so the
markdown a parser writes around the words never counts for or against it.

- **outcome**: `ok` (text came back), `refused` (the processor's `ValueError` or
  a parser's `RuntimeError`: the document's own failure, stated), `crash` (any
  other exception: a bug), `timeout`. A crash or a timeout always fails.
- **content**: precision, recall and F1 of the parse's words against the
  document's, as multisets. Recall is text lost; precision is text invented or
  left in (a running header, a page number, a word split in two).
- **order**: `1 - edit distance / longer length` over the two word sequences,
  the parse's words outside the document's vocabulary left out, so it measures
  the order alone.
- **headings**: F1 of the heading lines' words, and among those found, the share
  at the right level.
- **lists**: F1 of the list items' words, and among those found, the share at the
  right depth (a block's indents ranked, so two spaces or four mean the same).
- **tables**: F1 of the cells' words, as multisets over every table; and the
  share of rows read as one row with the right cells in order. A merged cell may
  be written once or repeated in each slot it covers.
- **pictures**: how many more or fewer pictures were sent to the describer.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Literal

from spec import Expectation, TableTruth, Truth

from app.services.text_similarity import levenshtein, tokens

Outcome = Literal["ok", "refused", "crash", "timeout"]

_DESCRIPTION = re.compile(r"<image_description>.*?</image_description>", re.S)
_LINK = re.compile(r"!?\[([^\]\n]*)\]\([^)\n]*\)")
_TAG = re.compile(r"</?[a-zA-Z][^<>\n]*>")
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_ITEM = re.compile(
    r"^([ \t]*)(?:[-*+•◦▪‣○■–]|\(?\d{1,3}[.)]|[a-z][.)])[ \t]+(?:\[[ xX]\][ \t]+)?(.*)$"
)
_SEPARATOR = re.compile(r"^\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*$")


def words(text: str) -> list[str]:
    """`text`'s words for scoring: NFC, case folded, markup and punctuation dropped."""
    return tokens(unicodedata.normalize("NFC", text).casefold())


def key(text: str) -> str:
    return " ".join(words(text))


def readable(markdown: str) -> str:
    """The parse with picture descriptions, link targets and HTML tags taken out."""
    text = _DESCRIPTION.sub(" ", markdown)
    text = _LINK.sub(r"\1", text)
    return _TAG.sub(" ", text)


# What the markdown holds ------------------------------------------------------------


def headings_in(markdown: str) -> list[tuple[int, str]]:
    found = []
    for line in readable(markdown).splitlines():
        match = _HEADING.match(line)
        if match and key(match.group(2)):
            found.append((len(match.group(1)), key(match.group(2))))
    return found


def lists_in(markdown: str) -> list[list[tuple[int, str]]]:
    """Each run of list lines, its items with their depth among the run's indents."""
    runs: list[list[tuple[int, str]]] = []
    run: list[tuple[int, str]] = []
    for line in readable(markdown).splitlines():
        if _HEADING.match(line) or line.lstrip().startswith("|"):
            match = None
        else:
            match = _ITEM.match(line.expandtabs(4))
        if match and key(match.group(2)):
            run.append((len(match.group(1)), key(match.group(2))))
        elif line.strip() and run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    ranked = []
    for found in runs:
        indents = sorted({indent for indent, _ in found})
        ranked.append([(indents.index(indent), text) for indent, text in found])
    return ranked


def tables_in(markdown: str) -> list[list[list[str]]]:
    """Each pipe table's rows as cell keys, its separator row dropped."""
    tables: list[list[list[str]]] = []
    rows: list[list[str]] = []
    for line in readable(markdown.replace("<br>", " ")).splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            if not _SEPARATOR.match(stripped):
                rows.append([key(cell) for cell in stripped.strip("|").split("|")])
        elif rows:
            tables.append(rows)
            rows = []
    if rows:
        tables.append(rows)
    return tables


# Measures ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Overlap:
    precision: float
    recall: float
    f1: float


def overlap(expected: Iterable[str], found: Iterable[str]) -> Overlap:
    """Precision, recall and F1 of two multisets; two empty ones agree fully."""
    want, got = Counter(expected), Counter(found)
    common = sum((want & got).values())
    total_want, total_got = sum(want.values()), sum(got.values())
    if not total_want and not total_got:
        return Overlap(1.0, 1.0, 1.0)
    precision = common / total_got if total_got else 0.0
    recall = common / total_want if total_want else 0.0
    f1 = 2 * common / (total_want + total_got)
    return Overlap(round(precision, 4), round(recall, 4), round(f1, 4))


def order(expected: Sequence[str], found: Sequence[str]) -> float:
    """How alike two word sequences are in order, the found words the expected lack dropped."""
    vocabulary = set(expected)
    kept = [w for w in found if w in vocabulary]
    longer = max(len(expected), len(kept))
    if not longer:
        return 1.0
    return round(1 - levenshtein(expected, kept) / longer, 4)


def _row(cells: Iterable[str | None]) -> tuple[str, ...]:
    """A row's cells by column, an empty one kept in its place, trailing empties dropped.

    Each cell keeps its column: `anna | yes | | yes |` and `anna | | yes | | yes` are
    different rows, which a key of the non-empty cells alone would call one.
    """
    out = ["" if cell is None else cell for cell in cells]
    while out and not out[-1]:
        out.pop()
    return tuple(out)


def _row_keys(table: TableTruth) -> list[set[tuple[str, ...]]]:
    """For each row, the ways a parse may write it: a merged cell's text in its first
    slot only, or repeated in every slot it covers. Only a real merge repeats."""
    return [
        {
            _row(key(c) if c else None for c in written),
            _row(key(c) if c else None for c in filled),
        }
        for written, filled in zip(table.rows, table.filled, strict=True)
    ]


def table_rows(tables: Sequence[TableTruth], found: Sequence[list[list[str]]]) -> float:
    """The share of the document's table rows a parse wrote as one row, cells in order."""
    available = Counter(_row(row) for table in found for row in table)
    wanted = [ways for table in tables for ways in _row_keys(table)]
    if not wanted:
        return 1.0
    matched = 0
    for ways in wanted:
        hit = next((w for w in ways if available[w] > 0), None)
        if hit is not None:
            available[hit] -= 1
            matched += 1
    return round(matched / len(wanted), 4)


def levels(expected: Sequence[tuple[int, str]], found: Sequence[tuple[int, str]]) -> float | None:
    """Among the expected entries found by text, the share found at the right level."""
    by_text: dict[str, list[int]] = {}
    for level, text in found:
        by_text.setdefault(text, []).append(level)
    matched = right = 0
    for level, text in expected:
        if by_text.get(text):
            matched += 1
            if level in by_text[text]:
                right += 1
                by_text[text].remove(level)
            else:
                by_text[text].pop(0)
    return round(right / matched, 4) if matched else None


# One parse ---------------------------------------------------------------------------


@dataclass
class Parse:
    """What one runner did with one PDF."""

    outcome: Outcome
    markdown: str = ""
    pictures: int = 0
    error: str | None = None
    seconds: float = 0.0
    peak_mb: float = 0.0


@dataclass
class Score:
    case: str
    category: str
    runner: str
    expected: Expectation
    outcome: Outcome
    passed: bool
    """The outcome is what the truth expects, and never a crash or a timeout."""
    metrics: dict[str, float] = field(default_factory=dict)
    error: str | None = None
    seconds: float = 0.0
    peak_mb: float = 0.0


def score(truth: Truth, runner: str, parse: Parse, *, ocr: bool) -> Score:
    expected = truth.expected(ocr=ocr)
    leaked = [f for f in truth.forbidden if f in parse.markdown]
    if parse.outcome in ("crash", "timeout") or leaked:
        passed = False
    elif expected == "any":
        passed = True
    else:
        passed = parse.outcome == expected
    result = Score(
        truth.key,
        truth.category,
        runner,
        expected,
        parse.outcome,
        passed,
        error=parse.error or (f"indexed {leaked}" if leaked else None),
        seconds=round(parse.seconds, 3),
        peak_mb=round(parse.peak_mb, 1),
    )
    if parse.outcome != "ok" or expected == "refused":
        return result
    text = [*truth.text, *(truth.ocr_text if ocr else ())]
    if not text:
        return result
    expected_words = [w for block in text for w in words(block)]
    found_words = _without_optional(words(readable(parse.markdown)), expected_words, truth.optional)
    content = overlap(expected_words, found_words)
    metrics = {
        "content_precision": content.precision,
        "content_recall": content.recall,
        "content_f1": content.f1,
        "order": order(expected_words, found_words),
    }
    if truth.structure and not (ocr and truth.ocr_text):
        metrics |= _structure(truth, parse.markdown)
    if truth.pictures is not None:
        metrics["picture_error"] = float(abs(parse.pictures - truth.pictures))
    result.metrics = metrics
    return result


def _without_optional(found: list[str], expected: list[str], optional: list[str]) -> list[str]:
    """`found` less the optional words it holds beyond what the document needs."""
    spare = (Counter(found) - Counter(expected)) & Counter(w for o in optional for w in words(o))
    kept = []
    for w in found:
        if spare[w] > 0:
            spare[w] -= 1
        else:
            kept.append(w)
    return kept


def _structure(truth: Truth, markdown: str) -> dict[str, float]:
    """Headings, lists and tables against the truth's, each scored even when it has none.

    An empty set is an expectation too: prose turned into list items, or a bold
    line into a heading, scores an F1 of 0 against nothing. Levels, depths and
    rows are scored only where there is something to compare them with.
    """
    metrics: dict[str, float] = {}
    expected = [(level, key(text)) for level, text in truth.headings]
    found = headings_in(markdown)
    metrics["heading_f1"] = overlap([t for _, t in expected], [t for _, t in found]).f1
    if expected:
        level = levels(expected, found)
        metrics["heading_level"] = 0.0 if level is None else level
    expected = [(depth, key(text)) for items in truth.lists for depth, text in items]
    found = [item for run in lists_in(markdown) for item in run]
    metrics["list_f1"] = overlap([t for _, t in expected], [t for _, t in found]).f1
    if expected:
        depth = levels(expected, found)
        metrics["list_depth"] = 0.0 if depth is None else depth
    found_tables = tables_in(markdown)
    cells = [key(c) for t in truth.tables for row in t.rows for c in row if c]
    metrics["table_cell_f1"] = overlap(
        cells, [c for t in found_tables for row in t for c in row if c]
    ).f1
    if truth.tables:
        metrics["table_rows"] = table_rows(truth.tables, found_tables)
    return metrics


# A run against its baseline ---------------------------------------------------------

TOLERANCE = 0.005
"""How far a deterministic metric may move before it is a regression."""
OCR_TOLERANCE = 0.03
"""The same for a parse with OCR, whose engine and data may differ in their last digits."""
PICTURE_TOLERANCE = 0.0


def regressions(
    current: Sequence[Score], baseline: Mapping[str, Mapping[str, object]], *, ocr_runners: set[str]
) -> list[str]:
    """What fails the gate: every crash, every case worse than the baseline holds it.

    The baseline maps `<runner> <case>` to the stored score. A case the baseline
    does not hold fails until the baseline is updated, so a new case is looked at
    once before it guards anything.
    """
    found: list[str] = []
    for s in current:
        name = f"{s.runner} {s.case}"
        if s.outcome in ("crash", "timeout"):
            found.append(f"{name}: {s.outcome} ({s.error})")
            continue
        stored = baseline.get(name)
        if stored is None:
            found.append(f"{name}: not in the baseline; run with --update-baseline")
            continue
        if stored.get("passed") and not s.passed:
            found.append(f"{name}: expected {s.expected}, got {s.outcome} ({s.error})")
        tolerance = OCR_TOLERANCE if s.runner in ocr_runners else TOLERANCE
        metrics = stored.get("metrics")
        before: Mapping[str, float] = metrics if isinstance(metrics, Mapping) else {}
        for metric, old in before.items():
            new = s.metrics.get(metric)
            if new is None:
                found.append(f"{name}: {metric} no longer measured (was {old})")
            elif metric == "picture_error":
                if new > old + PICTURE_TOLERANCE:
                    found.append(f"{name}: picture_error {old:g} -> {new:g}")
            elif new < old - tolerance:
                found.append(f"{name}: {metric} {old:.4f} -> {new:.4f}")
    return found


def baseline_of(scores: Sequence[Score]) -> dict[str, dict[str, object]]:
    """The stored form of a run: outcome and metrics, no timings (they are not gated)."""
    return {
        f"{s.runner} {s.case}": {"passed": s.passed, "outcome": s.outcome, "metrics": s.metrics}
        for s in sorted(scores, key=lambda s: (s.runner, s.case))
    }


# Reports ------------------------------------------------------------------------------

_COLUMNS = (
    "content_f1",
    "content_recall",
    "order",
    "heading_f1",
    "list_f1",
    "list_depth",
    "table_cell_f1",
    "table_rows",
    "picture_error",
)


def _mean(values: Sequence[float]) -> str:
    return f"{sum(values) / len(values):.3f}" if values else "-"


def summary(scores: Sequence[Score]) -> list[dict[str, object]]:
    """One row per runner and category: cases, passed, crashes, each metric's mean."""
    groups: dict[tuple[str, str], list[Score]] = {}
    for s in scores:
        groups.setdefault((s.runner, s.category), []).append(s)
        groups.setdefault((s.runner, "all"), []).append(s)
    rows = []
    for (runner, category), group in sorted(
        groups.items(), key=lambda g: (g[0][0], g[0][1] == "all", g[0][1])
    ):
        row: dict[str, object] = {
            "runner": runner,
            "category": category,
            "cases": len(group),
            "passed": sum(s.passed for s in group),
            "crashes": sum(s.outcome in ("crash", "timeout") for s in group),
            "seconds": round(sum(s.seconds for s in group), 2),
        }
        for column in _COLUMNS:
            row[column] = _mean([s.metrics[column] for s in group if column in s.metrics])
        rows.append(row)
    return rows


def render_markdown(scores: Sequence[Score], failures: Sequence[str]) -> str:
    header = ["runner", "category", "cases", "passed", "crashes", "seconds", *_COLUMNS]
    lines = [
        "# Parsing benchmark",
        "",
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
    ]
    lines += ["| " + " | ".join(str(row[h]) for h in header) + " |" for row in summary(scores)]
    failing = [s for s in scores if not s.passed]
    if failing:
        lines += ["", "## Outcomes other than expected", ""]
        lines += [
            f"- `{s.runner}` `{s.case}`: expected {s.expected}, got {s.outcome}"
            + (f" ({s.error})" if s.error else "")
            for s in failing
        ]
    if failures:
        lines += ["", "## Against the baseline", ""]
        lines += [f"- {f}" for f in failures]
    lines += ["", "## Every case", ""]
    case_header = ["runner", "case", "outcome", "s", "MB", *_COLUMNS]
    lines += ["| " + " | ".join(case_header) + " |", "|" + "---|" * len(case_header)]
    for s in sorted(scores, key=lambda s: (s.runner, s.case)):
        cells = [s.runner, s.case, s.outcome, f"{s.seconds:.2f}", f"{s.peak_mb:.0f}"]
        cells += [f"{s.metrics[c]:.3f}" if c in s.metrics else "" for c in _COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def as_json(scores: Sequence[Score]) -> list[dict[str, object]]:
    return [asdict(s) for s in scores]
