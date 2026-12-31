"""What a Word document draws rather than writes, put into its text.

A ticked box, a chart, an equation, a picture: each stands in the file as an element
python-docx has no text for, so a form read without its ticks and a report without its
figures, and nothing said so. `write_drawn` puts a text for each where it stands.
"""

import re
from bisect import bisect_right
from collections.abc import Iterator, Set
from functools import lru_cache
from itertools import chain, islice
from typing import Any

from app.services.office_word_math import equation_text

_VML = "{urn:schemas-microsoft-com:vml}"
_GROUP = "{http://schemas.microsoft.com/office/word/2010/wordprocessingGroup}wgp"
_NEWER_CHART = "{http://schemas.microsoft.com/office/drawing/2014/chartex}chart"
_DECORATIVE = "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative"

_MAX_ALT_CHARS = 500
_MAX_CHART_CELLS = 2_000
"""How large a chart may be written out: a chart of more points is a picture of a trend,
and a file can name far more points than it draws."""
_MAX_CHART_COLUMNS = 30
_MAX_CHART_CHARS = 200
_MAX_DOCUMENT_CHART_CELLS = 20_000
"""For all charts of one document: their tables are built before a reader can count them."""
"""The longest name or value of a chart: a series name can be repeated on every row."""
_MAX_FORMAT_CHARS = 255
"""The longest number format Excel writes. Telling a date takes far longer over a longer one."""
_MAX_CATEGORY_LEVELS = 5
_MAX_FIELD_RUNS = 20
"""How many elements after the start of a form field are looked at for the text it shows,
in its own run and then among the runs after it."""

_TICKED, _UNTICKED = "☒", "☐"

_WINGDINGS = {
    0x6C: "●",
    0x6E: "■",
    0x6F: _UNTICKED,
    0x71: _UNTICKED,
    0x72: _UNTICKED,
    0xA7: "▪",
    0xA8: _UNTICKED,
    0xD8: "➢",
    0xDF: "←",
    0xE0: "→",
    0xE8: "→",
    0xF0: "⇨",
    0xFB: "✗",
    0xFC: "✓",
    0xFD: _TICKED,
    0xFE: "☑",
}
_WINGDINGS_2 = {
    0x4F: "✗",
    0x50: "✓",
    0x51: _TICKED,
    0x52: "☑",
    0x53: _TICKED,
    0x54: _TICKED,
    0xA3: _UNTICKED,
}


def _symbol(element: Any) -> str:
    """The character a `w:sym` shows, or nothing where its font is not known here."""
    from docx.oxml.ns import qn

    # Imported where a symbol is read: it loads the knowledge base's text layer.
    from app.services.rag._text_layer import symbol_char

    value = element.get(qn("w:char"), "")
    if not re.fullmatch(r"[0-9A-Fa-f]{1,4}", value):
        return ""
    code, font = int(value, 16), element.get(qn("w:font"), "")
    if font == "Symbol":
        private = chr(0xF000 | code & 0xFF)
        character = symbol_char(font, private)
        return "" if character == private else character
    if font in ("Wingdings", "Wingdings 2"):
        return (_WINGDINGS if font == "Wingdings" else _WINGDINGS_2).get(code & 0xFF, "")
    # Any other font draws the character its code stands for, private codes aside.
    return chr(code) if 0x20 <= code < 0xD800 or 0xF900 <= code < 0xFFFE else ""


def is_on(element: Any, attribute: str = "w:val", *, default: str = "1") -> bool:
    """Whether a Word on/off property is present and not switched off."""
    from docx.oxml.ns import qn

    return element is not None and element.get(qn(attribute), default) not in ("0", "false", "off")


def _has_result(data: Any) -> bool:
    """Whether a form field also stores the text it shows, which is then read as any other."""
    from docx.oxml.ns import qn

    run = next(data.iterancestors(qn("w:r")), None)
    if run is None:
        return False
    # One run can hold the whole field, or its result can stand in the runs after it.
    near = chain(
        islice(data.getparent().itersiblings(), _MAX_FIELD_RUNS),
        islice(run.itersiblings(), _MAX_FIELD_RUNS),
    )
    shown = False
    for part in chain.from_iterable(place.iter(qn("w:fldChar"), qn("w:t")) for place in near):
        if part.tag == qn("w:t"):
            if shown and part.text:
                return True
        elif part.get(qn("w:fldCharType")) == "separate":
            shown = True
        else:
            return False
    return False


