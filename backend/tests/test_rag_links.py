"""One rule for the link addresses that reach a document's indexed text.

`safe_url` is the rule; `markdown_with_safe_links` holds the markdown a parser or
an uploaded file writes itself to it, a Word document's hyperlinks are written
through it, and so is the link a picture carries in its description tag.
"""

from pathlib import Path

import pytest

from app.services.rag._links import markdown_with_safe_links, safe_url
from app.services.rag._pictures import description_tag
from app.services.rag.config import RAGSettings
from app.services.rag.documents import DocumentProcessor

pytestmark = pytest.mark.anyio


class TestMarkdownWithSafeLinks:
    @pytest.mark.parametrize(
        ("written", "indexed"),
        [
            ("see [the map](javascript:alert(1)) here", "see the map here"),
            ("a ![chart](data:image/png;base64,AAAA) b", "a chart b"),
            ("[top](#top) and [file](manual.html)", "top and file"),
            ("[x](<file:///etc/passwd>)", "x"),
            ('[x](vbscript:run "title")', "x"),
        ],
    )
    def test_an_unsafe_address_keeps_its_label(self, written: str, indexed: str) -> None:
        assert markdown_with_safe_links(written) == indexed

    @pytest.mark.parametrize(
        "written",
        [
            "[docs](https://example.org/a_(b)) and [mail](mailto:help@example.org)",
            '[site](<https://example.org/a b> "Title")',
            "![](https://example.org/chart.png)",
            "no links [at all] here",
        ],
    )
    def test_a_safe_address_or_plain_text_is_left_exactly(self, written: str) -> None:
        assert markdown_with_safe_links(written) == written

    def test_code_spans_and_fenced_code_are_code(self) -> None:
        written = (
            "`[a](javascript:x)` then [b](javascript:y)\n"
            "```\n[c](javascript:z)\n~~~\n[d](javascript:w)\n```\n"
            "~~~js\n[e](javascript:v)\n~~~\n"
            "[f](javascript:u)"
        )

        assert markdown_with_safe_links(written) == (
            "`[a](javascript:x)` then b\n"
            "```\n[c](javascript:z)\n~~~\n[d](javascript:w)\n```\n"
            "~~~js\n[e](javascript:v)\n~~~\n"
            "f"
        )

    def test_a_longer_fence_shows_a_shorter_one_as_code(self) -> None:
        written = (
            '````markdown\n```python\nprint("[docs](manual.html)")\n```\n````\n'
            "[after](javascript:x)"
        )

        assert markdown_with_safe_links(written) == (
            '````markdown\n```python\nprint("[docs](manual.html)")\n```\n````\nafter'
        )

    @pytest.mark.parametrize(
        "written",
        [
            "``a `b` [docs](manual.html)``",
            # A two-backtick run inside a three-backtick span.
            "see ```a " + "`" * 2 + "b" + "`" * 2 + " [docs](manual.html) ````c```` d```",
            "`` [docs](manual.html) ` ``",
        ],
    )
    def test_a_code_span_may_hold_shorter_or_longer_backtick_runs(self, written: str) -> None:
        assert markdown_with_safe_links(f"{written} [x](javascript:y)") == f"{written} x"

    def test_a_backtick_run_with_no_match_is_literal(self) -> None:
        written = "a ``lone run [x](javascript:y) then `code [z](javascript:w)`"

        assert markdown_with_safe_links(written) == ("a ``lone run x then `code [z](javascript:w)`")

    def test_a_link_whose_label_holds_code_is_still_a_link(self) -> None:
        assert markdown_with_safe_links("[`run`](javascript:x) `[y](javascript:z)`") == (
            "`run` `[y](javascript:z)`"
        )

    def test_a_fence_inside_a_list_item_keeps_its_indent(self) -> None:
        written = (
            "- Install it:\n\n"
            "  ```python\n"
            '  print("[docs](manual.html)")\n'
            "  ```\n"
            "- [Next](javascript:x)\n"
        )

        assert markdown_with_safe_links(written) == written.replace("[Next](javascript:x)", "Next")

    def test_many_unmatched_backtick_runs_cost_one_pass(self) -> None:
        # Runs of every length up to 400, none closed: each is looked up by its
        # length, never searched for to the end of the text.
        written = " ".join("`" * n for n in range(1, 400)) + " [x](javascript:y)"

        assert markdown_with_safe_links(written).endswith(" x")

    def test_a_fence_with_an_info_string_opens_rather_than_closes(self) -> None:
        written = "```\n```js\n[c](javascript:z)\n```\n[d](javascript:w)"

        assert markdown_with_safe_links(written) == "```\n```js\n[c](javascript:z)\n```\nd"

    def test_an_indented_code_block_is_code_and_a_list_items_continuation_is_not(
        self,
    ) -> None:
        written = (
            '    print("[a](manual.html)")\n'
            "Text [b](manual.html)\n"
            "    lazy [c](manual.html)\n"
            "\n"
            '    print("[d](manual.html)")\n'
            "\n"
            "\tstill code [e](manual.html)\n"
            "- item\n"
            "\n"
            "    more of the item [f](manual.html)\n"
            "\n"
            "After the list.\n"
            "\n"
            "    code again [g](manual.html)\n"
        )

        assert markdown_with_safe_links(written) == (
            '    print("[a](manual.html)")\n'
            "Text b\n"
            "    lazy c\n"
            "\n"
            '    print("[d](manual.html)")\n'
            "\n"
            "\tstill code [e](manual.html)\n"
            "- item\n"
            "\n"
            "    more of the item f\n"
            "\n"
            "After the list.\n"
            "\n"
            "    code again [g](manual.html)\n"
        )

    async def test_the_processor_holds_an_uploaded_markdown_file_to_it(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "notes.md"
        path.write_text("Read [the guide](javascript:steal()) or [the site](https://example.org).")

        read = await DocumentProcessor(RAGSettings()).process_file(path)

        assert read.pages[0].content == "Read the guide or [the site](https://example.org)."

    async def test_a_text_file_is_not_markdown_and_is_left_alone(self, tmp_path: Path) -> None:
        path = tmp_path / "notes.txt"
        path.write_text("[x](javascript:y)")

        read = await DocumentProcessor(RAGSettings()).process_file(path)

        assert read.pages[0].content == "[x](javascript:y)"


def _docx_with_links(path: Path) -> Path:
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph

    document = Document()

    def link(paragraph: Paragraph, text: str, *, url: str | None = None, anchor: str = "") -> None:
        node = OxmlElement("w:hyperlink")
        if url is not None:
            rel = document.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
            node.set(qn("r:id"), rel)
        if anchor:
            node.set(qn("w:anchor"), anchor)
        run = OxmlElement("w:r")
        text_node = OxmlElement("w:t")
        text_node.text = text
        text_node.set(qn("xml:space"), "preserve")
        run.append(text_node)
        node.append(run)
        # python-docx has no API that adds a hyperlink.
        paragraph._p.append(node)

    body = document.add_paragraph("Times change, so ")
    link(body, " see the timetable ", url="https://example.org/timetable")
    body.add_run("before you leave.")
    other = document.add_paragraph("Also ")
    link(other, "this", url="javascript:alert(1)")
    link(other, " and [that", url="https://example.org/that")
    link(other, " and the index", anchor="index")
    document.add_heading("Linked heading", level=1)
    document.save(str(path))
    return path


async def test_a_word_hyperlink_to_a_web_address_is_a_markdown_link(tmp_path: Path) -> None:
    read = await DocumentProcessor(RAGSettings()).process_file(
        _docx_with_links(tmp_path / "a.docx")
    )
    content = read.pages[0].content

    assert (
        "Times change, so  [see the timetable](https://example.org/timetable) before you leave."
        in content
    )
    assert "Also this and [that and the index" in content
    assert "# Linked heading" in content


def test_a_picture_link_is_written_safe_and_escaped_on_its_tag() -> None:
    assert description_tag(
        "A chart.", picture_id=None, limit=100, link='https://example.org/a"b<c>'
    ) == (
        '<image_description link="https://example.org/a&quot;b%3Cc%3E">A chart.</image_description>'
    )
    assert description_tag("A chart.", picture_id=None, limit=100, link="javascript:alert(1)") == (
        "<image_description>A chart.</image_description>"
    )


def test_an_address_past_the_limit_is_refused_unread() -> None:
    at_limit = "https://example.org/" + "a" * (2048 - len("https://example.org/"))

    assert safe_url(at_limit) == at_limit
    # Padding a link with control characters does not slip a long target past the
    # bound: the length counted is the one given, before anything is cleaned.
    assert safe_url(at_limit + "a") is None
    assert safe_url("\x00" + at_limit) is None


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        (r"Write \[label](manual.html) literally", r"Write \[label](manual.html) literally"),
        (r"Write \\[label](manual.html)", r"Write \\label"),
        (r"A \![chart](chart.png) mark", r"A \!chart mark"),
        (r"Read \[x] and [y](https://example.org)", r"Read \[x] and [y](https://example.org)"),
    ],
    ids=["escaped-bracket", "escaped-backslash", "escaped-mark", "later-link"],
)
def test_an_escaped_opener_opens_no_link(written: str, kept: str) -> None:
    assert markdown_with_safe_links(written) == kept
