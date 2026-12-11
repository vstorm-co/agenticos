"""The drawn-figure rule: hand-built geometry for every branch, PyMuPDF pages for realistic ones.

The PyMuPDF pages go through a small adapter written here, the way a parser hands its
page to the rule: painted paths without paint in the page colour, text lines with their
engine block, `find_tables` with its cells, and the page's raster pictures.
"""

import itertools
from collections.abc import Callable
from typing import Any

import pymupdf
import pytest

from app.services.rag import _figures
from app.services.rag._figures import (
    Box,
    Figure,
    Line,
    Path,
    Table,
    _components,
    _Grid,
    _joined,
    _labels,
    _merged,
    _runs,
    _structural,
    body_line_height,
    figures,
    ruling_tables,
    touching,
)
from app.services.rag._pymupdf_page import figure_paths

PAGE: Box = (0.0, 0.0, 600.0, 800.0)
BODY = 12.0


def rect(x0: float, y0: float, x1: float, y1: float, width: float = 1.0) -> Path:
    return Path((x0, y0, x1, y1), width, True)


def curve(x0: float, y0: float, x1: float, y1: float, width: float = 1.0) -> Path:
    return Path((x0, y0, x1, y1), width, False)


def text(x0: float, y0: float, words: str, block: int, size: float = BODY) -> Line:
    return Line((x0, y0, x0 + 6 * len(words), y0 + size), words, size, block)


def prose(top: float, rows: int = 4, block: int = 100) -> list[Line]:
    """A paragraph of body text, which sets the page's body line height."""
    return [text(50, top + k * BODY, "body text of the page " * 3, block) for k in range(rows)]


def find(page: Box = PAGE, paths=(), lines=(), tables=(), rasters=()) -> list[Figure]:
    return figures(page, list(paths), list(lines), list(tables), list(rasters))


def test_page_without_paths_has_no_figures() -> None:
    assert find(lines=prose(50)) == []


def test_drawings_on_a_page_without_text_are_one_picture() -> None:
    found = find(paths=[curve(50, 50, 100, 100), curve(400, 600, 450, 650)])

    assert [f.box for f in found] == [(50, 50, 450, 650)]
    assert found[0].labels == ()


def test_touching_shapes_near_each_other_are_one_figure() -> None:
    boxes = [rect(100, 300, 160, 340), rect(200, 300, 260, 340), curve(160, 318, 200, 322)]
    found = find(paths=boxes, lines=prose(50))

    assert [f.box for f in found] == [(100, 300, 260, 340)]


def test_drawings_further_apart_than_a_body_line_are_separate_figures() -> None:
    found = find(paths=[curve(100, 300, 160, 340), curve(100, 360, 160, 400)], lines=prose(50))

    assert sorted(f.box for f in found) == [(100, 300, 160, 340), (100, 360, 160, 400)]


def test_drawings_with_a_line_of_text_between_them_are_separate_figures() -> None:
    caption = text(100, 341, "a", 1, size=7.0)
    found = find(
        paths=[curve(100, 300, 160, 340), curve(100, 349, 160, 389)],
        lines=[*prose(50), caption],
    )

    assert len(found) == 2


def test_text_beside_the_gap_does_not_separate_drawings() -> None:
    aside = text(300, 341, "aside", 1, size=7.0)
    found = find(
        paths=[curve(100, 300, 160, 340), curve(100, 349, 160, 389)],
        lines=[*prose(50), aside],
    )

    assert [f.box for f in found] == [(100, 300, 160, 389)]


def test_drawings_apart_diagonally_measure_the_strip_between_corners() -> None:
    found = find(paths=[curve(100, 300, 160, 340), curve(165, 345, 225, 385)], lines=prose(50))

    assert [f.box for f in found] == [(100, 300, 225, 385)]


def test_overlapping_drawings_with_a_label_across_both_stay_one_figure() -> None:
    label = text(130, 320, "x", 1)
    found = find(
        paths=[curve(100, 300, 160, 340), curve(140, 310, 200, 350)], lines=[*prose(50), label]
    )

    assert [f.box for f in found] == [(100, 300, 200, 350)]


def test_a_panel_does_not_swallow_the_shapes_on_it() -> None:
    panel = Path((50, 200, 550, 700), 0.0, True)
    shapes = [curve(100, 300, 160, 340)]
    text_on_panel = [text(60, 600 + k * BODY, "panel text " * 5, 7) for k in range(3)]
    found = find(paths=[panel, *shapes], lines=[*prose(50), *text_on_panel])

    assert [f.box for f in found] == [(100, 300, 160, 340)]


def test_a_rule_does_not_join_text_drawings_alongside_it() -> None:
    rule = rect(50, 400, 550, 400.5)
    shape = curve(100, 404, 160, 444)
    found = find(paths=[rule, shape], lines=prose(50))

    assert [f.box for f in found] == [(100, 404, 160, 444)]


def test_a_vertical_rule_does_not_join_a_drawing_alongside_it() -> None:
    rule = rect(300, 100, 300.5, 700)
    shape = curve(304, 300, 364, 340)
    found = find(paths=[rule, shape], lines=prose(720))

    assert [f.box for f in found] == [(304, 300, 364, 340)]


def test_a_connector_joins_what_lies_past_its_end() -> None:
    shape = curve(100, 300, 160, 340)
    connector = rect(165, 320, 260, 320.5)
    other = curve(265, 300, 325, 340)
    found = find(paths=[shape, connector, other], lines=prose(50))

    assert [f.box for f in found] == [(100, 300, 325, 340)]


