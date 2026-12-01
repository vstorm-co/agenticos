"""Generate an explicitly named shared result using private skill assets."""

import json
import os
import sys
from pathlib import Path

from openpyxl import load_workbook


def project_path(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError("Choose a file inside PROJECT_DIR")
    return path


def main(source_name: str, result_name: str, factor: int | None = None) -> None:
    root = Path(os.environ["PROJECT_DIR"]).resolve()
    private = Path(__file__).resolve().parents[1]
    source = load_workbook(project_path(root, source_name), data_only=False)
    result = load_workbook(private / "assets/template.xlsx")
    rules = json.loads((private / "references/rules.json").read_text())
    multiplier = rules["multiplier"] if factor is None else factor
    if (
        not isinstance(multiplier, int)
        or isinstance(multiplier, bool)
        or multiplier < 1
    ):
        raise ValueError("The private rule multiplier must be an integer")
    first, second = source.active["A1"].value, source.active["B1"].value
    if first == "Total":
        first = 1
    if (
        not isinstance(first, (int, float))
        or isinstance(first, bool)
        or not isinstance(second, (int, float))
        or isinstance(second, bool)
    ):
        raise ValueError("Expected numeric A1/B1 or a previous Total workbook")
    result.active["B1"] = first * second
    result.active["B2"] = f"=B1*{multiplier}"
    target = project_path(root, result_name)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Refuse replacement even if another writer creates the path concurrently.
    with target.open("xb") as stream:
        result.save(stream)
        stream.flush()
        os.fsync(stream.fileno())
    print(result_name)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit("Usage: build.py PROJECT_INPUT PROJECT_RESULT [FACTOR]")
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) == 4 else None)
