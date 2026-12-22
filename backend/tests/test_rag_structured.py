"""The `structured` chunking strategy: whole blocks, split along their own seams.

Expectations are derived from the chunking contract, not copied from output: a
heading never ends a chunk, a table or fence that does not fit is split between
rows or lines with its header or fence repeated, overlap is whole blocks only,
and no chunk is longer than `chunk_size` except where a warning says it could
not be helped.
"""

import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.rag._blocks import BlockKind, read_blocks
from app.services.rag._splitters import Chunk
from app.services.rag._structured import StructuredSplitter
from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor, LiteParseParser, PyMuPDFParser

pytestmark = pytest.mark.anyio

_GAP = re.compile(r"\s*(?:(?:([-*_])(?:[ \t]*\1){2,})\s*)*")


def split(page: str, size: int = 1000, overlap: int = 0, dialect: str = "markdown") -> list[Chunk]:
    return StructuredSplitter(chunk_size=size, chunk_overlap=overlap).split_page(page, dialect)


def texts(page: str, size: int = 1000, overlap: int = 0, dialect: str = "markdown") -> list[str]:
    return [chunk.text for chunk in split(page, size, overlap, dialect)]


def para(length: int, word: str = "word") -> str:
    """Exactly `length` characters of words, ending in a letter."""
    text = " ".join([word] * length)[:length]
    return text[:-1] + word[-1] if text.endswith(" ") else text


def table(rows: int, width: int = 38) -> str:
    lines = ["| id | note |", "|---|---|"]
    lines += [f"| {i:03d} | {'x' * width} |" for i in range(rows)]
    return "\n".join(lines)


def assert_slices_back(page: str, chunk: Chunk) -> None:
    """The chunk is its segments, joined as the page has them or with a newline."""
    position = 0
    for start, end in chunk.segments:
        found = chunk.text.find(page[start:end], position)
        assert found >= position
        assert (
            chunk.text[position:found] == ""
            or _GAP.fullmatch(chunk.text[position:found])
            or (chunk.text[position:found] == "\n")
        )
        position = found + (end - start)
    assert chunk.text[position:] == ""


def assert_nothing_lost(page: str, dialect: str, chunks: list[Chunk]) -> None:
    covered = set()
    for chunk in chunks:
        for start, end in chunk.segments:
            covered.update(range(start, end))
    for block in read_blocks(page, dialect):
        for offset in range(block.start, block.end):
            assert page[offset].isspace() or offset in covered, (offset, page[offset])


FIXTURES = {
    "report": (
        "# Report\n\n" + para(300) + "\n\n## Prices\n\n" + table(60) + "\n\n" + para(200) + "\n"
    ),
    "mixed": (
        "# Guide\n\n"
        "Intro with a [link](https://example.com/some/long/path/to/a/page) inside.\n\n"
        "## Steps\n\n"
        + "\n".join(f"- step number {i} of the procedure, spelled out" for i in range(30))
        + "\n\n```python\n"
        + "\n".join(f"line_{i} = {i}" for i in range(40))
        + "\n```\n\n    indented a\n    indented b\n\n> quoted words " * 3
        + "\n\n<div>raw html</div>\n\n[^1]: a note\n\n---\n\n# End"
    ),
}


class TestTheExample:
    """A heading, a short paragraph, a 3 000 character table, a short paragraph."""

    def build(self, rows: int) -> str:
        return "# Report\n\n" + para(299) + "\n\n## Prices\n\n" + table(rows) + "\n\n" + para(200)

    def test_the_first_chunk_ends_where_the_oversized_table_begins(self):
        page = self.build(60)

        first = split(page)[0]

        assert first.text == "# Report\n\n" + para(299)

    def test_the_table_is_cut_between_rows_with_its_heading_and_header_in_every_piece(self):
        page = self.build(60)
        prefix = "## Prices\n\n| id | note |\n|---|---|\n"

        pieces = [chunk.text for chunk in split(page)[1:-1]]
        pieces.append(split(page)[-1].text)

        rows_per_piece = (1000 - len("## Prices\n\n") - len("| id | note |\n|---|---|")) // 49
        assert rows_per_piece == 19
        assert all(piece.startswith(prefix) for piece in pieces)
        body = [row for piece in pieces for row in piece[len(prefix) :].split("\n") if "| 0" in row]
        assert body == [f"| {i:03d} | {'x' * 38} |" for i in range(60)]
        assert [piece.count("| 0") for piece in pieces[:-1]] == [19, 19, 19]

    def test_a_short_paragraph_after_the_last_piece_is_packed_with_it(self):
        page = self.build(40)

        chunks = texts(page)

        assert len(chunks) == 4
        assert chunks[-1].startswith("## Prices\n\n| id | note |\n|---|---|\n| 038 |")
        assert chunks[-1].count("| 0") == 2
        assert chunks[-1].endswith("\n\n" + para(200))

    def test_a_table_piece_that_leaves_no_room_is_not_overlapped_into_the_paragraph(self):
        page = self.build(38)

        chunks = texts(page, overlap=150)

        assert chunks[-1] == para(200)
        assert chunks[-2].count("| 0") == 19