def test_a_vertical_connector_joins_what_lies_past_its_end() -> None:
    top = curve(100, 300, 160, 340)
    connector = rect(130, 345, 130.5, 400)
    bottom = curve(100, 405, 160, 445)
    found = find(paths=[top, connector, bottom], lines=prose(50))

    assert [f.box for f in found] == [(100, 300, 160, 445)]


def test_a_thick_curved_stroke_is_not_a_rule() -> None:
    swash = curve(50, 400, 550, 400.5)
    shape = curve(100, 404, 160, 444)
    found = find(paths=[swash, shape], lines=prose(50))

    assert [f.box for f in found] == [(50, 400, 550, 444)]


def test_ink_smaller_than_a_body_line_is_typographic() -> None:
    bullet = curve(40, 52, 46, 58)
    assert find(paths=[bullet], lines=prose(50)) == []


def test_a_drawing_on_a_raster_picture_is_its_overlay() -> None:
    arrow = curve(120, 320, 200, 380)
    assert find(paths=[arrow], lines=prose(50), rasters=[(100, 300, 300, 500)]) == []


def test_a_frame_band_or_background_is_not_a_figure() -> None:
    border = [rect(20, 20, 580, 20.5), rect(20, 779.5, 580, 780)]
    border += [rect(20, 20, 20.5, 780), rect(579.5, 20, 580, 780)]
    band = Path((0, 0, 600, 60), 0.0, True)
    assert find(paths=border, lines=prose(100)) == []
    assert find(paths=[band], lines=prose(100)) == []


def test_a_frame_with_gaps_at_its_corners_or_a_drop_shadow_is_not_a_figure() -> None:
    """Corners or a shadow less than a body line off leave no room for anything beside them."""
    gaps = [rect(103, 300, 397, 300.5), rect(103, 499.5, 397, 500)]
    gaps += [rect(100, 303, 100.5, 497), rect(399.5, 303, 400, 497)]
    shadow = [Path((103, 303, 403, 503), 0.0, True), rect(100, 300, 400, 500)]
    lines = [*prose(50), *(text(110, 320 + k * 20, "a line of the section", k) for k in range(5))]

    assert find(paths=gaps, lines=lines) == []
    assert find(paths=shadow, lines=lines) == []


def word_frame(
    x0: float, y0: float, x1: float, y1: float, dividers: tuple[float, ...]
) -> list[Path]:
    """A frame drawn the way a word processor exports a one-column table's borders.

    Every border is a thin fill, the sides are split where a row divider meets them,
    and each joint is a tiny square of its own.
    """
    t = 0.5
    rows = [y0, *dividers, y1]
    paths: list[Path] = []
    for y in rows:
        paths += [Path((x0, y, x0 + t, y + t), 0.0, True), Path((x1, y, x1 + t, y + t), 0.0, True)]
        paths.append(Path((x0 + t, y, x1, y + t), 0.0, True))
    for top, bottom in itertools.pairwise(rows):
        paths.append(Path((x0, top + t, x0 + t, bottom), 0.0, True))
        paths.append(Path((x1, top + t, x1 + t, bottom), 0.0, True))
    return paths


def test_a_frame_split_into_rows_is_not_a_figure() -> None:
    """Its sides come in pieces and its dividers span it: rows of a frame, not a drawing."""
    frame = word_frame(40, 300, 555, 480, dividers=(326,))
    box = (40, 300, 555.5, 480.5)

    assert _structural(frame, list(range(len(frame))), box, BODY) is True
    lines = [
        *prose(50),
        text(45, 308, "Section heading", 1),
        text(45, 340, "A paragraph of the section on one line.", 2),
        text(45, 380, "Another paragraph of the section, also one line.", 3),
    ]
    assert find(paths=frame, lines=lines) == []


def test_pieces_on_one_line_join_and_a_dot_touching_no_line_stays_apart() -> None:
    pieces = [(10.0, 10.0, 100.0, 10.5), (100.5, 10.0, 200.0, 10.5), (10.0, 10.5, 10.5, 50.0)]
    corner = (10.0, 50.0, 10.5, 50.5)
    stray = (300.0, 300.0, 300.5, 300.5)

    runs = _runs([*pieces, corner, stray], 1.0)

    assert sorted(runs) == [(10.0, 10.0, 200.0, 10.5), (10.0, 10.5, 10.5, 50.5), stray]


def test_a_divider_stopping_short_inside_a_frame_is_still_a_drawing() -> None:
    frame = word_frame(40, 300, 555, 480, dividers=())
    stub = Path((40.5, 390, 300, 390.5), 0.0, True)
    paths = [*frame, stub]

    assert _structural(paths, list(range(len(paths))), (40, 300, 555.5, 480.5), BODY) is False


def test_a_box_arranged_inside_a_frame_is_a_figure() -> None:
    frame = rect(100, 300, 400, 500)
    boxes = [rect(150, 350, 200, 380), rect(150, 400, 200, 430)]
    connector = rect(175, 380, 175.5, 400)
    found = find(paths=[frame, *boxes, connector], lines=prose(50))

    assert [f.box for f in found] == [(100, 300, 400, 500)]


