"""Parse every benchmark PDF with each parser and score what comes back.

    make eval-parsing                    # every runner, a report in results/
    make eval-parsing-check              # the same, failing on a regression
    EVAL_ARGS="--runner pymupdf --case table" make eval-parsing

No model is called. Each PDF goes through `DocumentProcessor.process_file`, the
path an upload takes, with a describer that answers `A picture.` and counts how
often it was asked; what is scored is the markdown of the pages and that count.

Each parse runs in a child process of its own with a deadline, so a crash in
native code, a hang or a runaway allocation is one failed case rather than a
dead benchmark, and the peak memory measured is that parse's alone.

Runners:

- `pymupdf`: the PyMuPDF parser, OCR off (its OCR is a vision model).
- `liteparse`: LiteParse, OCR off.
- `liteparse-ocr`: LiteParse with its Tesseract, for the scans. It reads the
  English model of `tessdata_fast` 4.1.0, the one apt's `tesseract-ocr-eng` and
  Homebrew's `tesseract` install, from `tessdata/`: fetched once from GitHub and
  checked against its SHA-256, so every machine scores OCR with the same model.
  Without it (offline, first run) the runner is skipped, and `--check` fails.

`--check` compares the run with `baseline.json` and exits 1 on any crash or
timeout, an outcome other than the one the baseline passed, or a metric below
its stored value by more than the tolerance in `scoring.py`. `--update-baseline`
writes the run as the new baseline; commit it with the change that moved it.
"""

import argparse
import asyncio
import hashlib
import json
import os
import resource
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict

from cases import Case, all_cases
from scoring import (
    Parse,
    Score,
    as_json,
    baseline_of,
    regressions,
    render_markdown,
    score,
)

from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import DocumentProcessor
from app.services.rag.image_describer import BaseImageDescriber

HERE = Path(__file__).parent
PDF = HERE / "pdf"
RESULTS = HERE / "results"
BASELINE = HERE / "baseline.json"
TESSDATA = HERE / "tessdata"
ENGLISH = "https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/eng.traineddata"
ENGLISH_SHA256 = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"

RUNNERS = ("pymupdf", "liteparse", "liteparse-ocr")
OCR_RUNNERS = {"liteparse-ocr"}


class Child(TypedDict):
    outcome: str
    markdown: str
    pictures: int
    error: str | None
    seconds: float
    peak_mb: float


# The child: one parse --------------------------------------------------------------------


def _settings(runner: str) -> RAGSettings:
    method = "pymupdf" if runner == "pymupdf" else "liteparse"
    return RAGSettings(
        chunking_strategy="recursive",
        enable_ocr=runner in OCR_RUNNERS,
        pdf_parser=PdfParser(method=method),
    )


async def _parse(path: Path, runner: str) -> tuple[str, int]:
    class Counting(BaseImageDescriber):
        asked = 0

        async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
            Counting.asked += 1
            return "A picture."

        async def describe_with_hint(self, image_bytes: bytes, mime_type: str, hint: str) -> str:
            Counting.asked += 1
            return "A picture."

    document = await DocumentProcessor(_settings(runner), Counting()).process_file(path)
    return "\n\n".join(page.content for page in document.pages), Counting.asked


def _peak_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Bytes on macOS, kilobytes on Linux.
    return peak / 1024 / 1024 if sys.platform == "darwin" else peak / 1024


