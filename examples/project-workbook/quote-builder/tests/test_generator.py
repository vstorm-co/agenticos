"""A package-local check that can run in the agent's private Python runtime."""

import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook, load_workbook


def test_generator_preserves_input_and_refuses_replacement(tmp_path: Path) -> None:
    workbook = Workbook()
    workbook.active["A1"] = 21
    workbook.active["B1"] = 2
    workbook.active["C1"] = "=A1*B1"
    source = tmp_path / "Żółć 📊.xlsx"
    workbook.save(source)
    original = source.read_bytes()
    script = Path(__file__).resolve().parents[1] / "scripts/build.py"
    args = [sys.executable, str(script), source.name, "Wyniki/Oferta v1.xlsx"]
    environment = dict(os.environ, PROJECT_DIR=str(tmp_path))
    result = subprocess.run(
        args, env=environment, capture_output=True, text=True, check=True
    )
    assert "Wyniki/Oferta v1.xlsx" in result.stdout
    saved = tmp_path / "Wyniki/Oferta v1.xlsx"
    output = saved.read_bytes()
    generated = load_workbook(BytesIO(output), data_only=False)
    assert generated.active["B1"].value == 42
    assert generated.active["B2"].value == "=B1*2"
    assert source.read_bytes() == original
    retry = subprocess.run(
        args, env=environment, capture_output=True, text=True, check=False
    )
    assert retry.returncode != 0 and "FileExistsError" in retry.stderr
    assert saved.read_bytes() == output

    revised = tmp_path / "Wyniki/Oferta v2.xlsx"
    revision = [
        sys.executable,
        str(script),
        "Wyniki/Oferta v1.xlsx",
        "Wyniki/Oferta v2.xlsx",
        "3",
    ]
    subprocess.run(
        revision, env=environment, capture_output=True, text=True, check=True
    )
    second = load_workbook(BytesIO(revised.read_bytes()), data_only=False)
    assert second.active["B1"].value == 42 and second.active["B2"].value == "=B1*3"
    assert saved.read_bytes() == output
