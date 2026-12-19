"""Where LiteParse's pictures are described: tokens in the page text, by output format.

The PDFs are made here; PyMuPDF only authors them, LiteParse reads them.
"""

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest

from app.services.rag._liteparse_pictures import markdown_with_tokens, text_with_tokens
from app.services.rag._pictures import picture_token
from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import LiteParseParser, PdfParserFactory
from app.services.rag.image_describer import BaseImageDescriber
from app.services.rag.models import DocumentPage

pytestmark = pytest.mark.anyio

_TOKEN = re.compile(r"<!-- agenticos:picture ([0-9a-f-]+) -->")
_SHARED_LINE = re.compile(
    r"(?m)^(?!<!-- agenticos:picture [0-9a-f-]+ -->$).+<!-- agenticos:picture"
)


def _png(shade: int) -> bytes:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 160, 100))
    pixmap.clear_with(shade)
    return bytes(pixmap.tobytes("png"))


def _words(label: str, count: int = 6) -> str:
    return " ".join(f"{label.capitalize()}{n}" for n in range(count))


def _write(path: Path, build: Any) -> Path:
    with pymupdf.open() as pdf:
        build(pdf)
        pdf.save(path)
    return path


def _text(page: Any, rect: tuple[float, float, float, float], text: str) -> None:
    assert page.insert_textbox(pymupdf.Rect(*rect), text, fontsize=10) >= 0


def _above_and_below(pdf: Any) -> None:
    page = pdf.new_page()
    _text(page, (50, 60, 545, 110), _words("alpha"))
    page.insert_image(pymupdf.Rect(50, 130, 250, 230), stream=_png(40))
    _text(page, (50, 250, 545, 300), _words("omega"))


def _parser(output_format: str, *, pictures: bool = True) -> LiteParseParser:
    return LiteParseParser(
        enable_ocr=False, auto_ocr=False, output_format=output_format, pictures=pictures
    )


def _order(text: str, *words: str) -> bool:
    positions = [text.index(word) for word in words]
    return positions == sorted(positions)


class _Describer(BaseImageDescriber):
    async def describe(self, image_bytes: bytes, mime_type: str) -> str:
        return "described"


async def test_a_markdown_picture_becomes_a_token_between_its_paragraphs(tmp_path: Path) -> None:
    document = await _parser("markdown").parse(_write(tmp_path / "a.pdf", _above_and_below))

    page = document.pages[0]
    content = page.content
    assert len(page.images) == 1
    image = page.images[0]
    assert _TOKEN.findall(content) == [image.image_id]
    assert _order(content, "Alpha0", picture_token(image.image_id), "Omega0")
    assert "![](img_" not in content
    assert image.image_bytes.startswith(b"\x89PNG") and image.mime_type == "image/png"
    assert image.bbox is not None and image.bbox[2] > image.bbox[0]
    assert page.page_size is not None and page.page_size[0] == pytest.approx(595, abs=2)


async def test_the_same_picture_placed_twice_keeps_two_places_on_every_page(
    tmp_path: Path,
) -> None:
    def build(pdf: Any) -> None:
        shared = _png(90)
        # Each page says different things: LiteParse drops lines that repeat from page to page.
        for tag in ("Pa", "Pb"):
            page = pdf.new_page()
            _text(page, (50, 60, 545, 110), _words(f"{tag}top"))
            page.insert_image(pymupdf.Rect(50, 130, 250, 230), stream=shared)
            _text(page, (50, 250, 545, 300), _words(f"{tag}mid"))
            page.insert_image(pymupdf.Rect(50, 320, 250, 420), stream=shared)
            _text(page, (50, 440, 545, 490), _words(f"{tag}end"))

    document = await _parser("markdown").parse(_write(tmp_path / "a.pdf", build))

    assert len(document.pages) == 2
    for page, tag in zip(document.pages, ("Pa", "Pb"), strict=True):
        ids = _TOKEN.findall(page.content)
        assert len(ids) == 2 and len(set(ids)) == 2
        assert {image.image_id for image in page.images} == set(ids)
        assert len({image.image_bytes for image in page.images}) == 1
        assert _order(
            page.content, f"{tag}top0", f"{ids[0]} -->", f"{tag}mid0", f"{ids[1]} -->", f"{tag}end0"
        )
        assert "![](img_" not in page.content