def _form_field(data: Any) -> str:
    """What a field of an older form shows: its tick, or the entry picked from its list."""
    from docx.oxml.ns import qn

    if (box := data.find(qn("w:checkBox"))) is not None:
        state = box.find(qn("w:checked"))
        return (
            _TICKED if is_on(box.find(qn("w:default")) if state is None else state) else _UNTICKED
        )
    if (choices := data.find(qn("w:ddList"))) is not None and not _has_result(data):
        entries = choices.findall(qn("w:listEntry"))
        picked = choices.find(qn("w:result"))
        if picked is None:
            picked = choices.find(qn("w:default"))
        value = "0" if picked is None else picked.get(qn("w:val"), "")
        if re.fullmatch(r"[0-9]{1,3}", value) and int(value) < len(entries):
            return entries[int(value)].get(qn("w:val"), "")
    return ""


def say(element: Any, text: str) -> None:
    """Put `text` into the paragraph where `element` stands."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    if not text:
        return
    place = element
    while (parent := place.getparent()) is not None:
        if parent.tag in (qn("w:r"), qn("w:p"), qn("w:hyperlink")):
            break
        place = parent
    else:
        return
    written = OxmlElement("w:t")
    written.text = text
    if parent.tag != qn("w:r"):
        run = OxmlElement("w:r")
        run.append(written)
        written = run
    place.addprevious(written)


def _beside(element: Any, *, after: bool) -> str:
    """The text right before or after `element` in its paragraph, if a run of words is near."""
    from docx.oxml.ns import qn

    while (parent := element.getparent()) is not None and parent.tag != qn("w:p"):
        element = parent
    # An equation already read stands between its text and what follows it.
    for beside in islice(element.itersiblings(preceding=not after), 4):
        if beside.tag == qn("w:r"):
            written = next(beside.iterchildren(qn("w:t"), reversed=not after), None)
            return "" if written is None else written.text or ""
    return ""


def text_run(text: str) -> Any:
    """A run element that holds `text`."""
    from docx.oxml import OxmlElement

    run, written = OxmlElement("w:r"), OxmlElement("w:t")
    written.text = text
    run.append(written)
    return run


def text_paragraph(text: str) -> Any:
    """A paragraph element that holds `text` and is in no list.

    The default style of a document can number every paragraph. One written by the reader
    is not on the page, and counting it would move the number of each clause after it.
    """
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    paragraph, properties = OxmlElement("w:p"), OxmlElement("w:pPr")
    listed, number = OxmlElement("w:numPr"), OxmlElement("w:numId")
    number.set(qn("w:val"), "0")
    listed.append(number)
    properties.append(listed)
    paragraph.extend((properties, text_run(text)))
    return paragraph


def _table(rows: list[list[str]]) -> Any:
    """A table element, which the reader then writes and counts as any other."""
    from docx.oxml import OxmlElement

    table = OxmlElement("w:tbl")
    for texts in rows:
        row = OxmlElement("w:tr")
        for text in texts:
            cell = OxmlElement("w:tc")
            cell.append(text_paragraph(text))
            row.append(cell)
        table.append(row)
    return table


def _words(element: Any) -> str:
    """The drawing text under `element` on one line, a space where a line of it ends."""
    from docx.oxml.ns import qn

    line = qn("a:t")
    texts = element.iter(line, qn("a:p"), qn("a:br"))
    return " ".join(
        "".join((text.text or "") if text.tag == line else " " for text in texts).split()
    )


def _short(text: str | None) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= _MAX_CHART_CHARS else f"{text[:_MAX_CHART_CHARS]}…"


@lru_cache(maxsize=64)
def _format_kind(style: str) -> str:
    """What a number format makes of a number: `date`, `elapsed`, `percent`, `sign` or nothing."""
    from openpyxl.styles.numbers import is_date_format, is_timedelta_format

    if style == "General":
        return ""
    if is_timedelta_format(style):
        return "elapsed"
    if is_date_format(style):
        return "date"
    if "%" in re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", style):
        return "percent"
    # Quoted, the sign is only written after a number that is in percent already.
    return "sign" if '"%"' in style or "\\%" in style else ""


def _point(value: str, style: str, since_1904: bool) -> str:
    """A chart's stored value as its axis shows it: a percentage, a date, or the number."""
    from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900, from_excel

    try:
        number = float(value)
        # Before the cache, which would keep a format of any length after its document is gone.
        kind = _format_kind(style) if len(style) <= _MAX_FORMAT_CHARS else ""
        if kind == "date":
            epoch = CALENDAR_MAC_1904 if since_1904 else CALENDAR_WINDOWS_1900
            return str(from_excel(number, epoch)).removesuffix(" 00:00:00")
        if kind == "elapsed" and number >= 0:
            minutes, seconds = divmod(round(number * 86_400), 60)
            return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"
        if kind == "percent":
            return f"{number * 100:.10g}%"
    except ValueError, OverflowError:
        return value
    # Fifteen digits, as Excel shows: the file keeps 0.1 + 0.2 as 0.30000000000000004.
    text = f"{number:.15g}" if abs(number) < 1e15 else value
    return f"{text}%" if kind == "sign" else text


