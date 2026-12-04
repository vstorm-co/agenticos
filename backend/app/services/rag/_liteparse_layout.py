"""Use independent PDF rules to correct merged tables in LiteParse Markdown."""

import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from app.services.rag._pdf_layout import LayoutText, page_tables

if TYPE_CHECKING:
    from liteparse.types import LayoutBlock, LayoutCell, ParsedPage

logger = logging.getLogger(__name__)
# Require a Markdown separator so incidental pipe-prefixed prose is never a table.
_MARKDOWN_TABLE = re.compile(
    r"^\|[^\n]*\|[ \t]*\n\|(?:[ :\-]+\|)+[ \t]*(?:\n\|[^\n]*\|[ \t]*)*", re.M
)


def _contains(block: LayoutBlock, table: LayoutText) -> bool:
    box = block.bbox
    if box is None:
        return False
    # LiteParse can omit a rightmost column. Match against the left edge and
    # vertical bounds, then keep the independently detected table's full width.
    left, top, _, bottom = table.covered_boxes[0]
    return (
        box.x - 4 <= left <= box.x + box.width
        and abs(box.y - top) <= 5
        and abs(box.y + box.height - bottom) <= 5
    )


def _format_table(rows: list[list[LayoutCell]]) -> str:
    def line(row: list[LayoutCell]) -> str:
        return (
            "|"
            + "|".join(cell.text.replace("|", r"\|").replace("\n", "<br>") for cell in row)
            + "|"
        )

    return "\n".join((line(rows[0]), "|" + "---|" * len(rows[0]), *(line(row) for row in rows[1:])))


def _borderless_pair(
    page: ParsedPage, block: LayoutBlock, previous: LayoutBlock | None, match: re.Match[str]
) -> tuple[int, str] | None:
    """Split tables only when separate titles align with two identical header rows."""
    rows = ([block.header] if block.header else []) + (block.rows or [])
    if len(rows) < 3 or len(rows[0]) < 4 or any(len(row) != len(rows[0]) for row in rows):
        return None

    start = match.start()
    titles: list[tuple[float, str]] = []
    if previous is not None and previous.kind == "heading" and previous.bbox is not None:
        box = previous.bbox
        headings = [
            (item.x, item.text.strip())
            for item in page.text_items
            if abs(item.y - box.y) < 4
            and box.x - 1 <= item.x < box.x + box.width
            and item.text.strip()
        ]
        prefix = page.markdown[:start].rstrip()
        heading = prefix.rsplit("\n", 1)[-1]
        if len(headings) == 2 and heading.lstrip("# ").strip() == previous.text:
            titles = sorted(headings)
            start = len(prefix) - len(heading)
    if not titles:
        populated = [cell for cell in rows[0] if cell.text.strip() and cell.bbox is not None]
        if len(populated) == 2:
            titles = [(cell.bbox.x, cell.text) for cell in populated if cell.bbox is not None]
            rows = rows[1:]
    if len(titles) != 2 or not rows:
        return None

    half = len(rows[0]) // 2
    headers = rows[0]
    left = headers[0].bbox
    right = headers[half].bbox
    if (
        len(headers) != 2 * half
        or left is None
        or right is None
        or abs(left.x - titles[0][0]) > 6
        or abs(right.x - titles[1][0]) > 6
        or [cell.text.strip().casefold() for cell in headers[:half]]
        != [cell.text.strip().casefold() for cell in headers[half:]]
    ):
        return None

    return start, "\n\n".join(
        f"**{title}**\n\n{_format_table([row[offset : offset + half] for row in rows])}"
        for offset, (_, title) in zip((0, half), titles, strict=True)
    )


def restore_tables(filepath: Path, pages: Sequence[ParsedPage]) -> dict[int, str]:
    """Restore ruled tables and split well-supported pairs of borderless tables."""
    if filepath.suffix.lower() != ".pdf":
        return {}
    candidates = [page for page in pages if any(b.kind == "table" for b in page.blocks or [])]
    if not candidates:
        return {}

    import pymupdf

    restored = {}
    try:
        with pymupdf.open(filepath) as pdf:
            for page in candidates:
                source = pdf[page.page_num - 1]
                # LiteParse has already applied the page rotation. Matching
                # rectangles from different coordinate systems is unsafe.
                if source.rotation:
                    continue
                matches = list(_MARKDOWN_TABLE.finditer(page.markdown))
                all_blocks = page.blocks or []
                table_indices = [i for i, block in enumerate(all_blocks) if block.kind == "table"]
                if len(matches) != len(table_indices):
                    continue
                tables = page_tables(source)
                markdown = page.markdown
                for index, match in reversed(list(zip(table_indices, matches, strict=True))):
                    block = all_blocks[index]
                    matched = [table.text for table in tables if _contains(block, table)]
                    previous = all_blocks[index - 1] if index else None
                    pair = _borderless_pair(page, block, previous, match)
                    if pair is not None and len(matched) <= 1:
                        start, content = pair
                    elif matched:
                        start = match.start()
                        content = "\n\n".join(matched)
                    else:
                        continue
                    markdown = markdown[:start] + content + markdown[match.end() :]
                restored[page.page_num] = markdown
    except RuntimeError, ValueError:
        logger.warning("Could not check PDF tables from LiteParse")
    return restored
