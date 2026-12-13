"""The description tag, where a token lands in a page, and the chunks that hold it."""

import pytest

from app.services.rag._pictures import (
    LINK_LIMIT,
    TAG_OVERHEAD,
    bounded_paragraphs,
    description_tag,
    picture_token,
    place_pictures,
    without_tokens,
)
from app.services.rag._splitters import RecursiveCharacterSplitter
from app.services.rag._structured import StructuredSplitter

A = "11111111-1111-4111-8111-111111111111"
TOKEN_A = f"<!-- agenticos:picture {A} -->"
B = "22222222-2222-4222-8222-222222222222"
PICTURE = "33333333-3333-4333-8333-333333333333"

LIMIT = 2500
"""A collection's chunk size, which bounds the description it indexes."""


def test_the_token_is_a_html_comment_naming_the_picture() -> None:
    assert picture_token(A) == f"<!-- agenticos:picture {A} -->"


def test_a_tag_names_the_stored_picture() -> None:
    assert description_tag("A chart.", picture_id=PICTURE, limit=LIMIT) == (
        f'<image_description id="{PICTURE}">A chart.</image_description>'
    )


def test_a_tag_without_a_stored_picture_has_no_id() -> None:
    assert description_tag("A chart.", picture_id=None, limit=LIMIT) == (
        "<image_description>A chart.</image_description>"
    )


def test_a_description_can_neither_close_its_tag_nor_write_a_token() -> None:
    said = f"x < y & </image_description> {TOKEN_A}"

    tag = description_tag(said, picture_id=None, limit=LIMIT)

    assert tag.count("</image_description>") == 1
    assert "<!--" not in tag
    assert "x &lt; y &amp; &lt;/image_description&gt;" in tag


def test_a_tag_is_one_line_without_control_characters() -> None:
    tag = description_tag("A chart\r\nwith a\x00 NUL.\n\n  Done\t.", picture_id=None, limit=LIMIT)

    assert tag == "<image_description>A chart with a NUL. Done .</image_description>"


def test_a_long_description_is_cut_with_an_ellipsis_at_the_limit() -> None:
    tag = description_tag("word " * 1000, picture_id=None, limit=LIMIT)
    body = tag.removeprefix("<image_description>").removesuffix("</image_description>")

    assert len(body) <= LIMIT
    assert body.endswith("word…")


def test_a_description_at_the_limit_is_not_cut() -> None:
    said = "a" * LIMIT

    assert said in description_tag(said, picture_id=None, limit=LIMIT)


def test_a_cut_never_splits_an_escape() -> None:
    tag = description_tag("<" * LIMIT, picture_id=None, limit=LIMIT)
    body = tag.removeprefix("<image_description>").removesuffix("</image_description>")

    assert body.removesuffix("…").replace("&lt;", "") == ""


def test_an_empty_description_has_no_tag() -> None:
    assert description_tag(" \x00\n ", picture_id=None, limit=LIMIT) == ""


def test_a_description_loses_invisible_format_characters() -> None:
    """A right-to-left override or a zero-width space would hide or reorder text in a chunk."""
    tag = description_tag("A‮ map​ of­ the﻿ hall", picture_id=None, limit=LIMIT)

    assert tag == "<image_description>A map of the hall</image_description>"


def _tag(text: str) -> str:
    return description_tag(text, picture_id=None, limit=LIMIT)


def test_a_token_becomes_its_own_paragraph() -> None:
    text = f"Before.\n\n{picture_token(A)}\n\nAfter."

    placed, spans = place_pictures(text, {A: _tag("One.")}, {A})

    assert placed == f"Before.\n\n{_tag('One.')}\n\nAfter."
    assert [placed[a:b] for a, b in spans] == [_tag("One.")]


def test_a_token_glued_to_text_still_gets_a_paragraph() -> None:
    placed, spans = place_pictures(f"Before.{picture_token(A)}After.", {A: _tag("One.")}, {A})

    assert placed == f"Before.\n\n{_tag('One.')}\n\nAfter."
    assert [placed[a:b] for a, b in spans] == [_tag("One.")]