def _values(cache: Any, since_1904: bool) -> dict[int, str]:
    """The points a cache or one level of it holds as text, by their position."""
    from docx.oxml.ns import qn

    # Only a number is formatted: the category `2.10` is not 2.1, nor is `007` 7.
    numbers = cache.tag in (qn("c:numCache"), qn("c:numLit"))
    style = cache.findtext(qn("c:formatCode")) or "General"
    points: dict[int, str] = {}
    for point in cache.iterchildren(qn("c:pt")):
        position, text = point.get("idx", ""), point.findtext(qn("c:v"))
        if text and re.fullmatch(r"[0-9]{1,9}", position):
            if numbers:
                text = _point(text, point.get("formatCode", style), since_1904)
            points[int(position)] = _short(text)
    return points


def _points(series: Any, *names: str, since_1904: bool) -> dict[int, str]:
    """The values under the first of `names` a chart series has, by their position."""
    from docx.oxml.ns import qn

    source = next((found for name in names if (found := series.find(qn(name))) is not None), None)
    if source is None:
        return {}
    # They stand in the source itself, or in its reference to cells of the worksheet.
    kinds = ("strCache", "numCache", "multiLvlStrCache", "strLit", "numLit")
    held = [qn(f"c:{kind}") for kind in kinds]
    cache = next(
        (found for place in (source, *source) for found in place.iterchildren(*held)), None
    )
    if cache is None:
        return {}
    if cache.tag != qn("c:multiLvlStrCache"):
        return _values(cache, since_1904)
    # The innermost level comes first. An outer one states a value only where it begins:
    # the year stands at its first quarter and holds for the three after it.
    levels = islice(cache.iterchildren(qn("c:lvl")), _MAX_CATEGORY_LEVELS)
    points, *outers = [_values(level, since_1904) for level in levels] or [{}]
    for outer in outers:
        begins = sorted(outer)
        for position, text in points.items():
            if (index := bisect_right(begins, position)) > 0:
                points[position] = f"{outer[begins[index - 1]]} / {text}"
    return points


def _chart_title(root: Any) -> str:
    from docx.oxml.ns import qn

    title = root.find(f"{qn('c:chart')}/{qn('c:title')}")
    if title is None:
        return ""
    # A title taken from a cell of the worksheet is stored as that cell's value.
    return _short(_words(title) or " ".join(value.text or "" for value in title.iter(qn("c:v"))))