def test_segments_that_do_not_outline_a_rectangle_are_judged_one_by_one() -> None:
    stair = [rect(100, 300, 300, 300.5), rect(300, 300, 300.5, 400), rect(300, 400, 500, 400.5)]
    assert _structural(stair, [0, 1, 2], (100, 300, 500, 400.5), BODY) is False
    stub = [rect(100, 300, 300, 300.5), rect(100, 300, 100.5, 350), rect(200, 300, 200.5, 340)]
    assert _structural(stub, [0, 1, 2], (100, 300, 300, 350), BODY) is False


def test_a_frame_holding_only_a_figure_and_its_text_joins_it() -> None:
    frame = rect(80, 280, 420, 520)
    shape = curve(150, 350, 300, 450)
    label = text(160, 390, "pump", 1)
    found = find(paths=[frame, shape], lines=[*prose(50), label])

    assert [f.box for f in found] == [(80, 280, 420, 520)]
    assert found[0].labels == (4,)


def test_a_frame_with_its_own_text_stays_apart_from_the_figure() -> None:
    frame = rect(80, 280, 420, 520)
    shape = curve(150, 350, 300, 450)
    note = text(90, 490, "note under the drawing", 2)
    found = find(paths=[frame, shape], lines=[*prose(50), note])

    assert [f.box for f in found] == [(150, 350, 300, 450)]


def test_a_figure_inside_another_figure_is_part_of_it() -> None:
    outer = curve(100, 300, 400, 600)
    inner = curve(200, 400, 300, 500)
    found = find(paths=[outer, inner], lines=prose(50))

    assert [f.box for f in found] == [(100, 300, 400, 600)]


def test_identical_figure_regions_are_one_figure() -> None:
    first = curve(100, 300, 200, 400)
    second = curve(100, 300, 200, 400)
    note = text(120, 345, "between them is text", 1, size=8.0)
    found = find(paths=[first, second], lines=[*prose(50), note])

    assert [f.box for f in found] == [(100, 300, 200, 400)]


def test_a_line_alone_in_its_shape_is_a_label_and_a_paragraph_is_text() -> None:
    shape = curve(100, 300, 400, 500)
    box_a = rect(120, 320, 220, 360)
    label_a = text(125, 330, "valve", 1)
    para = [text(240, 400 + k * BODY, "paragraph over the art", 2) for k in range(2)]
    found = find(paths=[shape, box_a], lines=[*prose(50), label_a, *para])

    assert found[0].labels == (4,)


def test_two_line_label_in_two_boxes_counts_each_line_as_a_label() -> None:
    shape = curve(100, 300, 400, 500)
    box_a = rect(120, 320, 220, 360)
    box_b = rect(260, 320, 360, 360)
    lines = [text(125, 325, "Chief", 1), text(265, 325, "Officer", 1)]
    found = find(paths=[shape, box_a, box_b], lines=[*prose(50), *lines])

    assert found[0].labels == (4, 5)


def test_labels_one_block_holds_side_by_side_are_each_a_label() -> None:
    # A schematic's `RS` and `0.1 V` on one row, which the engine put in one block.
    shape = curve(100, 300, 400, 500)
    row = [text(130, 450, "0.1 V", 1), text(230, 452, "RS", 1)]
    found = find(paths=[shape], lines=[*prose(50), *row])

    assert found[0].labels == (4, 5)


def test_lines_of_one_block_stacked_in_a_column_stay_a_paragraph() -> None:
    shape = curve(100, 300, 400, 500)
    para = [text(130, 400, "a note set", 1), text(140, 412, "on the art", 1)]
    found = find(paths=[shape], lines=[*prose(50), *para])

    assert found[0].labels == ()


def test_a_block_mate_of_a_label_beside_the_drawing_is_a_label() -> None:
    # `VOUT` inside, and `VLM61` past the arrow that points at it, in one block.
    shape = curve(100, 300, 400, 500)
    inside = text(300, 400, "VOUT", 1)
    beside = text(430, 388, "VLM61", 1)
    below = text(480, 530, "later", 1)
    found = find(paths=[shape], lines=[*prose(50), inside, beside, below])

    assert found[0].labels == (4, 5)
    assert found[0].render[2] == beside.box[2]


def test_a_line_beside_the_drawing_in_no_labels_block_stays_text() -> None:
    shape = curve(100, 300, 400, 500)
    inside = text(300, 400, "VOUT", 1)
    beside = text(430, 388, "aside", 2)
    found = find(paths=[shape], lines=[*prose(50), inside, beside])

    assert found[0].labels == (4,)


def test_text_set_next_to_a_figure_is_rendered_and_stays() -> None:
    shape = curve(100, 300, 400, 500)
    caption = text(100, 505, "Figure 1. The plant", 1)
    far = text(100, 560, "Later prose", 2)
    found = find(paths=[shape], lines=[*prose(50), caption, far])

    assert found[0].labels == ()
    assert found[0].render == (100, 300, 400, 517)


def test_text_wider_than_the_figure_is_not_its_caption() -> None:
    shape = curve(100, 300, 160, 340)
    line = text(50, 342, "a long sentence that runs well past the drawing", 1)
    found = find(paths=[shape], lines=[*prose(50), line])

    assert found[0].render == (100, 300, 160, 340)


def test_the_render_is_clipped_to_the_page() -> None:
    bleed = curve(-20, 300, 160, 340)
    found = find(paths=[bleed], lines=prose(50))

    assert found[0].render == (0, 300, 160, 340)


