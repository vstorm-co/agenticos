"""The picture line, and where a description lands in a page and in its chunks."""

import pytest

from app.services.rag._pictures import (
    PicturePlacementError,
    count_pictures,
    description_line,
    picture_token,
    place_pictures,
    without_tokens,
)
from app.services.rag._splitters import Chunk, RecursiveCharacterSplitter
from app.services.rag._structured import StructuredSplitter

A = "11111111-1111-4111-8111-111111111111"
TOKEN_A = f"<!-- agenticos:picture {A} -->"
B = "22222222-2222-4222-8222-222222222222"


def test_the_token_is_a_html_comment_naming_the_picture() -> None:
    assert picture_token(A) == f"<!-- agenticos:picture {A} -->"


def test_a_line_is_labelled_by_kind_and_escaped() -> None:
    line = description_line("picture", r"Axis [x] | y \ z", limit=200)

    assert line == r"[Image: Axis \[x\] \| y \\ z]"


def test_a_line_is_one_line_without_control_characters() -> None:
    line = description_line("picture", "A chart\r\nwith a\x00 NUL.\n\n  Done\t.", limit=200)

    assert line == "[Image: A chart with a NUL. Done .]"


@pytest.mark.parametrize("limit", [20, 21, 22, 40])
def test_a_long_line_is_cut_with_an_ellipsis_within_the_limit(limit: int) -> None:
    line = description_line("picture", "word " * 30, limit=limit)

    assert limit - 1 <= len(line) <= limit
    assert line.endswith("…]")


def test_a_line_that_fits_the_limit_is_not_cut() -> None:
    line = description_line("picture", "abcd", limit=len("[Image: abcd]"))

    assert line == "[Image: abcd]"


def test_a_cut_never_splits_an_escape_pair() -> None:
    line = description_line("picture", "[" * 50, limit=17)

    assert line == "[Image: \\[\\[\\[…]"


def test_an_empty_description_has_no_line() -> None:
    assert description_line("picture", " \x00\n ", limit=100) == ""


def _line(text: str) -> str:
    return description_line("picture", text, limit=200)


def test_a_token_becomes_its_own_paragraph() -> None:
    text = f"Before.\n\n{picture_token(A)}\n\nAfter."

    placed, spans = place_pictures(text, {A: _line("One.")}, {A})

    assert placed == "Before.\n\n[Image: One.]\n\nAfter."
    assert [placed[a:b] for a, b in spans] == ["[Image: One.]"]


def test_a_token_glued_to_text_still_gets_a_paragraph() -> None:
    placed, spans = place_pictures(f"Before.{picture_token(A)}After.", {A: _line("One.")}, {A})

    assert placed == "Before.\n\n[Image: One.]\n\nAfter."
    assert [placed[a:b] for a, b in spans] == ["[Image: One.]"]


def test_two_tokens_give_two_spans_in_order() -> None:
    text = f"{picture_token(A)}\n\nMiddle.\n\n{picture_token(B)}"

    placed, spans = place_pictures(text, {A: _line("One."), B: _line("Two.")}, {A, B})

    assert placed == "[Image: One.]\n\nMiddle.\n\n[Image: Two.]"
    assert [placed[a:b] for a, b in spans] == ["[Image: One.]", "[Image: Two.]"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"Before.\n\n{TOKEN_A}\n\nAfter.", "Before.\n\nAfter."),
        (f"Before.\n\n{TOKEN_A}", "Before."),
        (f"{TOKEN_A}\n\nAfter.", "After."),
        (TOKEN_A, ""),
    ],
)
def test_a_token_without_a_description_is_removed(text: str, expected: str) -> None:
    placed, spans = place_pictures(text, {}, {A})

    assert placed == expected
    assert spans == []


def test_a_surviving_issued_token_raises() -> None:
    echoed = f"[Image: see {picture_token(A)}]"

    with pytest.raises(PicturePlacementError):
        place_pictures(picture_token(B), {B: echoed}, {A, B})