def _chart_rows(root: Any) -> list[list[str]]:
    """A chart's figures as table rows, or none where it holds too many of them."""
    from docx.oxml.ns import qn

    # Counted before any of them is read; a point has a category, a value and a size.
    if sum(1 for _ in root.iter(qn("c:pt"))) > 3 * _MAX_CHART_CELLS:
        return []
    # Counted too: a series without a point still has a name and a place for its figures.
    if sum(1 for _ in root.iter(qn("c:ser"))) > _MAX_CHART_CELLS:
        return []
    epoch = root.find(qn("c:date1904"))
    since_1904 = epoch is not None and epoch.get("val", "1") not in ("0", "false")
    names: list[str] = []
    categories: list[dict[int, str]] = []
    values: list[dict[int, str]] = []
    sizes: list[dict[int, str]] = []
    for series in root.iter(qn("c:ser")):
        if next(series.iterancestors(qn("c:ser")), None) is not None:
            continue  # No chart has one in another: a file made to be slow to read does.
        label = series.find(qn("c:tx"))
        texts = () if label is None else (value.text or "" for value in label.iter(qn("c:v")))
        # A series with no name is called as Excel calls it, so a column has a heading.
        names.append(_short(" ".join(texts)) or f"Series {len(names) + 1}")
        categories.append(_points(series, "c:cat", "c:xVal", since_1904=since_1904))
        values.append(_points(series, "c:val", "c:yVal", since_1904=since_1904))
        sizes.append(_points(series, "c:bubbleSize", since_1904=since_1904))
    shared = next((found for found in categories if found), {})
    if not any(sizes) and all(not found or found == shared for found in categories):
        positions = sorted(set(shared).union(*values))
        if len(names) > _MAX_CHART_COLUMNS or len(positions) * len(names) > _MAX_CHART_CELLS:
            return []
        rows = [
            [shared.get(position, ""), *(found.get(position, "") for found in values)]
            for position in positions
        ]
        return [["", *names], *rows] if rows else []
    # Each series has categories of its own, as the points of a scatter chart do.
    width = 4 if any(sizes) else 3
    if sum(map(len, values)) * width > _MAX_CHART_CELLS:
        return []
    rows = [
        [name, own.get(position, ""), value, size.get(position, "")][:width]
        for name, own, found, size in zip(names, categories, values, sizes, strict=True)
        for position, value in sorted(found.items())
    ]
    return [["", "x", "y", "size"][:width], *rows] if rows else []


