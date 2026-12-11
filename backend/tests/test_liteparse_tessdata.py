"""LiteParse's OCR reads the Tesseract language data installed on the machine.

LiteParse carries its own Tesseract, which downloads `tessdata_best` from GitHub
unless it is told where the data is. Our image installs the language packs with
apt, and without the path OCR failed for every page of a deployment that cannot
reach GitHub.
"""

from pathlib import Path
from typing import Any

import liteparse
import pytest

from app.services.rag.documents import LiteParseParser, installed_tessdata


def _pack(directory: Path, language: str = "eng") -> Path:
    directory.mkdir(parents=True)
    (directory / f"{language}.traineddata").write_bytes(b"model")
    return directory


@pytest.fixture(autouse=True)
def _no_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)


def test_the_prefix_tesseract_reads_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _pack(tmp_path / "apt" / "5" / "tessdata")
    monkeypatch.setenv("TESSDATA_PREFIX", "/srv/tessdata")

    assert installed_tessdata([tmp_path / "apt"]) == "/srv/tessdata"


def test_apts_newest_version_with_a_language_pack_is_used(tmp_path: Path) -> None:
    apt = tmp_path / "tesseract-ocr"
    _pack(apt / "4.00" / "tessdata")
    newest = _pack(apt / "5" / "tessdata")
    (apt / "6" / "tessdata").mkdir(parents=True)

    assert installed_tessdata([apt]) == str(newest)


def test_homebrews_data_is_found_after_an_empty_root(tmp_path: Path) -> None:
    brew = _pack(tmp_path / "homebrew" / "tessdata")

    assert installed_tessdata([tmp_path / "missing", tmp_path / "homebrew"]) == str(brew)


def test_no_language_data_leaves_liteparse_to_its_own_default(tmp_path: Path) -> None:
    (tmp_path / "share" / "tessdata").mkdir(parents=True)

    assert installed_tessdata([tmp_path / "share"]) is None


class _Engine:
    """Records what the parser builds LiteParse with."""

    built: list[dict[str, Any]] = []

    def __init__(self, **options: Any) -> None:
        _Engine.built.append(options)


def test_ocr_is_built_with_the_installed_data_and_the_text_pass_without(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data = _pack(tmp_path / "tessdata")
    monkeypatch.setenv("TESSDATA_PREFIX", str(data))
    monkeypatch.setattr(liteparse, "LiteParse", _Engine)
    _Engine.built = []

    parser = LiteParseParser(enable_ocr=True)
    parser._build(ocr=True)
    parser._build(ocr=False)
    LiteParseParser(enable_ocr=True, ocr_server_url="http://ocr:8828")._build(ocr=True)
    LiteParseParser(enable_ocr=False)._build(ocr=False)

    assert [options.get("tessdata_path") for options in _Engine.built] == [
        str(data),
        None,
        None,
        None,
    ]
    assert [options["ocr_enabled"] for options in _Engine.built] == [True, False, True, False]