def test_body_line_ignores_lines_on_drawings_and_falls_back_to_all() -> None:
    diagram = [curve(100, 300, 400, 500)]
    labels = [text(110, 310 + k * 9, "label text " * 4, k, size=9.0) for k in range(10)]
    assert body_line_height([*labels, *prose(50, rows=2)], diagram) == BODY
    assert body_line_height(labels, diagram) == 9.0
    assert body_line_height([], diagram) is None


def test_paths_touch_within_half_their_own_stroke_not_the_pages_widest() -> None:
    thick = curve(400, 400, 500, 500, width=6.0)
    near = [curve(100, 100, 110, 110, width=0.0), curve(112, 100, 122, 110, width=0.0)]
    touching = curve(110.4, 100, 111.6, 110, width=0.0)

    assert len(_components([thick, *near])) == 3
    assert len(_components([thick, *near, touching])) == 2


def test_the_grid_finds_neighbours_across_cells_and_nothing_when_empty() -> None:
    boxes: list[Box] = [(0, 0, 1, 1), (1.4, 0, 2, 1), (500, 500, 501, 501), (0, 0, 600, 600)]
    grid = _Grid(boxes, 0.5)

    assert sorted(grid.pairs()) == [(0, 1), (0, 3), (1, 3), (2, 3)]
    assert _Grid([], 0.0).near((0, 0, 10, 10)) == set()


def test_a_flat_drawing_far_wider_than_the_page_makes_a_few_cells() -> None:
    """A zero-height line a billion points long must not make a cell per point."""
    grid = _Grid([(0, 100, 1e9, 100), (10, 90, 20, 110)], 0.0)

    assert len(grid._cells) <= 4
    assert sorted(grid.pairs()) == [(0, 1)]


def test_a_table_with_straight_ruling_is_kept() -> None:
    table = Table((100, 100, 300, 200), ((100, 100, 200, 150), (200, 100, 300, 150)))
    ruling = [rect(100, 100, 300, 100.5), rect(200, 100, 200.5, 200)]
    assert ruling_tables([table], ruling) == [0]


def test_a_line_leaving_the_table_makes_it_a_drawing_within_the_pages_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = Table((100, 100, 300, 200), ((100, 100, 200, 150), (200, 100, 300, 150)))
    # A connector from inside the table running 50 points out of its right edge.
    connector = rect(250, 125, 350, 125.5)
    assert ruling_tables([table], [connector]) == []

    # One table against one line is past a bound of none: the check is not made.
    monkeypatch.setattr(_figures, "PAGE_WORK", 0)
    assert ruling_tables([table], [connector]) == [0]


def test_curves_inside_one_cell_or_framing_the_table_keep_it() -> None:
    table = Table((100, 100, 300, 200), ((100, 100, 200, 150), (200, 100, 300, 150)))
    tick = curve(140, 110, 160, 130)
    rounded = curve(99, 99, 301, 201)
    header_band = curve(100, 100, 300, 120)
    assert ruling_tables([table], [tick, rounded, header_band]) == [0]


def test_curves_crossing_cell_ruling_make_the_table_a_drawing() -> None:
    table = Table((100, 100, 300, 200), ((100, 100, 200, 150), (200, 100, 300, 150)))
    dot = curve(196, 120, 204, 128)
    elsewhere = curve(400, 400, 420, 420)
    assert ruling_tables([table], [dot, elsewhere]) == []


def test_paths_inside_an_accepted_table_leave_the_page() -> None:
    table = Table((100, 300, 400, 500), ((100, 300, 250, 400), (250, 300, 400, 400)))
    tick = curve(140, 340, 160, 360)
    grid = [rect(100, 300, 400, 300.5), rect(250, 300, 250.5, 500)]
    assert find(paths=[tick, *grid], lines=prose(50), tables=[table]) == []


def test_a_drawing_with_an_accepted_tables_extent_is_its_ruling() -> None:
    table = Table((100, 300, 400, 500), ())
    outline = curve(98, 298, 402, 502, width=4.0)
    found = find(paths=[outline], lines=prose(50), tables=[table])

    assert found == []


def test_a_figure_beside_a_table_is_found_and_the_table_is_not() -> None:
    table = Table((50, 300, 280, 500), ((50, 300, 165, 400), (165, 300, 280, 400)))
    grid = [rect(50, 300, 280, 300.5), rect(165, 300, 165.5, 500), rect(50, 400, 280, 400.5)]
    drawing = curve(320, 300, 550, 500)
    found = find(paths=[*grid, drawing], lines=prose(50), tables=[table])

    assert [f.box for f in found] == [(320, 300, 550, 500)]


def test_code_chips_on_neighbouring_lines_of_a_sentence_are_not_a_figure() -> None:
    # A web page's code chips: one has a sentence run through it, the other holds a
    # word of its own font with the sentence going on beside it. Each is lower than a
    # line; together they would be a drawing taller than one.
    lines = [
        *prose(50),
        text(50, 300, "The page calls agenticos.onData(render), which runs", 1),
        text(50, 316, "with the first data and on every refresh;", 1),
        text(300, 316, "agenticos.data", 1),
        text(390, 316, "is a Promise", 1),
    ]
    chips = [rect(130, 299, 290, 313, 0.0), rect(298, 315, 386, 329, 0.0)]

    assert find(paths=chips, lines=lines) == []