def test_a_token_placed_as_itself_is_kept_and_found() -> None:
    """The first pass: each token made a paragraph, and the span no chunker may cut."""
    placed, spans = place_pictures(f"Before.{TOKEN_A}After.", {A: TOKEN_A}, {A})

    assert placed == f"Before.\n\n{TOKEN_A}\n\nAfter."
    assert [placed[a:b] for a, b in spans] == [TOKEN_A]


def test_two_tokens_give_two_spans_in_order() -> None:
    text = f"{picture_token(A)}\n\nMiddle.\n\n{picture_token(B)}"

    placed, spans = place_pictures(text, {A: _tag("One."), B: _tag("Two.")}, {A, B})

    assert placed == f"{_tag('One.')}\n\nMiddle.\n\n{_tag('Two.')}"
    assert [placed[a:b] for a, b in spans] == [_tag("One."), _tag("Two.")]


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


def test_a_token_text_the_document_quotes_is_left_alone() -> None:
    quoted = f"The marker looks like {picture_token(B)} in markdown."

    placed, spans = place_pictures(f"{quoted}\n\n{picture_token(A)}", {A: _tag("One.")}, {A})

    assert placed == f"{quoted}\n\n{_tag('One.')}"
    assert len(spans) == 1


def _page() -> tuple[str, list[tuple[int, int]]]:
    return place_pictures(
        f"{'Alpha beta gamma. ' * 4}\n\n{TOKEN_A}\n\n{'Delta epsilon. ' * 4}",
        {A: TOKEN_A},
        {A},
    )


@pytest.mark.parametrize("size", [64, 80, 120])
def test_the_recursive_splitter_never_cuts_a_token(size: int) -> None:
    page, _ = _page()
    chunks = RecursiveCharacterSplitter(chunk_size=size, chunk_overlap=0).split_page(
        page, "markdown"
    )

    assert sum(TOKEN_A in chunk.text for chunk in chunks) == 1


@pytest.mark.parametrize("size", [64, 80, 120])
def test_the_structured_splitter_never_cuts_a_token(size: int) -> None:
    page, spans = _page()
    chunks = StructuredSplitter(chunk_size=size, chunk_overlap=0).split_page(
        page, "markdown", spans
    )

    assert sum(TOKEN_A in chunk.text for chunk in chunks) == 1


def test_the_smallest_chunk_size_still_holds_a_token() -> None:
    """The collection form's lowest `chunk_size` is 64: a token cut there could not be found."""
    assert len(TOKEN_A) <= 64


def test_without_tokens_measures_a_page_in_words() -> None:
    assert without_tokens(f"Words.\n\n{picture_token(A)}") == "Words.\n\n"


def test_a_description_is_cut_to_a_smaller_limit_when_asked() -> None:
    tag = description_tag("word " * 100, picture_id=None, limit=40)

    assert tag == f"<image_description>{('word ' * 8).rstrip()}…</image_description>"


def test_the_overhead_is_what_a_tag_with_an_id_and_the_longest_link_adds() -> None:
    link = "https://example.org/" + "a" * (LINK_LIMIT - len("https://example.org/"))
    tag = description_tag("abc", picture_id=A, limit=LIMIT, link=link)

    assert len(tag) - len("abc") == TAG_OVERHEAD


def test_a_link_too_long_for_the_tag_is_left_out() -> None:
    # The whole tag is embedded: a link of two thousand characters would take an
    # embedding model's input past what the chunk bound allowed for.
    link = "https://example.org/" + "a" * LINK_LIMIT

    assert description_tag("A chart.", picture_id=A, limit=LIMIT, link=link) == (
        f'<image_description id="{A}">A chart.</image_description>'
    )


def test_text_within_the_bound_stays_one_piece() -> None:
    assert bounded_paragraphs("one\n\ntwo", 9) == ["one\n\ntwo"]


def test_a_longer_text_is_cut_between_paragraphs_only() -> None:
    text = "\n\n".join(["aaaa", "bbbb", "cccc", "dddddddddddd"])

    assert bounded_paragraphs(text, 10) == ["aaaa\n\nbbbb", "cccc", "dddddddddddd"]