def test_a_token_text_the_document_quotes_is_left_alone() -> None:
    quoted = f"The marker looks like {picture_token(B)} in markdown."

    placed, spans = place_pictures(f"{quoted}\n\n{picture_token(A)}", {A: _line("One.")}, {A})

    assert placed == f"{quoted}\n\n[Image: One.]"
    assert len(spans) == 1


def test_count_with_segments_counts_spans_inside_them() -> None:
    chunk = Chunk("x", ((0, 10), (20, 30)))

    assert count_pictures(chunk, "." * 40, [(2, 8), (22, 28), (8, 12), (35, 38)]) == 2


def test_count_without_segments_finds_the_exact_lines() -> None:
    page = "Text.\n\n[Image: One.]\n\nMore.\n\n[Image: Two.]"
    spans = [(7, 20), (28, 41)]

    assert count_pictures(Chunk("Text.\n\n[Image: One.]", ()), page, spans) == 1
    assert count_pictures(Chunk("nothing", ()), page, spans) == 0


def test_count_without_segments_counts_repeated_lines_as_often_as_placed() -> None:
    page = "[Image: One.]\n\n[Image: One.]"
    spans = [(0, 13), (15, 28)]

    assert count_pictures(Chunk("[Image: One.]", ()), page, spans) == 1
    assert count_pictures(Chunk(page, ()), page, spans) == 2


def _page(size: int = 80) -> tuple[str, list[tuple[int, int]]]:
    return place_pictures(
        f"{'Alpha beta gamma. ' * 4}\n\n{picture_token(A)}\n\n{'Delta epsilon. ' * 4}",
        {A: description_line("picture", "A bar chart of sales per region.", limit=size - 3)},
        {A},
    )


@pytest.mark.parametrize("size", [40, 60, 80])
def test_the_recursive_splitter_counts_the_picture_once_per_holding_chunk(size: int) -> None:
    page, spans = _page(size)
    chunks = RecursiveCharacterSplitter(chunk_size=size, chunk_overlap=0).split_page(
        page, "markdown"
    )

    assert sum(count_pictures(chunk, page, spans) for chunk in chunks) == 1


def test_a_fixed_split_counts_the_picture() -> None:
    page, spans = _page(60)
    chunks = RecursiveCharacterSplitter(
        chunk_size=60, chunk_overlap=0, separators=["\n"]
    ).split_page(page, "markdown")

    assert sum(count_pictures(chunk, page, spans) for chunk in chunks) == 1


@pytest.mark.parametrize("size", [45, 60, 80])
def test_the_structured_splitter_never_cuts_a_picture_line(size: int) -> None:
    page, spans = _page(size)
    line = page[spans[0][0] : spans[0][1]]
    chunks = StructuredSplitter(chunk_size=size, chunk_overlap=0).split_page(
        page, "markdown", spans
    )

    assert sum(line in chunk.text for chunk in chunks) == 1
    assert sum(count_pictures(chunk, page, spans) for chunk in chunks) == 1


def test_a_heading_with_a_picture_line_over_the_size_is_emitted_whole(
    caplog: pytest.LogCaptureFixture,
) -> None:
    line = description_line("picture", "x " * 40, limit=60)
    text = f"# Heading\n\n{line}"
    spans = [(len("# Heading\n\n"), len(text))]

    with caplog.at_level("WARNING"):
        chunks = StructuredSplitter(chunk_size=63, chunk_overlap=0).split_page(
            text, "markdown", spans
        )

    assert [chunk.text for chunk in chunks] == [text]
    assert len(text) > 63
    assert caplog.records


def test_without_tokens_measures_a_page_in_words() -> None:
    assert without_tokens(f"Words.\n\n{picture_token(A)}") == "Words.\n\n"


def test_a_description_loses_invisible_format_characters() -> None:
    """A right-to-left override or a zero-width space would hide or reorder text in a chunk."""
    line = description_line("picture", "A‮ map​ of­ the﻿ hall", limit=200)

    assert line == "[Image: A map of the hall]"