def test_code_chips_past_the_pages_work_bound_are_read_as_drawings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Matching boxes to the lines around them stops at the page's bound; the chips
    # not looked at by then are what they would be without the search.
    lines = [
        *prose(50),
        text(50, 300, "The page calls agenticos.onData(render), which runs", 1),
        text(50, 316, "with the first data and on every refresh;", 1),
        text(300, 316, "agenticos.data", 1),
        text(390, 316, "is a Promise", 1),
    ]
    chips = [rect(130, 299, 290, 313, 0.0), rect(298, 315, 386, 329, 0.0)]
    monkeypatch.setattr(_figures, "PAGE_WORK", 0)

    assert [f.box for f in find(paths=chips, lines=lines)] == [(130, 299, 386, 329)]


def test_boxes_holding_their_labels_and_a_legend_swatch_stay_a_figure() -> None:
    # A diagram's box holds its label with no sentence running on beside it; a
    # legend's swatch has its label beside it but holds no text.
    lines = [*prose(50), text(105, 301, "Load", 1), text(195, 309, "Store", 2)]
    lines.append(text(268, 300, "legend", 3))
    load, store = rect(100, 300, 160, 314, 0.0), rect(190, 300, 250, 330, 0.0)
    wire, swatch = curve(160, 306, 190, 308), rect(256, 302, 264, 310, 0.0)

    found = find(paths=[load, store, wire, swatch], lines=lines)

    assert [f.box for f in found] == [(100, 300, 264, 330)]


def test_a_shape_that_is_not_a_box_is_never_a_text_background() -> None:
    lines = [*prose(50), text(50, 300, "a sentence that runs through a curve", 1)]
    marks = [curve(130, 299, 190, 313), curve(130, 315, 190, 329)]

    assert [f.box for f in find(paths=marks, lines=lines)] == [(130, 299, 190, 329)]


def test_touching_reports_the_drawings_whose_ink_reaches_a_box() -> None:
    picture = (100.0, 100.0, 300.0, 200.0)
    leader = [curve(300, 150, 360, 150.5), curve(360, 140, 380, 160)]
    inside = curve(150, 120, 200, 160)
    frame = rect(60, 60, 400, 240)
    apart = curve(400, 400, 450, 450)

    found = touching([*leader, inside, frame, apart], [picture])

    assert found == [(300, 140, 380, 160)]


def mupdf_page(page: pymupdf.Page) -> tuple[Box, list[Path], list[Line], list[Table], list[Box]]:
    """The rule's inputs read from a PyMuPDF page."""
    paths = figure_paths(page.get_drawings())
    lines = []
    for number, block in enumerate(page.get_text("dict")["blocks"]):
        for ln in block.get("lines", ()):
            words = "".join(s["text"] for s in ln["spans"])
            if words.strip():
                lines.append(Line(tuple(ln["bbox"]), words, ln["bbox"][3] - ln["bbox"][1], number))
    tables = [
        Table(tuple(t.bbox), tuple(tuple(c) for c in t.cells if c is not None))
        for t in page.find_tables().tables
    ]
    rasters = [tuple(i["bbox"]) for i in page.get_image_info()]
    return tuple(page.rect), paths, lines, tables, rasters


