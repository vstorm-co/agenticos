"""Write the benchmark's PDFs into `pdf/`.

    uv run --directory backend python ../evals/parsing/generate.py [--only NAME ...]

A case whose producer this machine lacks (Chrome or LibreOffice) keeps the PDF
already committed, and the run says so. A rebuilt PDF changes the baseline only
when its content changed: the producers fix dates and document ids where they
can, but Chrome and LibreOffice write their own, so commit a regenerated case
together with the baseline it was measured for.
"""

import argparse
import sys
from pathlib import Path

from cases import all_cases
from producers import available

PDF = Path(__file__).parent / "pdf"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="*", default=[], help="case names to rebuild")
    args = parser.parse_args()
    PDF.mkdir(exist_ok=True)
    skipped: list[str] = []
    for case in all_cases():
        if args.only and case.name not in args.only:
            continue
        if not available(case.producer):
            skipped.append(case.file)
            continue
        target = PDF / case.file
        target.write_bytes(case.make())
        print(f"{target.stat().st_size // 1024:>6} KB  {case.file}")
    if skipped:
        print(
            f"Kept {len(skipped)} committed PDFs whose producer is not installed: {', '.join(skipped)}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