class TestPackingAndOverlap:
    def test_blocks_pack_until_the_next_one_does_not_fit(self):
        page = para(200) + "\n\n" + para(100) + "\n\n" + para(400)

        assert texts(page, 400) == [para(200) + "\n\n" + para(100), para(400)]

    def test_overlap_is_the_trailing_whole_blocks_that_fit_the_room(self):
        a, b, c = para(200, "a"), para(100, "b"), para(400, "c")

        chunks = texts(f"{a}\n\n{b}\n\n{c}", size=700, overlap=150)

        assert chunks == [f"{a}\n\n{b}", f"{b}\n\n{c}"]

    def test_overlap_is_never_more_than_the_room(self):
        a, b, c = para(100, "a"), para(100, "b"), para(500, "c")

        chunks = texts(f"{a}\n\n{b}\n\n{c}", size=700, overlap=150)

        assert chunks[1] == f"{b}\n\n{c}"

    def test_overlap_that_leaves_no_room_for_the_next_block_is_dropped_whole(self):
        a, b, c = para(200, "a"), para(100, "b"), para(600, "c")

        assert texts(f"{a}\n\n{b}\n\n{c}", size=700, overlap=150) == [f"{a}\n\n{b}", c]

    def test_a_block_longer_than_the_overlap_is_not_repeated(self):
        a, b = para(400, "a"), para(400, "b")

        assert texts(f"{a}\n\n{b}", size=700, overlap=150) == [a, b]

    def test_overlap_that_would_repeat_the_whole_chunk_is_dropped(self):
        a, b, c = para(50, "a"), para(50, "b"), para(60, "c")

        assert texts(f"{a}\n\n{b}\n\n{c}", size=150, overlap=150) == [f"{a}\n\n{b}", c]

    def test_a_table_is_never_overlapped(self):
        before, after = para(100), para(500, "z")
        page = f"{before}\n\n{table(3)}\n\n{after}"

        chunks = texts(page, size=700, overlap=400)

        assert chunks == [f"{before}\n\n{table(3)}", after]

    def test_the_block_after_a_split_one_packs_behind_its_last_piece_without_overlap(self):
        page = para(900, "a") + "\n\n" + para(300, "b")

        chunks = texts(page, size=500, overlap=100)

        assert chunks[-1].endswith("\n\n" + para(300, "b"))
        assert sum(chunk.count(para(300, "b")) for chunk in chunks) == 1
        assert all(len(chunk) <= 500 for chunk in chunks)

    def test_a_split_block_is_not_overlapped_into_the_block_that_follows_it(self):
        page = para(900, "a") + "\n\n" + para(480, "b")

        chunks = texts(page, size=500, overlap=100)

        assert chunks[-1] == para(480, "b")

    def test_a_heading_never_ends_a_chunk(self):
        page = para(250, "a") + "\n\n## Section\n\n" + para(100, "b")

        chunks = texts(page, size=300)

        assert chunks == [para(250, "a"), "## Section\n\n" + para(100, "b")]

    def test_consecutive_headings_travel_with_the_block_below_them(self):
        page = para(250, "a") + "\n\n# Title\n\n## Section\n\n" + para(50, "b")

        assert texts(page, size=300)[1] == "# Title\n\n## Section\n\n" + para(50, "b")

    def test_a_heading_at_the_end_of_the_page_is_its_own_unit(self):
        page = para(250, "a") + "\n\n# The end"

        assert texts(page, size=255) == [para(250, "a"), "# The end"]

    def test_a_thematic_break_inside_a_chunk_is_kept_and_between_chunks_dropped(self):
        page = "one\n\n---\n\ntwo\n\n---\n\n" + para(300, "x")

        chunks = texts(page, size=100)

        assert chunks[0] == "one\n\n---\n\ntwo"
        assert chunks[1] == para(300, "x")[:100].rstrip() or chunks[1].startswith("x")

    def test_a_page_with_no_text_has_no_chunks(self):
        assert split("") == []
        assert split("\n\n---\n\n") == []


