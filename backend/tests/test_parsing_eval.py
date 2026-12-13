"""The parsing benchmark's arithmetic, its case list and its gate.

The harness in `evals/parsing/` is not application code and carries no coverage
gate, but its baseline is what fails CI when a parser change reads PDFs worse,
so how a parse is scored, what counts as a regression and that every case has
its committed PDF are held here, without running the parsers.

Imported by path, the way `test_retrieval_eval.py` reaches `evals/retrieval/`.
The harness imports its siblings by bare name (`spec`, `scoring`), and the
retrieval harness has a `scoring` of its own, so each module is loaded with the
bare names in place and then kept under a `parsing_` name.
"""

import importlib.util
import json
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS = REPO_ROOT / "evals" / "parsing"
SIBLINGS = ("spec", "text_bank", "producers", "hard", "cases", "scoring", "run")


@contextmanager
def _bare_names() -> Generator[None]:
    """The harness's siblings importable by bare name, whatever held those names before."""
    saved = {name: sys.modules.pop(name) for name in SIBLINGS if name in sys.modules}
    sys.path.insert(0, str(HARNESS))
    try:
        yield
    finally:
        sys.path.remove(str(HARNESS))
        for name in SIBLINGS:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def _load_harness() -> tuple[dict[str, ModuleType], list[object]]:
    """The modules, and the cases: `all_cases` imports `hard` by bare name when called."""
    with _bare_names():
        loaded: dict[str, ModuleType] = {}
        for name in ("spec", "scoring", "cases", "run"):
            module = sys.modules.get(name)
            if module is None:
                found = importlib.util.spec_from_file_location(name, HARNESS / f"{name}.py")
                assert found is not None and found.loader is not None
                module = importlib.util.module_from_spec(found)
                sys.modules[name] = module
                found.loader.exec_module(module)
            loaded[name] = module
        every_case = loaded["cases"].all_cases()
    for name, module in loaded.items():
        sys.modules[f"parsing_{name}"] = module
    return loaded, every_case


_harness, ALL_CASES = _load_harness()
spec = _harness["spec"]
scoring = _harness["scoring"]
run = _harness["run"]


def _truth(**overrides: object) -> object:
    fields: dict[str, object] = {
        "case": "report",
        "producer": "story",
        "category": "text",
        "summary": "A report.",
        "text": ["The tide turns at noon."],
    }
    return spec.Truth(**{**fields, **overrides})


def _score(**overrides: object) -> object:
    fields: dict[str, object] = {
        "case": "report/story",
        "category": "text",
        "runner": "pymupdf",
        "expected": "ok",
        "outcome": "ok",
        "passed": True,
        "metrics": {"content_f1": 0.9},
    }
    return scoring.Score(**{**fields, **overrides})


class TestSpec:
    def test_inline_marks_become_spans_and_plain_text_drops_them(self) -> None:
        text = "**Bold** and ^^2^^ and ,,x,,"
        assert [kind for kind, _ in spec.spans(text) if kind != "plain"] == ["bold", "sup", "sub"]
        assert spec.plain(text) == "Bold and 2 and x"

    def test_plain_text_drops_invisible_characters(self) -> None:
        assert spec.plain("co­operate​ now﻿") == "cooperate now"

    def test_a_merged_cell_fills_every_slot_it_covers_only_when_filled(self) -> None:
        table = spec.table(("Region", "Q1"), (spec.Cell("North", colspan=2),))
        assert spec.grid(table)[1] == ["North", None]
        assert spec.grid(table, filled=True)[1] == ["North", "North"]

    def test_a_page_of_pixels_may_be_refused_without_ocr_and_must_be_read_with_it(self) -> None:
        scan = _truth(text=[], ocr_text=["Pixels only."])
        assert scan.expected(ocr=False) == "any"
        assert scan.expected(ocr=True) == "ok"
        assert _truth(expect="refused").expected(ocr=True) == "refused"


class TestMarkdownReading:
    def test_headings_and_their_levels(self) -> None:
        assert scoring.headings_in("# One\n\ntext\n\n### Three ###") == [(1, "one"), (3, "three")]

    def test_list_depth_is_ranked_among_the_runs_indents(self) -> None:
        markdown = "- a\n    1. b\n    2) c\n- d\n\nprose\n\n• e"
        assert scoring.lists_in(markdown) == [[(0, "a"), (1, "b"), (1, "c"), (0, "d")], [(0, "e")]]

    def test_tables_drop_the_separator_and_break_at_other_lines(self) -> None:
        markdown = "| A | B |\n|---|---|\n| 1 | 2<br>3 |\n\ntext\n\n| C |\n| --- |"
        assert scoring.tables_in(markdown) == [[["a", "b"], ["1", "2 3"]], [["c"]]]

    def test_descriptions_link_targets_and_tags_are_not_the_documents_words(self) -> None:
        markdown = (
            "<image_description>A cat.</image_description> [the manual](https://x.io) <u>now</u>"
        )
        assert scoring.words(scoring.readable(markdown)) == ["the", "manual", "now"]


