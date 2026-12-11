"""What a PyMuPDF page draws around its text and pictures: highlights, alt text, picture links.

The helpers are driven with hand-built drawings and boxes; the corpus
(`test_pdf_corpus`) reads the same marks from exported PDFs end to end.
"""

from typing import Any

import pymupdf
import pytest

from app.services.rag import _figures, _text_layer
from app.services.rag._pymupdf_page import (
    highlight_fills,
    picture_link,
    picture_links,
    visible_paths,
    with_alt_text,
    with_links,
)
from app.services.rag._structure import Figure, PageTags
from app.services.rag._text_layer import WebLink
from app.services.rag.models import DocumentImage

_LINE = _figures.Line(
    box=(100.0, 100.0, 300.0, 110.0), text="Store it for one day.", size=10.0, block=0
)


def _fill(
    box: tuple[float, float, float, float],
    colour: tuple[float, ...] | None = (1.0, 1.0, 0.0),
    *,
    opacity: float | None = None,
) -> dict[str, Any]:
    return {
        "type": "f",
        "fill": colour,
        "fill_opacity": opacity,
        "rect": pymupdf.Rect(box),
        "items": [],
    }


def test_a_highlighters_fill_behind_a_line_is_a_highlight() -> None:
    assert highlight_fills([_fill((150, 98, 220, 112))], [_LINE], []) == [(150, 98, 220, 112)]


@pytest.mark.parametrize(
    "drawing",
    [
        _fill((150, 98, 220, 112), (0.95, 0.95, 0.95)),
        _fill((150, 98, 220, 112), None),
        _fill((150, 98, 220, 112), (1.0,)),
        _fill((150, 98, 220, 112), opacity=0.1),
        _fill((150, 98, 220, 112), opacity=0.0),
        _fill((150, 105, 220, 105)),
        _fill((150, 60, 220, 160)),
        _fill((150, 120, 220, 130)),
        _fill((320, 98, 400, 112)),
    ],
    ids=["grey", "no-fill", "not-rgb", "faint", "invisible", "flat", "too-tall", "below", "beside"],
)
def test_other_fills_are_no_highlight(drawing: dict[str, Any]) -> None:
    assert highlight_fills([drawing], [_LINE], []) == []


def test_fills_past_the_pages_work_against_tables_and_lines_are_no_highlights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fill = _fill((150, 98, 220, 112))
    elsewhere = (400.0, 400.0, 500.0, 500.0)
    assert highlight_fills([fill], [_LINE], [elsewhere]) == [(150.0, 98.0, 220.0, 112.0)]

    # One fill against one table and one line costs two.
    monkeypatch.setattr(_text_layer, "PAGE_WORK", 1)
    assert highlight_fills([fill], [_LINE], [elsewhere]) == []


def test_a_shaded_cell_is_left_to_its_table() -> None:
    table = (90.0, 90.0, 400.0, 200.0)

    assert highlight_fills([_fill((150, 98, 220, 112))], [_LINE], [table]) == []


def test_a_picture_takes_the_alt_text_of_the_figure_it_sits_in() -> None:
    inside = DocumentImage(bbox=(10.0, 10.0, 50.0, 50.0))
    outside = DocumentImage(bbox=(200.0, 200.0, 250.0, 250.0))
    unplaced = DocumentImage()
    tags = PageTags(
        figures=(Figure((9.0, 9.0, 51.0, 51.0), "Main hall"), Figure((0, 0, 600, 800), None))
    )

    with_alt_text([inside, outside, unplaced], tags)

    assert [inside.alt_text, outside.alt_text, unplaced.alt_text] == ["Main hall", None, None]


def test_pictures_take_no_alt_text_past_the_pages_work_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Every picture against every figure with alternative text: a page of a
    # thousand pictures under fifty thousand figure tags is not matched at all.
    inside = DocumentImage(bbox=(10.0, 10.0, 50.0, 50.0))
    other = DocumentImage(bbox=(200.0, 200.0, 250.0, 250.0))
    tags = PageTags(
        figures=(Figure((9.0, 9.0, 51.0, 51.0), "Main hall"), Figure((0, 0, 1, 1), "Map"))
    )
    monkeypatch.setattr(_text_layer, "PAGE_WORK", 3)

    with_alt_text([inside, other], tags)

    assert [inside.alt_text, other.alt_text] == [None, None]


def test_a_picture_takes_the_link_drawn_over_it() -> None:
    linked = DocumentImage(bbox=(10.0, 10.0, 110.0, 110.0))
    unplaced = DocumentImage()
    link = WebLink((10.0, 10.0, 110.0, 40.0), "https://example.org/full.png")

    with_links([linked, unplaced], [link])

    assert [linked.link, unplaced.link] == ["https://example.org/full.png", None]


@pytest.mark.parametrize(
    ("area", "uri", "found"),
    [
        ((0.0, 0.0, 100.0, 100.0), "https://example.org/a", "https://example.org/a"),
        ((50.0, 0.0, 150.0, 100.0), "https://example.org/a", "https://example.org/a"),
        ((60.0, 0.0, 160.0, 100.0), "https://example.org/a", None),
        ((0.0, 0.0, 100.0, 100.0), "javascript:alert(1)", None),
        ((10.0, 10.0, 10.0, 50.0), "https://example.org/a", None),
        ((200.0, 0.0, 300.0, 100.0), "https://example.org/a", None),
    ],
    ids=["covers", "half-on", "under-half", "unsafe", "no-area", "beside"],
)
def test_a_link_is_a_pictures_when_half_of_it_lies_on_the_picture(
    area: tuple[float, float, float, float], uri: str, found: str | None
) -> None:
    assert picture_link((0.0, 0.0, 100.0, 100.0), [(area, uri)]) == found


def test_pictures_are_linked_only_within_the_pages_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every picture is held against every link: a file of many of each would make
    # the page's work their product, so past the bound no picture gets a link.
    from app.services.rag import _text_layer

    link = ((0.0, 0.0, 100.0, 100.0), "https://example.org/a")
    pictures = [(0.0, 0.0, 100.0, 100.0), None, (0.0, 0.0, 100.0, 100.0)]
    monkeypatch.setattr(_text_layer, "PAGE_WORK", 4)

    assert picture_links(pictures, [link, link]) == [
        "https://example.org/a",
        None,
        "https://example.org/a",
    ]
    assert picture_links(pictures, [link, link, link]) == [None, None, None]


def test_fills_past_the_pages_work_are_kept_as_drawn(monkeypatch: pytest.MonkeyPatch) -> None:
    frame, first, second = (
        _fill((0, 0, 100, 100)),
        _fill((10, 10, 20, 20)),
        _fill((30, 30, 40, 40)),
    )
    # Painted over the frame in its own colour, the two fills inside it show nothing.
    assert visible_paths([frame, first, second]) == [frame]

    # The first inside fill is still compared; its comparison passes a bound of none.
    monkeypatch.setattr(_text_layer, "PAGE_WORK", 0)
    assert visible_paths([frame, first, second]) == [frame, second]