class TestSplittingABlockThatDoesNotFit:
    def test_a_paragraph_is_split_by_the_recursive_splitter_under_its_heading(self):
        page = "# Heading\n\n" + para(900)

        chunks = texts(page, size=500)

        assert chunks[0].startswith("# Heading\n\n")
        assert all(len(chunk) <= 500 for chunk in chunks)
        assert not any(chunk.startswith("# Heading") for chunk in chunks[1:])

    def test_the_heading_cost_is_taken_from_the_room_of_every_piece(self):
        page = "# Heading\n\n" + para(900)

        chunks = texts(page, size=500)

        assert max(len(chunk) for chunk in chunks) <= 500
        assert len(chunks[0]) > 400

    def test_a_list_is_split_between_items(self):
        items = [f"- item {i:02d} {'y' * 20}" for i in range(12)]
        page = "## Things\n\n" + "\n".join(items)

        chunks = texts(page, size=130)

        assert all(len(chunk) <= 130 for chunk in chunks)
        assert chunks[0].startswith("## Things\n\n- item 00")
        assert not any(chunk.startswith("## Things") for chunk in chunks[1:])
        assert [line for chunk in chunks for line in chunk.split("\n") if "item" in line] == items

    def test_a_list_item_longer_than_the_room_is_split_inside(self):
        page = "- short\n- " + para(300, "long") + "\n- tail"

        chunks = texts(page, size=100)

        assert all(len(chunk) <= 100 for chunk in chunks)
        assert chunks[0] == "- short"
        assert chunks[-1] == "- tail"

    def test_a_list_that_starts_and_ends_with_an_oversized_item_is_split_inside_both(self):
        page = "- " + para(250, "first") + "\n- middle\n- " + para(250, "last")

        chunks = texts(page, size=100)

        assert all(len(chunk) <= 100 for chunk in chunks)
        assert "- middle" in chunks
        assert chunks[0].startswith("- first")
        assert "last" in chunks[-1]

    def test_a_fenced_block_is_reopened_and_closed_in_every_piece(self):
        lines = [f"line_{i} = {i}" for i in range(20)]
        page = "```python\n" + "\n".join(lines) + "\n```"

        chunks = texts(page, size=100)

        assert len(chunks) > 1
        assert all(chunk.startswith("```python\n") and chunk.endswith("\n```") for chunk in chunks)
        assert all(len(chunk) <= 100 for chunk in chunks)
        body = [line for chunk in chunks for line in chunk.split("\n")[1:-1]]
        assert body == lines

    def test_a_pound_sign_in_a_fence_stays_code_when_split(self):
        page = "```sh\n" + "\n".join(f"# comment {i}" for i in range(20)) + "\n```"

        assert all(chunk.startswith("```sh\n") for chunk in texts(page, size=90))

    def test_an_unclosed_fence_is_closed_in_each_piece_with_its_own_marker(self):
        page = "~~~~text\n" + "\n".join(f"row {i}" for i in range(30))

        chunks = texts(page, size=80)

        assert len(chunks) > 1
        assert all(chunk.startswith("~~~~text\n") and chunk.endswith("\n~~~~") for chunk in chunks)

    def test_a_fence_under_a_heading_carries_the_heading_on_its_first_piece_only(self):
        page = "# Code\n\n```\n" + "\n".join(f"line {i}" for i in range(30)) + "\n```"

        chunks = texts(page, size=100)

        assert chunks[0].startswith("# Code\n\n```\n")
        assert not any("# Code" in chunk for chunk in chunks[1:])
        assert all(len(chunk) <= 100 for chunk in chunks)

    def test_indented_code_is_split_by_lines_without_fences(self):
        lines = [f"    code line {i:02d}" for i in range(20)]
        page = "\n".join(lines)

        chunks = texts(page, size=80)

        assert len(chunks) > 1
        assert [line for chunk in chunks for line in chunk.split("\n")] == lines
        assert all(len(chunk) <= 80 for chunk in chunks)

    def test_blank_lines_inside_code_never_make_a_whitespace_only_chunk(self):
        lines = ["    a", "", "", "", "    b"]
        page = "\n".join(lines * 8)

        assert all(chunk.strip() for chunk in texts(page, size=20))

    def test_a_code_line_longer_than_the_room_is_split_without_fences(self):
        page = "```\nshort\n" + para(300, "long") + "\nend\n```"

        chunks = texts(page, size=100)

        assert chunks[0] == "```\nshort\n```"
        assert all(len(chunk) <= 100 for chunk in chunks)

    def test_a_quote_and_an_html_block_are_split_like_paragraphs(self):
        quote = "> " + para(400)
        html = "<div>\n" + para(400) + "\n</div>"

        assert all(len(c) <= 100 for c in texts(quote, size=100))
        assert all(len(c) <= 100 for c in texts(html, size=100))

    def test_a_link_is_not_cut_when_a_paragraph_is_split(self):
        link = "[label](https://example.com/a/rather/long/address/that/must/stay/whole)"
        page = para(60, "w") + " " + link + " " + para(60, "v")

        chunks = texts(page, size=80)

        assert any(link in chunk for chunk in chunks)

    def test_a_table_row_longer_than_the_room_is_split_without_the_header(self, caplog):
        long_row = f"| 001 | {'z ' * 150}|"
        page = "| id | note |\n|---|---|\n| 000 | a |\n" + long_row + "\n| 002 | b |"

        with caplog.at_level(logging.WARNING):
            chunks = texts(page, size=200)

        assert chunks[0] == "| id | note |\n|---|---|\n| 000 | a |"
        assert chunks[-1] == "| id | note |\n|---|---|\n| 002 | b |"
        assert sum("longer than" in r.message for r in caplog.records) >= 1
        assert not any("zz" in r.message or "z z" in r.message for r in caplog.records)
        assert all(len(chunk) <= 200 for chunk in chunks)

    def test_a_header_with_no_room_for_a_row_sends_the_whole_table_to_the_splitter_once(
        self, caplog
    ):
        header = "| " + " | ".join(f"column{i}" for i in range(30)) + " |"
        delimiter = "|" + "---|" * 30
        page = f"{header}\n{delimiter}\n" + "\n".join(
            "| " + " | ".join("v" * 3 for _ in range(30)) + " |" for _ in range(3)
        )

        with caplog.at_level(logging.WARNING):
            chunks = texts(page, size=120)

        assert len([r for r in caplog.records if "no room" in r.message]) == 1
        assert all(len(chunk) <= 120 for chunk in chunks)

    def test_a_table_with_no_rows_that_does_not_fit_is_split_as_text(self):
        header = "| " + " | ".join(f"column{i}" for i in range(30)) + " |"
        page = f"{header}\n|" + "---|" * 30

        assert all(len(chunk) <= 100 for chunk in texts(page, size=100))

    def test_a_heading_too_long_to_share_a_chunk_with_its_body_stands_alone(self):
        heading = "# " + para(120, "title")
        page = heading + "\n\n" + para(400, "body")

        chunks = texts(page, size=100)

        assert chunks[0].startswith("# title")
        assert all(len(chunk) <= 100 for chunk in chunks)
        assert "".join(chunks).count("body") > 50

    def test_a_long_heading_shrinks_the_overlap_with_the_room_it_leaves(self):
        page = "# " + "H" * 880 + "\n\n" + " ".join(["word"] * 2000)

        chunks = split(page, size=1000, overlap=200)

        assert all(len(chunk.text) <= 1000 for chunk in chunks)
        # The overlap is cut in proportion to the room under the heading: kept at
        # 200 against ~118 characters of room, each piece would add almost nothing.
        assert sum(len(chunk.text) for chunk in chunks) < 2 * len(page)

    def test_a_trailing_run_of_headings_longer_than_a_chunk_is_split(self):
        page = para(50, "a") + "\n\n# " + para(250, "head")

        assert all(len(chunk) <= 100 for chunk in texts(page, size=100))

    def test_an_image_only_page_and_a_footnote_are_ordinary_blocks(self):
        page = "text[^1]\n\n[^1]: " + para(300, "note")

        assert all(len(chunk) <= 100 for chunk in texts(page, size=100))