class TestMeasures:
    def test_overlap_counts_repeated_words(self) -> None:
        found = scoring.overlap(["a", "a", "b"], ["a", "b", "c"])
        assert (found.precision, found.recall) == (0.6667, 0.6667)
        assert scoring.overlap([], []).f1 == 1.0
        assert scoring.overlap(["a"], []).f1 == 0.0

    def test_order_ignores_words_the_document_lacks(self) -> None:
        assert scoring.order(["a", "b", "c"], ["x", "a", "b", "c", "y"]) == 1.0
        assert scoring.order(["a", "b", "c", "d"], ["c", "d", "a", "b"]) == 0.0
        assert scoring.order([], []) == 1.0

    def test_a_merged_cell_may_be_written_once_or_in_every_slot(self) -> None:
        table = spec.table(("Region", "Q1", "Q2"), (spec.Cell("North", colspan=2), "3"))
        truth = spec.TableTruth(spec.grid(table), spec.grid(table, filled=True))
        once = [[["region", "q1", "q2"], ["north", "", "3"]]]
        repeated = [[["region", "q1", "q2"], ["north", "north", "3"]]]
        assert scoring.table_rows([truth], once) == 1.0
        assert scoring.table_rows([truth], repeated) == 1.0
        assert scoring.table_rows([truth], [[["region", "q1", "q2"]]]) == 0.5

    def test_an_empty_cell_keeps_its_column(self) -> None:
        # Anna's ticks under Tue and Thu, not Mon and Wed: the same words, the wrong days.
        table = spec.table(("Name", "Mon", "Tue", "Wed", "Thu"), ("Anna", "yes", "", "yes", ""))
        truth = spec.TableTruth(spec.grid(table), spec.grid(table, filled=True))
        header = ["name", "mon", "tue", "wed", "thu"]
        right = [[header, ["anna", "yes", "", "yes", ""]]]
        shifted = [[header, ["anna", "", "yes", "", "yes"]]]
        assert scoring.table_rows([truth], right) == 1.0
        assert scoring.table_rows([truth], shifted) == 0.5

    def test_a_repeated_cell_counts_only_where_a_merge_covers_it(self) -> None:
        table = spec.table(("A", "B", "C"), ("x", "", "y"))
        truth = spec.TableTruth(spec.grid(table), spec.grid(table, filled=True))
        assert scoring.table_rows([truth], [[["a", "b", "c"], ["x", "x", "y"]]]) == 0.5

    def test_levels_are_judged_only_among_the_entries_found(self) -> None:
        expected = [(1, "a"), (2, "b"), (2, "c")]
        assert scoring.levels(expected, [(1, "a"), (1, "b")]) == 0.5
        assert scoring.levels(expected, []) is None


class TestScore:
    def test_a_clean_parse_scores_every_measure_it_has_truth_for(self) -> None:
        truth = _truth(
            text=["Plan", "Check the boat."],
            headings=[(1, "Plan")],
            lists=[[(0, "Check the boat.")]],
        )
        parse = scoring.Parse("ok", "# Plan\n\n- Check the boat.")
        result = scoring.score(truth, "pymupdf", parse, ocr=False)
        assert result.passed
        assert result.metrics["content_f1"] == result.metrics["heading_f1"] == 1.0
        assert result.metrics["list_f1"] == result.metrics["list_depth"] == 1.0
        assert result.metrics["picture_error"] == 0.0

    def test_structure_the_truth_has_none_of_is_scored_as_absent(self) -> None:
        # Prose turned into list items, a heading or a table used to move no measure.
        truth = _truth(text=["The tide turns at noon."])
        plain = scoring.score(
            truth, "pymupdf", scoring.Parse("ok", "The tide turns at noon."), ocr=False
        )
        listed = scoring.score(
            truth, "pymupdf", scoring.Parse("ok", "- The tide turns at noon."), ocr=False
        )
        headed = scoring.score(
            truth, "pymupdf", scoring.Parse("ok", "# The tide turns at noon."), ocr=False
        )
        tabled = scoring.score(
            truth, "pymupdf", scoring.Parse("ok", "| The tide turns at noon. |\n|---|"), ocr=False
        )

        assert {k: plain.metrics[k] for k in ("heading_f1", "list_f1", "table_cell_f1")} == {
            "heading_f1": 1.0,
            "list_f1": 1.0,
            "table_cell_f1": 1.0,
        }
        assert (listed.metrics["list_f1"], headed.metrics["heading_f1"]) == (0.0, 0.0)
        assert tabled.metrics["table_cell_f1"] == 0.0
        assert not {"heading_level", "list_depth", "table_rows"} & plain.metrics.keys()

    def test_optional_words_are_neither_needed_nor_counted_against(self) -> None:
        truth = _truth(optional=["Buoy 7"])
        with_labels = scoring.Parse("ok", "The tide turns at noon. Buoy 7")
        without = scoring.Parse("ok", "The tide turns at noon.")
        for parse in (with_labels, without):
            assert scoring.score(truth, "pymupdf", parse, ocr=False).metrics["content_f1"] == 1.0

    @pytest.mark.parametrize("outcome", ["crash", "timeout"])
    def test_a_crash_or_a_timeout_never_passes(self, outcome: str) -> None:
        result = scoring.score(_truth(expect="any"), "pymupdf", scoring.Parse(outcome), ocr=False)
        assert not result.passed
        assert result.metrics == {}

    def test_a_forbidden_string_in_the_index_fails_the_parse(self) -> None:
        truth = _truth(forbidden=["javascript:"])
        parse = scoring.Parse("ok", "The tide turns at noon. javascript:alert(1)")
        result = scoring.score(truth, "pymupdf", parse, ocr=False)
        assert not result.passed
        assert "javascript:" in (result.error or "")

    def test_a_refusal_passes_only_where_the_truth_expects_one(self) -> None:
        refused = scoring.Parse("refused", error="ValueError: encrypted")
        assert scoring.score(_truth(expect="refused"), "pymupdf", refused, ocr=False).passed
        assert not scoring.score(_truth(), "pymupdf", refused, ocr=False).passed

    def test_text_only_in_pixels_counts_with_ocr_and_its_structure_does_not(self) -> None:
        truth = _truth(text=[], ocr_text=["Pixels only."], headings=[(1, "Pixels only.")])
        parse = scoring.Parse("ok", "Pixels only.")
        result = scoring.score(truth, "liteparse-ocr", parse, ocr=True)
        assert result.metrics["content_f1"] == 1.0
        assert "heading_f1" not in result.metrics