def read(draw: Callable[[pymupdf.Page], None], body: bool) -> tuple[list[Figure], list[Line]]:
    """The figures and text lines of a generated A4 page; `body` adds prose at the top."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    if body:
        page.insert_textbox(
            (50, 50, 545, 140), "The body text of this page runs on for a while. " * 12, fontsize=10
        )
    draw(page)
    page_box, paths, lines, tables, rasters = mupdf_page(page)
    return figures(page_box, paths, lines, tables, rasters), lines


def on_page(draw: Callable[[pymupdf.Page], None], body: bool = True) -> list[Figure]:
    return read(draw, body)[0]


def label_texts(draw: Callable[[pymupdf.Page], None], body: bool = True) -> list[str]:
    found, lines = read(draw, body)
    return [lines[k].text.strip() for f in found for k in f.labels]


def test_pdf_page_border_is_not_a_figure() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.draw_rect((20, 20, 575, 822), color=(0, 0, 0), width=1)

    assert on_page(draw) == []


def test_pdf_header_band_is_not_a_figure() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.draw_rect((0, 0, 595, 40), color=None, fill=(0.1, 0.2, 0.5))
        page.insert_text((50, 28), "Quarterly report", fontsize=14, color=(1, 1, 1))

    assert on_page(draw) == []


def test_pdf_rounded_rectangle_is_box_like_and_a_circle_is_not() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect((50, 100, 545, 400), color=(0, 0, 0), width=1, radius=0.05)
    page.draw_circle((300, 600), 80, color=(0, 0, 0), width=1)
    page.draw_oval((100, 700, 500, 780), color=(0, 0, 0), width=1)

    assert [p.boxlike for p in figure_paths(page.get_drawings())] == [True, False, False]


def test_pdf_rounded_frame_round_text_is_not_a_figure() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.draw_rect((50, 200, 545, 420), color=(0.5, 0.5, 0.5), width=1, radius=0.04)
        for k in range(6):
            page.insert_text((62, 230 + k * 30), f"Line {k} of the framed section.", fontsize=10)

    assert on_page(draw) == []


def test_pdf_sections_framed_as_table_rows_keep_their_text() -> None:
    """A brochure page whose sections sit in bordered boxes, a heading row over each."""

    def draw(page: pymupdf.Page) -> None:
        for top, bottom in ((200, 330), (350, 520)):
            for y in (top, top + 26, bottom):
                page.draw_rect((40, y, 555, y + 0.5), color=None, fill=(0, 0, 0))
            for x in (40, 555):
                page.draw_rect((x, top + 0.5, x + 0.5, top + 26), color=None, fill=(0, 0, 0))
                page.draw_rect((x, top + 26.5, x + 0.5, bottom), color=None, fill=(0, 0, 0))
            page.insert_text((46, top + 18), "How the oven works", fontsize=13)
            page.insert_text(
                (46, top + 50), "The oven heats from the top and the bottom.", fontsize=10
            )
            page.insert_text((46, top + 80), "A fan spreads the heat for even baking.", fontsize=10)

    assert on_page(draw) == []
    assert label_texts(draw) == []


def test_pdf_callout_box_and_shaded_paragraph_are_not_figures() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.draw_rect((50, 200, 545, 280), color=(0.2, 0.2, 0.2), fill=(0.9, 0.9, 0.9))
        page.insert_textbox((60, 210, 535, 270), "Note: keep this in mind. " * 8, fontsize=10)
        page.draw_rect((50, 300, 545, 360), color=None, fill=(0.95, 0.95, 0.8))
        page.insert_textbox((60, 305, 535, 355), "A shaded paragraph. " * 10, fontsize=10)

    assert on_page(draw) == []


def flowchart(page: pymupdf.Page) -> None:
    steps = ["Start", "Check input", "Process", "Done"]
    for k, name in enumerate(steps):
        top = 200 + k * 80
        page.draw_rect((220, top, 380, top + 40), color=(0, 0, 0), width=1)
        page.insert_text((235, top + 24), name, fontsize=10)
        if k:
            page.draw_line((300, top - 38), (300, top - 3), color=(0, 0, 0), width=1)
            page.draw_polyline(
                [(296, top - 9), (300, top - 3), (304, top - 9)], color=(0, 0, 0), width=1
            )
    page.insert_text((50, 600), "Figure 2. The steps of the check.", fontsize=10)


def test_pdf_flowchart_with_connectors_and_gaps_is_one_figure_with_its_labels() -> None:
    found = on_page(flowchart)

    assert len(found) == 1
    assert found[0].box[1] == pytest.approx(200, abs=1)
    assert found[0].box[3] == pytest.approx(480, abs=1)
    assert label_texts(flowchart) == ["Start", "Check input", "Process", "Done"]


def order_code(page: pymupdf.Page) -> None:
    """A cake order code whose parts are explained in boxes below, inside a framed section."""
    for y in (300, 326, 470):
        page.draw_rect((40, y, 555, y + 0.5), color=None, fill=(0, 0, 0))
    for x in (40, 555):
        page.draw_rect((x, 300.5, x + 0.5, 326), color=None, fill=(0, 0, 0))
        page.draw_rect((x, 326.5, x + 0.5, 470), color=None, fill=(0, 0, 0))
    page.insert_text((46, 318), "Ordering a celebration cake", fontsize=13)
    page.insert_text((50, 350), "Example order:", fontsize=10)
    parts = [("CAKE-12", 160), ("500", 230), ("CHOC", 290), ("V2", 350)]
    boxes = [
        (50, "Size", ["- CAKE-12: 12 slices"]),
        (170, "Weight", ["- 500: 500 g"]),
        (290, "Flavour", ["- CHOC: chocolate", "- VAN: vanilla"]),
        (410, "Decoration", ["- V2: two tiers"]),
    ]
    for (code, x), (left, title, rows) in zip(parts, boxes, strict=True):
        page.insert_text((x, 350), code, fontsize=10)
        page.draw_line((x, 353), (x + 30, 353), color=(0, 0, 0), width=0.5)
        page.draw_line((x + 15, 353), (x + 15, 370), color=(0, 0, 0), width=0.5)
        page.draw_line((x + 15, 370), (left + 50, 370), color=(0, 0, 0), width=0.5)
        page.draw_line((left + 50, 370), (left + 50, 385), color=(0, 0, 0), width=0.5)
        page.draw_rect((left, 385, left + 110, 450), color=(0, 0, 0), width=0.5)
        page.insert_text((left + 5, 398), title, fontsize=10)
        for k, row in enumerate(rows):
            page.insert_text((left + 5, 412 + k * 12), row, fontsize=9)


def test_pdf_diagram_whose_parts_overlap_is_one_figure() -> None:
    """Connectors fan out under the code and cross each other's extent: one drawing, rendered once."""
    found = on_page(order_code)

    assert len(found) == 1
    assert found[0].box[0] <= 51 and found[0].box[2] >= 519


def org_chart(page: pymupdf.Page) -> None:
    people = [("Anna Nowak", "Director"), ("Jan Kowal", "Finance"), ("Ewa Lis", "Operations")]
    places = [(240, 200), (120, 300), (360, 300)]
    for (name, role), (x, y) in zip(people, places, strict=True):
        page.draw_rect((x, y, x + 120, y + 45), color=(0, 0, 0), width=0.8)
        page.insert_textbox((x + 5, y + 5, x + 115, y + 42), f"{name}\n{role}", fontsize=10)
    page.draw_line((300, 245), (300, 272), color=(0, 0, 0), width=0.8)
    page.draw_line((180, 272), (420, 272), color=(0, 0, 0), width=0.8)
    page.draw_line((180, 272), (180, 300), color=(0, 0, 0), width=0.8)
    page.draw_line((420, 272), (420, 300), color=(0, 0, 0), width=0.8)