class TestRawHtml:
    def test_an_inline_html_link_in_an_oversized_paragraph_is_not_cut(self):
        tag = '<a href="http://example.com/' + "x" * 60 + '">'
        page = " ".join(["word"] * 30) + f" {tag}guide</a> " + " ".join(["word"] * 30)

        chunks = texts(page, size=100)

        assert any(tag in chunk for chunk in chunks)

    def test_a_tag_in_an_oversized_html_block_is_not_cut(self):
        tag = '<img src="http://example.com/' + "y" * 60 + '">'
        page = (
            "<div>\n"
            + " ".join(["word"] * 30)
            + f"\n{tag}\n"
            + " ".join(["word"] * 30)
            + "\n</div>"
        )

        chunks = texts(page, size=100)

        assert any(tag in chunk for chunk in chunks)


class TestPathologicalInput:
    def test_a_long_dash_run_opening_a_split_code_block_is_chunked_quickly(self):
        import time

        body = "\n".join(["-" * 60 + " Results"] + [f"line {n} " + "x" * 30 for n in range(20)])
        page = f"```\n{body}\n```"

        started = time.perf_counter()
        chunks = split(page, size=200)

        assert time.perf_counter() - started < 1.0
        assert all(len(chunk.text) <= 200 for chunk in chunks)

    def test_an_indented_code_line_split_under_a_heading_stays_within_the_size(self):
        page = "### [link](http://x.y/zzzzzzzz) de\n\n    indented alpha beta gamma\n    more"

        chunks = split(page, size=40)

        assert all(len(chunk.text) <= 40 for chunk in chunks)