def child(path: Path, runner: str) -> Child:
    started = time.perf_counter()
    result: Child = {
        "outcome": "ok",
        "markdown": "",
        "pictures": 0,
        "error": None,
        "seconds": 0.0,
        "peak_mb": 0.0,
    }
    try:
        result["markdown"], result["pictures"] = asyncio.run(_parse(path, runner))
    except (ValueError, RuntimeError) as exc:
        # The processor's and the parsers' own refusals: the document failed, said why.
        result["outcome"] = "refused"
        result["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    except Exception as exc:
        result["outcome"] = "crash"
        result["error"] = f"{type(exc).__module__}.{type(exc).__name__}: {str(exc)[:300]}"
    result["seconds"] = time.perf_counter() - started
    result["peak_mb"] = _peak_mb()
    return result


# The parent: every parse --------------------------------------------------------------------


def _run_one(case: Case, runner: str, timeout: float) -> Parse:
    command = [sys.executable, __file__, "--child", str(PDF / case.file), "--runner", runner]
    started = time.perf_counter()
    try:
        done = subprocess.run(  # noqa: S603 - this script, on a file of its own benchmark
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return Parse(
            "timeout", error=f"no answer in {timeout:g} s", seconds=time.perf_counter() - started
        )
    lines = done.stdout.strip().splitlines()
    if done.returncode != 0 or not lines:
        tail = done.stderr.strip().splitlines()[-3:]
        return Parse(
            "crash",
            error=f"exit {done.returncode}: {' | '.join(tail)[:300]}",
            seconds=time.perf_counter() - started,
        )
    found: Child = json.loads(lines[-1])
    return Parse(
        found["outcome"],  # type: ignore[arg-type]  # one of Outcome, written by child()
        markdown=found["markdown"],
        pictures=found["pictures"],
        error=found["error"],
        seconds=found["seconds"],
        peak_mb=found["peak_mb"],
    )


def english_model() -> Path | None:
    """`tessdata/` holding the English model the OCR runner reads; None if it cannot be had.

    Fetched on the first run and kept (the folder is ignored by git); a file whose
    digest is not the pinned one is fetched again rather than trusted.
    """
    target = TESSDATA / "eng.traineddata"
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == ENGLISH_SHA256:
        return TESSDATA
    try:
        # A constant https address, pinned to a release tag and checked below.
        with urllib.request.urlopen(ENGLISH, timeout=60) as response:
            data = response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"Could not fetch the Tesseract English model: {exc}")
        return None
    if hashlib.sha256(data).hexdigest() != ENGLISH_SHA256:
        print(f"The Tesseract English model from {ENGLISH} is not the pinned one.")
        return None
    TESSDATA.mkdir(exist_ok=True)
    partial = target.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(target)
    return TESSDATA


def run(cases: Sequence[Case], runners: Sequence[str], *, jobs: int, timeout: float) -> list[Score]:
    work = [(case, runner) for case in cases for runner in runners]
    missing = sorted({case.file for case, _ in work if not (PDF / case.file).exists()})
    if missing:
        raise SystemExit(f"Missing PDFs, run generate.py: {', '.join(missing)}")

    def one(item: tuple[Case, str]) -> Score:
        case, runner = item
        parse = _run_one(case, runner, timeout)
        result = score(case.truth, runner, parse, ocr=runner in OCR_RUNNERS)
        mark = "ok" if result.passed else "FAIL"
        print(
            f"{mark:>4}  {runner:<14} {case.truth.key:<34} {parse.outcome:<8} {parse.seconds:6.2f} s",
            flush=True,
        )
        return result

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, work))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LLM-free parsing benchmark")
    parser.add_argument(
        "--runner", action="append", choices=RUNNERS, help="repeat for several; default all"
    )
    parser.add_argument(
        "--case", action="append", default=[], help="only cases whose file contains this"
    )
    parser.add_argument(
        "--jobs", type=int, default=os.cpu_count() or 1, help="parses at once, one process each"
    )
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds one parse may take")
    parser.add_argument(
        "--check", action="store_true", help="exit 1 on a regression against the baseline"
    )
    parser.add_argument(
        "--update-baseline", action="store_true", help="store this run as the baseline"
    )
    parser.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.child:
        print(json.dumps(child(args.child, args.runner[0])))
        return 0

    runners = list(args.runner or RUNNERS)
    if "liteparse-ocr" in runners:
        model = english_model()
        if model is not None:
            # Read by `installed_tessdata` in every child, ahead of the machine's own.
            os.environ["TESSDATA_PREFIX"] = str(model)
        elif args.check:
            print(
                "liteparse-ocr needs the Tesseract English model, and --check needs every runner."
            )
            return 1
        else:
            print("Skipping liteparse-ocr: no Tesseract English model.")
            runners.remove("liteparse-ocr")
    cases = [c for c in all_cases() if not args.case or any(part in c.file for part in args.case)]
    scores = run(cases, runners, jobs=args.jobs, timeout=args.timeout)

    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    failures = regressions(scores, baseline, ocr_runners=OCR_RUNNERS)
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ")
    (RESULTS / f"{stamp}.json").write_text(
        json.dumps(as_json(scores), indent=1, ensure_ascii=False) + "\n"
    )
    report = render_markdown(scores, failures)
    (RESULTS / f"{stamp}.md").write_text(report)
    print(report.split("\n## Every case")[0])
    print(f"Full report: {RESULTS / f'{stamp}.md'}")

    if args.update_baseline:
        stored = baseline | baseline_of(scores) if args.case or args.runner else baseline_of(scores)
        BASELINE.write_text(json.dumps(stored, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        print(f"Baseline updated: {len(scores)} parses.")
        return 0
    if args.check and failures:
        print(f"{len(failures)} regression(s) against the baseline.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