class Drawn:
    """Writes the drawn content of one document into its text."""

    def __init__(self, *, bare_pictures: bool) -> None:
        """`bare_pictures` marks also the pictures that come with no description."""
        self._bare_pictures = bare_pictures
        self._written: set[Any] = set()
        """The chart and diagram parts written out: a file can draw one any number of times."""
        self._last: dict[Any, Any] = {}
        """The last chart put after each paragraph, so that two of one paragraph keep their order."""
        self._chart_cells_left = _MAX_DOCUMENT_CHART_CELLS

    def write(
        self, root: Any, part: Any, *, running: bool = False, unseen: Set[Any] = frozenset()
    ) -> list[str]:
        """Write everything drawn under `root`, a story of `part`, where it stands.

        Returns the words set as WordArt in a header or footer (`running`): that is a
        watermark, which is laid over every page and belongs to none of its paragraphs.
        What stands in the `unseen` paragraphs is passed over: a chart is written once,
        and that must not be in a row that was deleted.
        """
        from docx.oxml.ns import qn

        watermarks: list[str] = []
        writers = {
            qn("w:sym"): _symbol,
            qn("w:ffData"): _form_field,
            qn("m:oMathPara"): self._equation,
            qn("m:oMath"): self._equation,
            qn("w:drawing"): lambda drawing: self._drawing(drawing, part, running),
            qn("w:pict"): lambda picture: self._picture(picture, running),
            qn("w:object"): lambda picture: self._picture(picture, running),
        }
        for element in list(root.iter(*writers, f"{_VML}textpath")):
            if unseen and next(element.iterancestors(qn("w:p")), None) in unseen:
                continue
            if element.tag != f"{_VML}textpath":
                say(element, writers[element.tag](element))
            elif running:
                watermarks.append(" ".join(element.get("string", "").split()))
            else:
                say(element, element.get("string", ""))
        return list(filter(None, watermarks))

    def _equation(self, element: Any) -> str:
        from docx.oxml.ns import qn

        # One inside another is written with it.
        if next(element.iterancestors(qn("m:oMathPara"), qn("m:oMath")), None) is not None:
            return ""
        text = " ".join(equation_text(element).split())
        if text and any(part.tag != qn("m:r") for part in element):
            # `Take 2` before `1/2` is not `Take 21/2`, nor is `10^2` before `5 mm` 10^25.
            before = _beside(element, after=False)[-1:].isalnum() and text[0].isalnum()
            behind = _beside(element, after=True)[:1].isalnum() and text[-1].isalnum()
            text = f"{' ' * before}{text}{' ' * behind}"
        return text

    def _image(self, description: str | None, running: bool) -> str:
        description = " ".join((description or "").split())
        if len(description) > _MAX_ALT_CHARS:
            description = description[:_MAX_ALT_CHARS] + "…"
        if description:
            return f"[Image: {description}]"
        # A letterhead's logo is on every page and says nothing.
        return "[Image]" if self._bare_pictures and not running else ""

    def _picture(self, element: Any, running: bool) -> str:
        """A picture as older versions of Word store it, or the preview of an embedded object."""
        if next(element.iter(f"{_VML}imagedata"), None) is None:
            return ""
        return self._image(
            next(filter(None, (shape.get("alt") for shape in element.iter())), None), running
        )

    def _drawing(self, element: Any, part: Any, running: bool) -> str:
        from docx.oxml.ns import qn

        properties = next(element.iter(qn("wp:docPr")), None)
        description = None if properties is None else properties.get("descr")
        for chart in element.iter(qn("c:chart")):
            return self._chart_text(element, part, chart.get(qn("r:id")), description)
        if next(element.iter(_NEWER_CHART), None) is not None:
            return f"[Chart: {_short(description)}]" if description else "[Chart]"
        for diagram in element.iter(qn("dgm:relIds")):
            return self._diagram_text(part, diagram.get(qn("r:dm")))
        if not description and next(element.iter(_GROUP), None) is not None:
            described = (one.get("descr") for one in element.iter("{*}cNvPr"))
            description = "; ".join(dict.fromkeys(filter(None, described)))
        if any(mark.get("val") in ("1", "true") for mark in element.iter(_DECORATIVE)):
            return ""
        # A shape or a signature in ink is worth naming only when its author described it.
        if description or next(element.iter(qn("a:blip")), None) is not None:
            return self._image(description, running)
        return ""

    def _related(self, part: Any, name: str | None) -> Any:
        """The root of a part a drawing refers to, once; `None` after that or if unreadable."""
        from docx.oxml import parse_xml

        related = part.related_parts.get(name)
        if related is None or related in self._written:
            return None
        self._written.add(related)
        try:
            return parse_xml(related.blob)
        except SyntaxError:  # What lxml raises for XML it cannot parse.
            return None

    def _chart_text(self, element: Any, part: Any, name: str | None, title: str | None) -> str:
        """`[Chart: title]`, in a line of its own over a table where the figures are read.

        `title` is the drawing's description, for a chart that has no title. A chart is
        only named once the ones before it have used up the document's cells.
        """
        from docx.oxml.ns import qn

        root = self._related(part, name)
        title = ("" if root is None else _chart_title(root)) or _short(title)
        text = f"[Chart: {title}]" if title else "[Chart]"
        rows = [] if root is None else _chart_rows(root)
        anchor = next(element.iterancestors(qn("w:p")), None)
        cells = sum(map(len, rows))
        if not rows or anchor is None or cells > self._chart_cells_left:
            return text
        self._chart_cells_left -= cells
        heading, table = text_paragraph(text), _table(rows)
        self._last.get(anchor, anchor).addnext(heading)
        heading.addnext(table)
        self._last[anchor] = table
        return ""

    def _diagram_text(self, part: Any, name: str | None) -> str:
        """`[Diagram: ...]` with the text of each shape of a SmartArt drawing."""
        root = self._related(part, name)
        shapes = [] if root is None else list(filter(None, self._shapes(root)))
        return f"[Diagram: {'; '.join(shapes)}]" if shapes else "[Diagram]"

    def _shapes(self, root: Any) -> Iterator[str]:
        from docx.oxml.ns import qn

        for point in root.iterfind(f"{qn('dgm:ptLst')}/{qn('dgm:pt')}"):
            text = point.find(qn("dgm:t"))
            if text is not None:
                yield _words(text)