class TestTheTextDialect:
    def test_paragraphs_pack_and_nothing_is_read_as_structure(self):
        page = "# not a heading\n\n" + para(200) + "\n\n    not code\n\n" + para(900)

        chunks = texts(page, size=500, dialect="text")

        assert chunks[0] == "# not a heading\n\n" + para(200) + "\n\n    not code"
        assert all(len(chunk) <= 500 for chunk in chunks)


class TestTheSizes:
    @pytest.mark.parametrize(("size", "overlap"), [(0, 0), (-5, 0), (100, -1), (100, 101)])
    def test_sizes_that_cannot_chunk_are_refused(self, size, overlap):
        with pytest.raises(ValueError, match="chunk"):
            StructuredSplitter(chunk_size=size, chunk_overlap=overlap)

    def test_an_overlap_equal_to_the_chunk_is_accepted(self):
        assert texts(para(30), size=10, overlap=10)


@pytest.mark.parametrize("name", sorted(FIXTURES))
@pytest.mark.parametrize(("size", "overlap"), [(150, 0), (200, 60), (400, 120), (1000, 150)])
def test_every_chunk_slices_back_to_the_page_and_no_text_is_lost(name, size, overlap):
    page = FIXTURES[name]

    chunks = split(page, size, overlap)

    assert chunks
    assert all(chunk.text.strip() for chunk in chunks)
    for chunk in chunks:
        assert_slices_back(page, chunk)
    assert_nothing_lost(page, "markdown", chunks)


@pytest.mark.parametrize("name", sorted(FIXTURES))
@pytest.mark.parametrize("size", [150, 400, 1000])
def test_no_chunk_is_longer_than_the_chunk_size(name, size):
    assert all(len(chunk.text) <= size for chunk in split(FIXTURES[name], size, 30))


def test_the_text_dialect_slices_back_too():
    page = para(200) + "\n\n" + para(900) + "\n\n" + para(100)

    chunks = split(page, 300, 50, "text")

    for chunk in chunks:
        assert_slices_back(page, chunk)
    assert_nothing_lost(page, "text", chunks)