def test_pdf_org_chart_with_two_line_labels_is_a_figure_that_keeps_their_text() -> None:
    """Two lines of one text block in one box read as a paragraph, so they stay page text."""
    found = on_page(org_chart)

    assert len(found) == 1
    assert found[0].box == pytest.approx((120, 200, 480, 345), abs=1)
    assert label_texts(org_chart) == []


def wiring(page: pymupdf.Page) -> None:
    for k in range(4):
        page.draw_line((100, 250 + k * 50), (500, 250 + k * 50), color=(0, 0, 0), width=1)
    for k in range(3):
        page.draw_line((150 + k * 150, 250), (150 + k * 150, 400), color=(0, 0, 0), width=1)
    page.draw_line((100, 250), (100, 400), color=(0, 0, 0), width=1)
    page.draw_line((500, 250), (500, 400), color=(0, 0, 0), width=1)
    for k in range(3):
        for j in range(4):
            page.draw_circle((150 + k * 150, 250 + j * 50), 3, color=(0, 0, 0), fill=(0, 0, 0))
    page.insert_text((160, 280), "L1", fontsize=9)
    page.insert_text((310, 330), "N", fontsize=9)


def test_pdf_wiring_diagram_read_as_a_table_is_a_figure() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    wiring(page)
    _, paths, _, tables, _ = mupdf_page(page)

    assert tables
    assert ruling_tables(tables, paths) == []
    assert len(on_page(wiring)) == 1


def ruled_table(extra: Callable[[pymupdf.Page], None]) -> Callable[[pymupdf.Page], None]:
    def draw(page: pymupdf.Page) -> None:
        for k in range(5):
            page.draw_line((100, 250 + k * 30), (500, 250 + k * 30), color=(0, 0, 0), width=0.7)
        for k in range(4):
            x = 100 + k * 400 / 3
            page.draw_line((x, 250), (x, 370), color=(0, 0, 0), width=0.7)
        for row in range(4):
            for col in range(3):
                page.insert_text(
                    (110 + col * 133, 270 + row * 30), f"cell {row}.{col}", fontsize=10
                )
        extra(page)

    return draw


def checkmark(page: pymupdf.Page) -> None:
    page.draw_polyline([(470, 290), (476, 298), (490, 282)], color=(0, 0.5, 0), width=1.5)


def rounded_border(page: pymupdf.Page) -> None:
    page.draw_rect((100, 250, 500, 370), color=(0, 0, 0), width=1, radius=0.08)


def diagonal_header(page: pymupdf.Page) -> None:
    page.draw_line((100, 250), (233, 280), color=(0, 0, 0), width=0.7)


@pytest.mark.parametrize("extra", [checkmark, rounded_border, diagonal_header])
def test_pdf_ruled_table_with_curves_or_diagonals_stays_a_table(
    extra: Callable[[pymupdf.Page], None],
) -> None:
    draw = ruled_table(extra)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    draw(page)
    _, paths, _, tables, _ = mupdf_page(page)

    assert len(tables) == 1
    assert ruling_tables(tables, paths) == [0]
    assert on_page(draw) == []


def chart(page: pymupdf.Page) -> None:
    page.draw_line((100, 450), (450, 450), color=(0, 0, 0), width=1)
    page.draw_line((100, 200), (100, 450), color=(0, 0, 0), width=1)
    for k, height in enumerate([120, 200, 90, 160]):
        x = 130 + k * 80
        page.draw_rect((x, 450 - height, x + 40, 450), color=None, fill=(0.2, 0.4, 0.8))
        page.insert_text((x + 5, 465), f"Q{k + 1}", fontsize=9)
    for k in range(5):
        page.insert_text((75, 453 - k * 50), str(k * 50), fontsize=8)


def test_pdf_chart_with_axes_is_a_figure() -> None:
    found = on_page(chart)

    assert len(found) == 1
    assert found[0].box == pytest.approx((100, 200, 450, 450), abs=2)
    assert found[0].render[3] > 460


def test_pdf_table_beside_a_figure_keeps_both_apart() -> None:
    def draw(page: pymupdf.Page) -> None:
        for k in range(4):
            page.draw_line((50, 250 + k * 30), (270, 250 + k * 30), color=(0, 0, 0), width=0.7)
        for x in (50, 160, 270):
            page.draw_line((x, 250), (x, 340), color=(0, 0, 0), width=0.7)
        for row in range(3):
            page.insert_text((55, 270 + row * 30), f"item {row}", fontsize=10)
            page.insert_text((165, 270 + row * 30), f"{row * 7} kg", fontsize=10)
        page.draw_circle((430, 300), 60, color=(0, 0, 0), width=1)
        page.draw_line((430, 300), (480, 270), color=(0, 0, 0), width=1)

    found = on_page(draw)

    assert len(found) == 1
    assert found[0].box == pytest.approx((370, 240, 490, 360), abs=1)