def _engine(markdown: str, images: list[Any], *, text: str = "body") -> SimpleNamespace:
    page = SimpleNamespace(
        page_num=1,
        width=600.0,
        height=800.0,
        markdown=markdown,
        text=text,
        text_items=[],
        blocks=None,
        annotations=None,
        page_label=None,
        vector_graphics=None,
        structure_tree=None,
    )
    return SimpleNamespace(parse=lambda _path: SimpleNamespace(pages=[page], images=images))


def _image(image_id: str, *, duplicate_of: str | None = None, page: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        id=image_id,
        page=page,
        bbox=SimpleNamespace(x=10.0, y=20.0, width=100.0, height=50.0),
        format="jpeg",
        bytes=b"jpegbytes",
        duplicate_of=duplicate_of,
    )


async def _parse_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, engine: SimpleNamespace, *, pictures: bool
) -> DocumentPage:
    monkeypatch.setattr(LiteParseParser, "_build", lambda _self, *, ocr, turned=(): engine)
    path = tmp_path / "a.pdf"
    path.write_bytes(b"%PDF")
    document = await _parser("markdown", pictures=pictures).parse(path)
    return document.pages[0]


async def test_a_ref_with_no_image_keeps_its_alt_text_and_leaves_no_ref(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    engine = _engine("Intro\n\n![Sales chart](img_p1_7.png)\n\n![](img_p1_8.png)\n\nOutro", [])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    assert page.content == "Intro\n\nSales chart\n\nOutro"
    assert page.images == []


async def test_an_image_with_no_ref_goes_to_the_page_end(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    engine = _engine("Intro\n\nOutro", [_image("p1_1")])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    token = picture_token(page.images[0].image_id)
    assert page.content == f"Intro\n\nOutro\n\n{token}"
    assert page.images[0].mime_type == "image/jpeg"
    assert page.images[0].bbox == (10.0, 20.0, 110.0, 70.0)


async def test_without_a_describer_no_ref_or_token_survives(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    engine = _engine("Intro\n\n![](img_p1_1.png)\n\nMiddle ![Logo](img_p1_2.png) here\n\nOutro", [])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=False)

    assert page.content == "Intro\n\nMiddle Logo here\n\nOutro"
    assert page.images == []


async def test_a_real_pdf_without_a_describer_has_no_ref_or_token(tmp_path: Path) -> None:
    document = await _parser("markdown", pictures=False).parse(
        _write(tmp_path / "a.pdf", _above_and_below)
    )

    content = document.pages[0].content
    assert "![](img_" not in content and "agenticos:picture" not in content
    assert document.pages[0].images == []
    assert _order(content, "Alpha0", "Omega0")


async def test_a_picture_in_a_table_cell_goes_after_the_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    table = "| Name | Photo |\n| --- | --- |\n| Ada | ![Portrait](img_p1_1.png) |\n| Bob | none |"
    engine = _engine(f"Before\n\n{table}\n\nAfter", [_image("p1_1")])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    token = picture_token(page.images[0].image_id)
    assert page.content == (
        "Before\n\n| Name | Photo |\n| --- | --- |\n| Ada | Portrait |\n| Bob | none |"
        f"\n\n{token}\n\nAfter"
    )


async def test_an_inline_ref_puts_the_token_after_its_paragraph(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    engine = _engine(
        "Before\n\nSee ![](img_p1_1.png) for the plan.\nMore words.\n\nAfter", [_image("p1_1")]
    )

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    token = picture_token(page.images[0].image_id)
    assert page.content == f"Before\n\nSee  for the plan.\nMore words.\n\n{token}\n\nAfter"


async def test_a_duplicate_ref_takes_the_next_unused_copy_on_its_page() -> None:
    images = [
        _image("p2_1", duplicate_of="p1_1", page=2),
        _image("p2_2", duplicate_of="p1_1", page=2),
    ]
    tokens = {"p2_1": "<T1>", "p2_2": "<T2>"}

    text, unmatched = markdown_with_tokens(
        "![](img_p1_1.png)\n\nmid\n\n![](img_p1_1.png)", images, tokens
    )

    assert text == "<T1>\n\nmid\n\n<T2>"
    assert unmatched == 0


async def test_a_ref_naming_a_used_image_without_copies_is_unmatched() -> None:
    text, unmatched = markdown_with_tokens(
        "![a](img_p1_1.png)\n\n![b](img_p1_1.png)", [_image("p1_1")], {"p1_1": "<T>"}
    )

    assert text == "<T>\n\nb"
    assert unmatched == 1


async def test_a_ref_whose_picture_could_not_be_extracted_counts_as_a_failed_picture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """LiteParse names a picture it could not decode: the warning must say one was lost."""
    engine = _engine("Before\n\n![](img_p1_1.png)\n\n![](img_p1_2.png)\n\nAfter", [_image("p1_1")])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    assert page.missing_pictures == 1


async def test_without_a_describer_a_lost_ref_is_not_counted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    engine = _engine("Before\n\n![](img_p1_2.png)\n\nAfter", [])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=False)

    assert page.missing_pictures == 0


def _token_lines_are_alone(content: str) -> bool:
    lines = content.split("\n")
    for index, line in enumerate(lines):
        if "agenticos:picture" in line:
            if not _TOKEN.fullmatch(line):
                return False
            if index and lines[index - 1] != "":
                return False
            if index + 1 < len(lines) and lines[index + 1] != "":
                return False
    return True


async def test_a_text_page_places_the_picture_between_its_paragraphs(tmp_path: Path) -> None:
    document = await _parser("text").parse(_write(tmp_path / "a.pdf", _above_and_below))

    content = document.pages[0].content
    image = document.pages[0].images[0]
    assert document.pages[0].dialect == "text"
    assert _order(content, "Alpha0", picture_token(image.image_id), "Omega0")
    assert _token_lines_are_alone(content)


async def test_a_picture_beside_text_goes_after_the_lines_it_sits_beside(tmp_path: Path) -> None:
    def build(pdf: Any) -> None:
        page = pdf.new_page()
        _text(page, (50, 60, 545, 100), _words("alpha"))
        page.insert_image(pymupdf.Rect(50, 130, 200, 230), stream=_png(60))
        _text(page, (220, 130, 545, 230), _words("beside", 40))
        _text(page, (50, 260, 545, 300), _words("omega"))

    document = await _parser("text").parse(_write(tmp_path / "a.pdf", build))

    content = document.pages[0].content
    token = picture_token(document.pages[0].images[0].image_id)
    assert _order(content, "Alpha0", "Beside0", token, "Omega0")
    assert _token_lines_are_alone(content)


async def test_a_picture_after_a_table_goes_after_the_table(tmp_path: Path) -> None:
    def build(pdf: Any) -> None:
        page = pdf.new_page()
        _text(page, (50, 60, 545, 90), _words("alpha", 6))
        page.insert_text((60, 140), "rowone  1  2  3", fontsize=10)
        page.insert_text((60, 160), "rowtwo  4  5  6", fontsize=10)
        page.insert_text((60, 180), "rowthree  7  8  9", fontsize=10)
        page.insert_image(pymupdf.Rect(50, 220, 250, 320), stream=_png(70))
        _text(page, (50, 340, 545, 380), _words("omega", 6))

    document = await _parser("text").parse(_write(tmp_path / "a.pdf", build))

    content = document.pages[0].content
    token = picture_token(document.pages[0].images[0].image_id)
    assert _order(content, "rowthree", token, "Omega0")
    assert _token_lines_are_alone(content)


async def test_two_columns_put_the_picture_after_the_column_it_belongs_to(tmp_path: Path) -> None:
    def build(pdf: Any) -> None:
        page = pdf.new_page()
        _text(page, (50, 60, 280, 200), _words("Left", 30))
        _text(page, (310, 60, 545, 200), _words("Right", 30))
        page.insert_image(pymupdf.Rect(50, 220, 250, 320), stream=_png(80))
        _text(page, (50, 340, 545, 400), _words("omega", 6))

    document = await _parser("text").parse(_write(tmp_path / "a.pdf", build))

    content = document.pages[0].content
    token = picture_token(document.pages[0].images[0].image_id)
    assert content.index("Left0") < content.index(token) < content.index("Omega0")
    assert content.index("Right29") < content.index(token)
    assert _token_lines_are_alone(content)


def _text_page(text: str, items: list[str], blocks: list[Any] | None) -> SimpleNamespace:
    return SimpleNamespace(
        page_num=1,
        width=600.0,
        height=800.0,
        text=text,
        markdown="",
        text_items=[
            SimpleNamespace(text=item, x=0.0, y=0.0, width=0.0, height=0.0, rotation=0.0)
            for item in items
        ],
        blocks=blocks,
        page_label=None,
        vector_graphics=None,
        structure_tree=None,
        annotations=None,
    )


def _block(kind: str, indices: list[int], *, block_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(kind=kind, id=block_id, text_item_indices=indices, bbox=None)


async def test_a_scan_miss_sends_every_picture_to_the_page_end() -> None:
    page = _text_page(
        "first line\nsecond line",
        ["first line", "not on the page"],
        [_block("paragraph", [0, 1]), _block("figure", [], block_id="p1_1")],
    )

    text = text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"})

    assert text == "first line\nsecond line\n\n<T>"


async def test_a_picture_without_a_figure_block_goes_to_the_page_end() -> None:
    page = _text_page(
        "one\ntwo", ["one", "two"], [_block("paragraph", [0]), _block("paragraph", [1])]
    )

    text = text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"})

    assert text == "one\ntwo\n\n<T>"


async def test_a_picture_before_all_text_goes_first() -> None:
    page = _text_page(
        "one\ntwo",
        ["one", "two"],
        [_block("figure", [], block_id="p1_1"), _block("paragraph", [0]), _block("paragraph", [1])],
    )

    text = text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"})

    assert text == "<T>\n\none\ntwo"


async def test_a_picture_never_cuts_a_block_that_spans_lines() -> None:
    page = _text_page(
        "a\nb\nc\nd",
        ["a", "b", "c", "d"],
        [
            _block("paragraph", [0, 1]),
            _block("figure", [], block_id="p1_1"),
            _block("paragraph", [2, 3]),
        ],
    )

    assert text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"}) == "a\nb\n\n<T>\n\nc\nd"

    interleaved = _text_page(
        "a\nb\nc\nd",
        ["a", "b", "c", "d"],
        [
            _block("paragraph", [0, 2]),
            _block("figure", [], block_id="p1_1"),
            _block("paragraph", [1, 3]),
        ],
    )
    # The first block covers lines 0 to 2 and the second 1 to 3, so no line boundary is clean
    # before the last line: the token follows the last line.
    assert text_with_tokens(interleaved, [_image("p1_1")], {"p1_1": "<T>"}) == "a\nb\nc\nd\n\n<T>"


async def test_a_table_block_takes_the_items_inside_its_box() -> None:
    items = [
        SimpleNamespace(text="head", rotation=0.0, x=10.0, y=10.0, width=20.0, height=10.0),
        SimpleNamespace(text="cell", rotation=0.0, x=10.0, y=30.0, width=20.0, height=10.0),
        SimpleNamespace(text="tail", rotation=0.0, x=10.0, y=90.0, width=20.0, height=10.0),
    ]
    table = SimpleNamespace(
        kind="table",
        id=None,
        text_item_indices=[],
        bbox=SimpleNamespace(x=0.0, y=0.0, width=100.0, height=50.0),
    )
    page = SimpleNamespace(
        page_num=1,
        width=600.0,
        height=800.0,
        text="head\ncell\ntail",
        markdown="",
        page_label=None,
        text_items=items,
        blocks=[table, _block("figure", [], block_id="p1_1"), _block("paragraph", [2])],
        structure_tree=None,
        annotations=None,
    )

    assert text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"}) == "head\ncell\n\n<T>\n\ntail"


async def test_more_tokens_go_after_their_lines_and_gone_lines_leave() -> None:
    page = _text_page("label\nkept\nlabel two\nlast", ["label", "kept", "label two", "last"], None)

    text = text_with_tokens(
        page, [], {}, placed={-1: ["<A>"], 0: ["<B>"], 2: ["<C>"], None: ["<D>"]}, gone={0, 2}
    )

    assert text == "<A>\n\n<B>\n\nkept\n\n<C>\n\nlast\n\n<D>"


async def test_a_page_with_no_blocks_sends_pictures_to_the_end() -> None:
    page = _text_page("one", ["one"], None)

    assert text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"}) == "one\n\n<T>"


async def test_a_markdown_page_that_fell_back_to_text_follows_the_text_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = _text_page(
        "one\ntwo",
        ["one", "two"],
        [_block("paragraph", [0]), _block("figure", [], block_id="p1_1"), _block("paragraph", [1])],
    )
    page.markdown = ""
    engine = SimpleNamespace(
        parse=lambda _path: SimpleNamespace(pages=[page], images=[_image("p1_1")])
    )

    result = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    token = picture_token(result.images[0].image_id)
    assert result.content == f"one\n\n{token}\n\ntwo"
    assert result.dialect == "text"


@pytest.mark.parametrize(("describer", "expected"), [(_Describer(), True), (None, False)])
def test_the_factory_extracts_pictures_only_with_a_describer(
    describer: BaseImageDescriber | None, expected: bool
) -> None:
    settings = RAGSettings(pdf_parser=PdfParser(method="liteparse"))

    parser = PdfParserFactory.create("liteparse", settings, image_describer=describer)

    assert isinstance(parser, LiteParseParser) and parser.pictures is expected


def test_pictures_ask_the_engine_for_images_and_blocks() -> None:
    on, off = _parser("text"), _parser("text", pictures=False)

    assert on._options["extract_images"] is True and on._options["extract_blocks"] is True
    assert "extract_images" not in off._options and "extract_blocks" not in off._options


async def test_an_empty_item_is_skipped_and_a_repeated_word_takes_each_of_its_places() -> None:
    page = _text_page(
        "the cat the dog\nsecond",
        ["the", "", "cat", "the", "dog", "second"],
        [
            _block("paragraph", [0, 1, 2, 3, 4]),
            _block("figure", [], block_id="p1_1"),
            _block("paragraph", [5]),
        ],
    )

    assert (
        text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"})
        == "the cat the dog\n\n<T>\n\nsecond"
    )


async def test_an_item_whose_words_a_shorter_one_already_took_stays_on_its_line() -> None:
    page = _text_page(
        "information in\nnext",
        ["in", "information", "next"],
        [
            _block("paragraph", [0, 1]),
            _block("figure", [], block_id="p1_1"),
            _block("paragraph", [2]),
        ],
    )

    assert (
        text_with_tokens(page, [_image("p1_1")], {"p1_1": "<T>"}) == "information in\n\n<T>\n\nnext"
    )


async def test_an_image_without_bytes_is_not_placed_and_its_ref_goes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    empty = _image("p1_1")
    empty.bytes = b""
    engine = _engine("Intro\n\n![Photo](img_p1_1.png)\n\nOutro", [empty])

    page = await _parse_with(monkeypatch, tmp_path, engine, pictures=True)

    assert page.content == "Intro\n\nPhoto\n\nOutro" and page.images == []


async def test_a_ref_inside_a_code_block_puts_the_token_after_the_block() -> None:
    """A token inside a fence would make the description part of the code."""
    text, unmatched = markdown_with_tokens(
        "Before\n\n```\ncode\n\n![alt](img_p1_1.png)\n\nmore\n```\n\nAfter",
        [_image("p1_1")],
        {"p1_1": "<T>"},
    )

    assert text == "Before\n\n```\ncode\n\nalt\n\nmore\n```\n\n<T>\n\nAfter"
    assert unmatched == 0