def test_the_blocks_of_a_fixture_are_what_the_chunker_walks():
    kinds = {block.kind for block in read_blocks(FIXTURES["mixed"], "markdown")}

    assert {BlockKind.LIST, BlockKind.CODE, BlockKind.QUOTE, BlockKind.HTML} <= kinds


class TestWiring:
    async def process(self, path: Path, strategy: str, **settings: int):
        return await DocumentProcessor(
            RAGSettings(chunking_strategy=strategy, **settings)
        ).process_file(path)

    def test_the_structured_strategy_builds_the_structured_splitter(self):
        built = DocumentProcessor._create_splitter(
            RAGSettings(chunking_strategy="structured", chunk_size=256, chunk_overlap=32)
        )

        assert isinstance(built, StructuredSplitter)

    @pytest.mark.parametrize("strategy", ["recursive", "markdown", "fixed", "structured"])
    async def test_control_characters_are_gone_before_any_strategy_chunks(
        self, tmp_path: Path, strategy: str
    ):
        path = tmp_path / "notes.txt"
        path.write_bytes(b"first\x00 line\x0b\r\nsecond line\r\n\r\nthird\x07 paragraph")

        document = await self.process(path, strategy)

        page = document.pages[0].content
        assert page == "first line\nsecond line\n\nthird paragraph"
        assert all(
            "\x00" not in c.chunk_content and "\x07" not in c.chunk_content
            for c in document.chunked_pages
        )
        assert "".join(c.chunk_content for c in document.chunked_pages).count("\n\n") <= 1

    async def test_a_text_file_is_read_in_the_text_dialect_and_markdown_in_markdown(
        self, tmp_path: Path
    ):
        (tmp_path / "a.txt").write_text("# not a heading\n\n" + para(40))
        (tmp_path / "a.md").write_text("# a heading\n\n" + para(40))

        text = await self.process(tmp_path / "a.txt", "structured")
        markdown = await self.process(tmp_path / "a.md", "structured")

        assert text.pages[0].dialect == "text"
        assert markdown.pages[0].dialect == "markdown"

    async def test_the_structured_strategy_chunks_a_markdown_file_by_its_blocks(
        self, tmp_path: Path
    ):
        (tmp_path / "a.md").write_text("# T\n\n" + para(300) + "\n\n" + table(30))

        document = await self.process(tmp_path / "a.md", "structured", chunk_size=400)

        assert document.chunked_pages[0].chunk_content.startswith("# T\n\n")
        assert all(len(c.chunk_content) <= 400 for c in document.chunked_pages)

    @pytest.mark.parametrize(
        ("output_format", "dialect"), [("markdown", "markdown"), ("text", "text")]
    )
    async def test_a_pymupdf_page_has_the_dialect_of_its_output_format(
        self, tmp_path: Path, output_format: str, dialect: str
    ):
        import pymupdf

        path = tmp_path / "a.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 100), "Quarterly report text " * 5)
            pdf.save(path)

        document = await PyMuPDFParser(output_format=output_format).parse(path)

        assert [page.dialect for page in document.pages] == [dialect]

    @pytest.mark.parametrize(
        ("output_format", "markdown", "expected", "content"),
        [
            ("markdown", "# Heading", "markdown", "# Heading"),
            ("markdown", "", "text", "plain layout text"),
            ("text", "# ignored", "text", "plain layout text"),
        ],
    )
    async def test_liteparse_pages_take_the_dialect_of_the_text_they_used(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        output_format: str,
        markdown: str,
        expected: str,
        content: str,
    ):
        page = SimpleNamespace(
            page_num=1,
            markdown=markdown,
            text="plain layout text",
            blocks=None,
            annotations=None,
            text_items=[],
            page_label=None,
            height=800.0,
            structure_tree=None,
            vector_graphics=None,
        )
        engine = SimpleNamespace(parse=lambda _path: SimpleNamespace(pages=[page]))
        monkeypatch.setattr(LiteParseParser, "_build", lambda _self, *, ocr, turned=(): engine)
        path = tmp_path / "a.pdf"
        path.write_bytes(b"%PDF")

        document = await LiteParseParser(enable_ocr=False, output_format=output_format).parse(path)

        assert document.pages[0].content == content
        assert document.pages[0].dialect == expected