def test_pdf_two_column_page_with_a_column_rule_has_no_figure() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.insert_textbox((50, 160, 290, 780), "Left column prose. " * 60, fontsize=10)
        page.insert_textbox((305, 160, 545, 780), "Right column prose. " * 60, fontsize=10)
        page.draw_line((297.5, 160), (297.5, 780), color=(0.5, 0.5, 0.5), width=0.5)

    assert on_page(draw) == []


def technical_drawing(page: pymupdf.Page) -> None:
    page.draw_rect((20, 20, 575, 822), color=(0, 0, 0), width=1.5)
    page.draw_rect((375, 742, 575, 822), color=(0, 0, 0), width=1)
    page.draw_line((375, 772), (575, 772), color=(0, 0, 0), width=0.7)
    page.draw_line((475, 742), (475, 772), color=(0, 0, 0), width=0.7)
    page.insert_text((380, 760), "Drawn: J. Doe", fontsize=8)
    page.insert_text((480, 760), "Scale 1:10", fontsize=8)
    page.insert_text((380, 800), "Bracket, part 12-A", fontsize=12)
    page.draw_rect((150, 250, 400, 450), color=(0, 0, 0), width=1)
    page.draw_circle((275, 350), 50, color=(0, 0, 0), width=1)
    page.draw_line((150, 480), (400, 480), color=(0, 0, 0), width=0.5)
    page.draw_polyline([(156, 476), (150, 480), (156, 484)], color=(0, 0, 0), width=0.5)
    page.draw_polyline([(394, 476), (400, 480), (394, 484)], color=(0, 0, 0), width=0.5)
    page.insert_text((260, 495), "250", fontsize=9)


def test_pdf_technical_drawing_sheet_with_a_title_block_is_one_figure() -> None:
    """The engine reads the sheet frame and title block as a table whose outer "cell"
    holds the others; the drawing in it is not one cell's content, so the sheet is a
    drawing: one figure, its lone labels leave the text, the title block's row stays."""
    found = on_page(technical_drawing, body=False)

    assert [f.box for f in found] == [(20, 20, 575, 822)]
    assert label_texts(technical_drawing, body=False) == ["Bracket, part 12-A", "250"]


def test_overlapping_parts_join_but_text_in_none_of_them_stays_page_text() -> None:
    """A line in the union of two overlapping parts, inside neither, is not a label."""
    parts = [
        (100.0, 100.0, 300.0, 200.0),
        (250.0, 150.0, 450.0, 300.0),
        (500.0, 500.0, 550.0, 550.0),
    ]
    lines = [text(120, 120, "Inside A", 1), text(320, 110, "Between them", 2)]

    groups = _merged(parts)
    joined = _joined([_labels(box, PAGE, lines, [True, True]) for box in groups[0]])

    assert groups == [parts[:2], [parts[2]]]
    assert joined.box == (100.0, 100.0, 450.0, 300.0)
    assert joined.labels == (0,)


def test_pdf_frame_filled_as_a_ring_is_box_like_and_two_boxes_in_one_path_are_not() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    ring = page.new_shape()
    ring.draw_rect((50, 100, 545, 400), radius=0.02)
    ring.draw_rect((51, 101, 544, 399), radius=0.02)
    ring.finish(color=None, fill=(0.8, 0.8, 0.8), even_odd=True)
    apart = page.new_shape()
    apart.draw_rect((50, 500, 200, 600))
    apart.draw_rect((300, 500, 450, 600))
    apart.finish(color=None, fill=(0.8, 0.8, 0.8))
    ring.commit()
    apart.commit()

    assert [p.boxlike for p in figure_paths(page.get_drawings())] == [True, False]


def _rounded(x0: float, y0: float, x1: float, y1: float, r: float) -> list[tuple[Any, ...]]:
    """A rounded rectangle's outline as Chrome writes it: each corner in two curves."""

    def point(x: float, y: float) -> pymupdf.Point:
        return pymupdf.Point(x, y)

    def corner(
        a: tuple[float, float], mid: tuple[float, float], b: tuple[float, float]
    ) -> list[Any]:
        return [
            ("c", point(*a), point(*a), point(*mid), point(*mid)),
            ("c", point(*mid), point(*mid), point(*b), point(*b)),
        ]

    k = r * 0.3
    return [
        ("l", point(x0, y1 - r), point(x0, y0 + r)),
        *corner((x0, y0 + r), (x0 + k, y0 + k), (x0 + r, y0)),
        ("l", point(x0 + r, y0), point(x1 - r, y0)),
        *corner((x1 - r, y0), (x1 - k, y0 + k), (x1, y0 + r)),
        ("l", point(x1, y0 + r), point(x1, y1 - r)),
        *corner((x1, y1 - r), (x1 - k, y1 - k), (x1 - r, y1)),
        ("l", point(x1 - r, y1), point(x0 + r, y1)),
        *corner((x0 + r, y1), (x0 + k, y1 - k), (x0, y1 - r)),
    ]


def test_pdf_corner_drawn_in_several_curves_is_one_arc() -> None:
    def path(*items: tuple[Any, ...]) -> dict[str, Any]:
        return {
            "type": "f",
            "fill": (0.9, 0.9, 0.9),
            "color": None,
            "rect": pymupdf.Rect(10, 10, 100, 40),
            "items": list(items),
        }

    chip = path(*_rounded(10, 10, 100, 40, 2))
    unknown = path(*_rounded(10, 10, 100, 40, 2), ("x", pymupdf.Point(50, 20)))

    assert [p.boxlike for p in figure_paths([chip, unknown])] == [True, False]
