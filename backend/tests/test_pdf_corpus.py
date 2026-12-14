"""The PDF regression corpus: documents real tools exported, read end to end.

Each PDF in `fixtures/pdf_corpus/pdf` was exported by LibreOffice, Chrome or Pages
from the source beside it in `sources/` (`build.py` makes both, and says which tool
made which). The cases are the ones #3751 collected: ruled and borderless tables,
Symbol fonts, a picture between two paragraphs, a web export with linked pictures,
a drawing made of shapes, a programme with running lines, nested lists, a step table
holding code, colour and highlighting, and a page that is only a picture. The
`docs-*` files are AgenticOS documentation pages printed by Chrome.

Every check reads the chunks the processor writes, through a describer that answers
`A picture.` (or `A picture: <alt text>.` when the document gave the picture one), so
an assertion names the exact text a search would match. A check LiteParse does not
pass today is marked `xfail(strict=True)` with the engine's own gap as its reason:
when LiteParse closes one, the test fails and the mark comes off.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from app.services.rag.config import PdfParser, RAGSettings
from app.services.rag.documents import DocumentProcessor
from app.services.rag.image_describer import BaseImageDescriber

pytestmark = pytest.mark.anyio

_CORPUS = Path(__file__).parent / "fixtures" / "pdf_corpus" / "pdf"

_PRIVATE_USE = re.compile("[-]")


class _Describer(BaseImageDescriber):
    async def describe(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        return "A picture."

    async def describe_with_hint(self, image_bytes: bytes, mime_type: str, hint: str) -> str:
        return f"A picture: {hint}."


@dataclass(frozen=True)
class _Check:
    """What one document's chunks must hold.

    `present`: each string is in some chunk. `together`: the strings of each group
    are in one chunk. `in_order`: the strings appear in this order in the document.
    `absent`: no chunk holds the string. `counts`: how many times a string appears
    across the chunks.
    """

    present: tuple[str, ...] = ()
    together: tuple[tuple[str, ...], ...] = ()
    in_order: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    counts: dict[str, int] = field(default_factory=dict)


def _case(
    document: str, parser: str, check: _Check, *, gap: str | None = None, label: str = ""
) -> object:
    marks = [pytest.mark.xfail(strict=True, reason=gap)] if gap else []
    name = f"{document}-{parser}" + (f"-{label}" if label else "")
    return pytest.param(document, parser, check, marks=marks, id=name)


def _both(document: str, check: _Check, **gaps: str) -> list[object]:
    """The same check for both parsers; a `liteparse=` or `pymupdf=` reason marks that one."""
    return [
        _case(document, parser, check, gap=gaps.get(parser)) for parser in ("pymupdf", "liteparse")
    ]


_TIMETABLE = (
    "## Getting there",
    "The shuttle leaves from the main square.",
    "<image_description>A picture: Shuttle timetable for the Fountain stop.</image_description>",
    "## Where to eat",
)

_MUSEUM = [
    ("## Welcome", "main-hall", "Main hall"),
    ("## The garden", "sculpture-garden", "Sculpture garden"),
    ("## Maps and charts", "map-room", "Map room"),
    ("## Visitor numbers", "visitors", "Visitors per month, January to June"),
]

_STEP_SQL = "SELECT name, city\nFROM members\nWHERE active = 1\nORDER BY name;"

CASES = [
    # Ruled and borderless tables, with merged group rows and a wrapped cell.
    *_both(
        "sports-ruled",
        _Check(
            present=(
                "| Week 1: |  |  |",
                "| 20 Apr | Hill Rovers | Riverside Stadium North<br>Stand |",
                "| 30 Apr | Forest Athletic | Kingsway Ground |",
            ),
            in_order=(
                "## Fixtures",
                "| Date | Opponent | Ground |",
                "Tickets are sold at the gate only.",
            ),
        ),
    ),
    _case(
        "sports-borderless",
        "pymupdf",
        _Check(
            present=("20 Apr\nHill Rovers\nRiverside Stadium North\nStand", "**Week 2:**"),
            in_order=("**Week 1:**", "20 Apr", "**Week 2:**", "30 Apr"),
        ),
    ),
    _case(
        "sports-borderless",
        "liteparse",
        _Check(
            present=("| 20 Apr | Hill Rovers | Riverside Stadium North Stand |",),
            in_order=("Week 1:", "20 Apr", "Week 2:", "30 Apr"),
        ),
    ),
    *_both(
        "sports-side-by-side",
        _Check(
            present=(
                "### Home games\n\n| Date | Opponent |",
                "### Away games\n\n| Date | Opponent |",
                "| 4 May | Lake United |",
                "| 11 May | Forest Athletic |",
            ),
        ),
        liteparse="LiteParse reads two tables side by side as one table of four columns",
    ),
    # Symbol fonts.
    *_both(
        "lab-protocol",
        _Check(present=("50 µL", "2 µL of \N{GREEK SMALL LETTER ALPHA}-amylase", "37 °C", "5 kΩ")),
        liteparse="LiteParse keeps a Symbol font's private-use codes, not the characters",
    ),
    # A picture between two paragraphs, with and without the author's alt text.
    *_both("brochure", _Check(together=(_TIMETABLE,), in_order=_TIMETABLE)),
    *_both(
        "brochure-pages",
        _Check(
            in_order=(
                "## Getting there",
                "The shuttle leaves from the main square.",
                "<image_description>A picture.</image_description>",
                "## Where to eat",
            )
        ),
    ),
    # A web export: one linked picture on each of four pages, one of them clipped.
    *_both(
        "museum-guide",
        _Check(
            together=tuple(
                (
                    heading,
                    f'<image_description link="https://example.org/full/{file}.png">'
                    f"A picture: {alt}.</image_description>",
                )
                for heading, file, alt in _MUSEUM
            ),
            present=("Adults 12 EUR, students 6 EUR, children under 12 free.",),
            counts={"<image_description": 4},
        ),
    ),
    # A plan drawn from shapes: one picture, its room labels inside the description.
    *_both(
        "floor-plan",
        _Check(
            in_order=(
                "Office floor plan, level 2",
                "<image_description>A picture.</image_description>",
            ),
            absent=("Room 204", "| Kitchen"),
        ),
    ),
    # A programme: the running footer goes, the day lines that change stay.
    *[
        _case(
            document,
            parser,
            _Check(
                present=("## Morning sessions", "Speaker: Paul Reed"),
                counts={
                    "Spring Forum 2026 - page": 1,
                    f"Day 1 - {day}13 May": 2,
                    f"Day 3 - {day.replace('Monday', 'Wednesday')}15 May": 1,
                    "Hall B, doors open 08:30": 5,
                },
            ),
        )
        for document, day in (
            ("programme", "Monday, "),
            ("programme-bookmarked", "Monday, "),
            ("programme-short-days", ""),
        )
        for parser in ("pymupdf", "liteparse")
    ],
    # Nested lists, Word's Courier `o` bullet, a link and a footnote.
    *[
        _case(
            document,
            parser,
            _Check(
                in_order=(
                    "- Clothing",
                    "  - Rain jacket",
                    "  - Two pairs of wool socks",
                    "- Documents",
                    "  - Passport",
                    "    - Copy of the booking",
                    "- Water bottle",
                ),
                absent=("`o`",),
            ),
            gap="LiteParse writes a second-level item inline, after its parent"
            if parser == "liteparse"
            else None,
            label="lists",
        )
        for document in ("packing-list", "packing-list-pages")
        for parser in ("pymupdf", "liteparse")
    ],
    *[
        _case(
            document,
            parser,
            _Check(
                present=(
                    "Times change in winter, so [see the timetable](https://example.org/timetable)",
                ),
            ),
            gap="LiteParse joins the paragraph to the list item above, so its words do not"
            " match the layout block"
            if parser == "liteparse"
            else None,
            label="link",
        )
        for document in ("packing-list", "packing-list-pages")
        for parser in ("pymupdf", "liteparse")
    ],
    *[
        _case(
            document,
            "pymupdf",
            _Check(present=("[^1]: The winter timetable starts on 1 November.",)),
            label="footnote",
        )
        for document in ("packing-list", "packing-list-pages")
    ],
    # A step table whose middle cell is code.
    *_both(
        "onboarding-ruled",
        _Check(
            present=(
                "| 2 | SELECT name, city<br>FROM members<br>WHERE active = 1<br>ORDER BY name;"
                " | Every active member,<br>sorted by name. |",
            )
        ),
    ),
    *_both(
        "onboarding-borderless",
        _Check(in_order=(_STEP_SQL, "Every active member,", "Save the query as a report.")),
        liteparse="LiteParse moves the borderless table's last column after the text below it",
    ),
    # Colour and highlighting.
    *[
        _case(
            document,
            parser,
            _Check(
                present=(
                    "# Peanut noodle salad",
                    "**⚠ Contains peanuts**",
                    "==for one day at most==",
                ),
                absent=("⚠ Serving", "## Contains", "**Serving"),
            ),
        )
        for document in ("recipe-card", "recipe-card-pages")
        for parser in ("pymupdf", "liteparse")
    ],
    *[
        _case(
            document,
            parser,
            _Check(
                present=("Whisk the dressing. **⚠ Do not leave the pan on the heat unattended.**",)
            ),
            gap="LiteParse gives a line the colour of its first character, so a coloured"
            " sentence inside a black line is not seen"
            if parser == "liteparse"
            else None,
            label="inline-warning",
        )
        for document in ("recipe-card", "recipe-card-pages")
        for parser in ("pymupdf", "liteparse")
    ],
    *_both(
        "course-handout",
        _Check(present=("**⚠ Never run this against the production database.**",)),
    ),
    *_both(
        "course-handout",
        _Check(
            present=("==JOIN visits v ON v.member_id = m.id\nWHERE v.day >= DATE '2026-01-01'==",)
        ),
        liteparse="LiteParse reads the two highlighted code lines as a table",
    ),
    # A page that is only a picture, read with OCR off (71c044b9c9).
    *_both(
        "scan",
        _Check(present=("<image_description>A picture.</image_description>",)),
        liteparse="LiteParse extracts no picture that covers the whole page",
    ),
    # AgenticOS documentation pages, printed by Chrome.
    *_both(
        "docs-rollout",
        _Check(
            present=(
                "# Deploy and operate AgenticOS",
                "## Who maintains what",
                "Sources and",
                "Failures and",
                "[data-flow statement](https://vstorm-co.github.io/agenticos/security/)",
            )
        ),
    ),
    _case("docs-rollout", "pymupdf", _Check(absent=("<image_description",)), label="table-frame"),
    *_both(
        "docs-context",
        _Check(
            present=(
                "an AGENTS.md in a repository",
                "A linked file is chosen from its name and description alone.",
                "## Two modes, and the difference is cost",
            )
        ),
    ),
    _case("docs-context", "pymupdf", _Check(absent=("<image_description",)), label="frames"),
    *_both("docs-about", _Check(present=("Why the test is written to be applied to us too",))),
]


_chunks: dict[tuple[str, str], list[str]] = {}


async def _read(document: str, parser: str) -> list[str]:
    """The chunks of one corpus document under one parser, read once per module."""
    if (document, parser) not in _chunks:
        settings = RAGSettings(
            chunking_strategy="recursive", enable_ocr=False, pdf_parser=PdfParser(method=parser)
        )
        read = await DocumentProcessor(settings, _Describer()).process_file(
            _CORPUS / f"{document}.pdf"
        )
        _chunks[(document, parser)] = [chunk.chunk_content for chunk in read.chunked_pages or []]
    return _chunks[(document, parser)]


def _in_order(text: str, parts: Sequence[str]) -> bool:
    position = 0
    for part in parts:
        found = text.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    return True


@pytest.mark.parametrize(("document", "parser", "check"), CASES)
async def test_corpus_document(document: str, parser: str, check: _Check) -> None:
    chunks = await _read(document, parser)
    text = "\n\n".join(chunks)

    for part in check.present:
        assert any(part in chunk for chunk in chunks), part
    for group in check.together:
        assert any(all(part in chunk for part in group) for chunk in chunks), group
    assert _in_order(text, check.in_order), check.in_order
    for part in check.absent:
        assert part not in text, part
    for part, count in check.counts.items():
        assert sum(chunk.count(part) for chunk in chunks) == count, part


_SYMBOL_GAP = pytest.mark.xfail(
    strict=True,
    reason="LiteParse keeps a Symbol font's private-use codes and gives a line one font,"
    " so they cannot be read as the characters they draw",
)


@pytest.mark.parametrize(
    ("document", "parser"),
    [
        pytest.param(
            path.stem,
            parser,
            marks=[_SYMBOL_GAP] if (path.stem, parser) == ("lab-protocol", "liteparse") else [],
            id=f"{path.stem}-{parser}",
        )
        for path in sorted(_CORPUS.glob("*.pdf"))
        if path.stem != "scan"
        for parser in ("pymupdf", "liteparse")
    ],
)
async def test_no_engine_artefact_reaches_a_chunk(document: str, parser: str) -> None:
    """No picture reference, private-use glyph or object placeholder is indexed."""
    text = "\n\n".join(await _read(document, parser))

    assert "![](" not in text
    assert "￼" not in text
    assert _PRIVATE_USE.search(text) is None
    assert "javascript:" not in text