class TestGate:
    def test_a_metric_within_the_tolerance_is_no_regression(self) -> None:
        baseline = scoring.baseline_of([_score()])
        now = _score(metrics={"content_f1": 0.9 - scoring.TOLERANCE / 2})
        assert scoring.regressions([now], baseline, ocr_runners=set()) == []

    def test_a_drop_past_it_a_lost_metric_and_a_lost_pass_are(self) -> None:
        baseline = scoring.baseline_of([_score(metrics={"content_f1": 0.9, "order": 1.0})])
        now = _score(passed=False, outcome="refused", metrics={"content_f1": 0.8})
        found = scoring.regressions([now], baseline, ocr_runners=set())
        assert len(found) == 3
        assert any("content_f1 0.9000 -> 0.8000" in f for f in found)
        assert any("order no longer measured" in f for f in found)

    def test_an_ocr_runner_has_the_wider_tolerance(self) -> None:
        stored = _score(runner="liteparse-ocr")
        baseline = scoring.baseline_of([stored])
        now = _score(runner="liteparse-ocr", metrics={"content_f1": 0.9 - scoring.TOLERANCE * 2})
        assert scoring.regressions([now], baseline, ocr_runners={"liteparse-ocr"}) == []
        assert scoring.regressions([now], baseline, ocr_runners=set())

    def test_one_more_picture_sent_to_the_describer_is_a_regression(self) -> None:
        baseline = scoring.baseline_of([_score(metrics={"picture_error": 0.0})])
        now = _score(metrics={"picture_error": 1.0})
        assert scoring.regressions([now], baseline, ocr_runners=set()) == [
            "pymupdf report/story: picture_error 0 -> 1"
        ]

    def test_a_crash_and_a_case_new_to_the_baseline_fail(self) -> None:
        crashed = _score(outcome="crash", passed=False, error="segfault")
        found = scoring.regressions([crashed, _score(case="new/story")], {}, ocr_runners=set())
        assert found == [
            "pymupdf report/story: crash (segfault)",
            "pymupdf new/story: not in the baseline; run with --update-baseline",
        ]

    def test_the_report_lists_runners_failures_and_every_case(self) -> None:
        report = scoring.render_markdown(
            [_score(), _score(case="b/story", passed=False, outcome="refused")], ["a regression"]
        )
        assert "| pymupdf | all | 2 | 1 | 0 |" in report
        assert "## Outcomes other than expected" in report
        assert "- a regression" in report


class TestCorpus:
    def test_every_case_has_a_unique_file_and_its_committed_pdf(self) -> None:
        files = [case.file for case in ALL_CASES]
        assert len(files) == len(set(files))
        assert [f for f in files if not (HARNESS / "pdf" / f).is_file()] == []

    def test_the_committed_pdfs_are_all_cases(self) -> None:
        files = {case.file for case in ALL_CASES}
        assert {p.name for p in (HARNESS / "pdf").glob("*.pdf")} == files

    def test_the_baseline_holds_every_runner_on_every_case(self) -> None:
        baseline = json.loads((HARNESS / "baseline.json").read_text())
        expected = {f"{runner} {case.truth.key}" for case in ALL_CASES for runner in run.RUNNERS}
        assert set(baseline) == expected

    def test_every_truth_has_text_to_score_or_an_outcome_to_check(self) -> None:
        for case in ALL_CASES:
            truth = case.truth
            assert truth.text or truth.ocr_text or truth.expect != "ok" or truth.pictures, case.file
