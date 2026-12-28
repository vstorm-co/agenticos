"""Convert editable slide objects to and from a bounded, self-contained PowerPoint file."""

import base64
import io
import uuid
import zlib
from typing import TypedDict
from zipfile import BadZipFile, ZipFile

from PIL import Image
from pptx import Presentation
from pptx.chart.chart import Chart
from pptx.chart.data import ChartData
from pptx.dml.color import ColorFormat, RGBColor
from pptx.dml.fill import FillFormat
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.dml import MSO_COLOR_TYPE, MSO_FILL_TYPE
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.exc import PythonPptxError
from pptx.shapes.autoshape import Shape
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.picture import Picture
from pptx.slide import Slide
from pptx.util import Pt
from pydantic import TypeAdapter, ValidationError

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.schemas.artifact_slides import (
    HEIGHT,
    MAX_ITEMS,
    MAX_POINTS,
    MAX_SHAPES,
    MAX_SLIDES,
    WIDTH,
    Alignment,
    Plot,
    ShapeKind,
    SlideChart,
    SlideDeck,
    SlideFont,
    SlideImage,
    SlideImport,
    SlideItem,
    SlidePage,
    SlidePoint,
    SlideShape,
    SlideText,
)
from app.services.office_archive import safe_unzip

_MAX_IMAGE_PIXELS = 16_000_000
_MAX_IMAGE_BYTES = 2_999_950
_MAX_PACKAGE_BYTES = 24 * 1024 * 1024


def _image_format(blob: bytes) -> str:
    with Image.open(io.BytesIO(blob), formats=["PNG", "JPEG"]) as picture:
        if picture.width * picture.height > _MAX_IMAGE_PIXELS:
            raise ValueError("Picture is too large")
        picture.verify()
        return "png" if picture.format == "PNG" else "jpeg"


class _SlideChartData(ChartData):
    """Keep the original labels in both the chart cache and its editable workbook."""

    def __init__(self, points: list[SlidePoint]) -> None:
        super().__init__()
        self._points = points
        self.categories = [point.label for point in points]
        self.add_series("1", [point.value for point in points])

    @property
    def xlsx_blob(self) -> bytes:
        from openpyxl import Workbook

        # Match python-pptx's single-series references without its automatic
        # conversion of labels into formulas and hyperlinks.
        workbook = Workbook()
        sheet = workbook.worksheets[0]
        sheet.title = "Sheet1"
        sheet.cell(1, 2, "1")
        for row, point in enumerate(self._points, start=2):
            sheet.cell(row, 1, point.label).data_type = "s"
            sheet.cell(row, 2, point.value)
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()


def _rgb(value: str) -> RGBColor:
    return RGBColor.from_string(value[1:].upper())


def _paint(fill: FillFormat, color: str) -> None:
    fill.solid()
    fill.fore_color.rgb = _rgb(color)


_PLOTS: dict[Plot, XL_CHART_TYPE] = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE,
    "area": XL_CHART_TYPE.AREA,
}
_ALIGN: dict[Alignment, PP_ALIGN] = {
    "left": PP_ALIGN.LEFT,
    "center": PP_ALIGN.CENTER,
    "right": PP_ALIGN.RIGHT,
}
_SHAPES: dict[ShapeKind, MSO_SHAPE] = {
    "rectangle": MSO_SHAPE.RECTANGLE,
    "ellipse": MSO_SHAPE.OVAL,
    "arrow": MSO_SHAPE.RIGHT_ARROW,
    "line": MSO_SHAPE.RECTANGLE,
}
_FONT = TypeAdapter(SlideFont)


def _font(name: str | None) -> SlideFont:
    """Map unavailable or theme-dependent Office fonts to the editor default."""
    try:
        return _FONT.validate_python(name)
    except ValidationError:
        return "Arial"


def _add_item(slide: Slide, item: SlideItem) -> None:
    position = (Pt(item.x), Pt(item.y), Pt(item.w), Pt(item.h))
    if isinstance(item, SlideImage):
        prefix, encoded = item.src.split(",", 1)
        blob = base64.b64decode(encoded, validate=True)
        if prefix != f"data:image/{_image_format(blob)};base64":
            raise ValueError("Picture data does not match its format")
        picture = slide.shapes.add_picture(io.BytesIO(blob), *position)
        if item.alt:
            picture.name = item.alt
    elif isinstance(item, SlideShape):
        shape = slide.shapes.add_shape(_SHAPES[item.shape], *position)
        if item.shape == "line":
            shape.name = "AgenticOS line"
        _paint(shape.fill, item.color)
        shape.line.fill.background()
    elif isinstance(item, SlideChart):
        data = _SlideChartData(item.points)
        # python-pptx 1.0.2 annotates add_chart as Chart, but returns a GraphicFrame.
        frame_shape: object = slide.shapes.add_chart(_PLOTS[item.plot], *position, data)
        if not isinstance(frame_shape, GraphicFrame):
            raise TypeError("Expected the frame containing a chart")
        chart = frame_shape.chart
        _paint(chart.series[0].format.fill, item.color)
        if item.plot == "line":
            _paint(chart.series[0].format.line.fill, item.color)
        chart.has_legend = False
        chart.plots[0].has_data_labels = True
    else:
        frame = slide.shapes.add_textbox(*position).text_frame
        frame.vertical_anchor = MSO_ANCHOR.TOP
        frame.auto_size = None
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = Pt(0)
        frame.text = item.text
        for paragraph in frame.paragraphs:
            paragraph.line_spacing = 1.0
            paragraph.alignment = _ALIGN[item.align]
            for run in paragraph.runs:
                run.font.name = item.font
                run.font.italic = item.italic
                run.font.underline = item.underline
                run.font.size = Pt(item.size)
                run.font.bold = item.bold
                run.font.color.rgb = _rgb(item.color)


def export_slides(deck: SlideDeck) -> bytes:
    """Create new OOXML parts. Source scripts, macros and relationships never travel."""

    presentation = Presentation()
    presentation.slide_width = Pt(WIDTH)
    presentation.slide_height = Pt(HEIGHT)
    blank = presentation.slide_layouts[6]
    for page in deck.slides:
        slide = presentation.slides.add_slide(blank)
        _paint(slide.background.fill, page.background)
        for item in page.items:
            try:
                _add_item(slide, item)
            except ValueError, OSError, SyntaxError, Image.DecompressionBombError:
                raise BadRequestError(
                    message="A slide contains invalid text or image data"
                ) from None
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue()


def _color(color: ColorFormat, default: str) -> str:
    return f"#{color.rgb}" if color.type == MSO_COLOR_TYPE.RGB else default


def _fill(fill: FillFormat, default: str) -> str:
    return _color(fill.fore_color, default) if fill.type == MSO_FILL_TYPE.SOLID else default


def _points(chart: Chart) -> list[SlidePoint] | None:
    # Read the actual points, never series.values: it allocates according to
    # the file's declared ptCount even if no corresponding points exist.
    series = chart.element.xpath(".//c:ser")  # codespell:ignore ser
    if len(series) != 1:
        return None
    labels = series[0].xpath("./c:cat//c:pt")
    values = series[0].xpath("./c:val//c:pt")
    if not 0 < len(labels) == len(values) <= MAX_POINTS:
        return None
    points: list[SlidePoint] = []
    for index, (category, number) in enumerate(zip(labels, values, strict=True)):
        if category.get("idx") != str(index) or number.get("idx") != str(index):
            return None
        label = category.xpath("./c:v/text()")[0]
        points.append(SlidePoint(label=label, value=float(number.xpath("./c:v/text()")[0])))
    return points


class _Box(TypedDict):
    id: str
    x: int
    y: int
    w: int
    h: int


def _read_item(shape: BaseShape, width: int, height: int) -> SlideItem | None:
    # Bound to the visible canvas. PowerPoint allows objects to hang off a slide.
    x = max(0, round(shape.left * WIDTH / width))
    y = max(0, round(shape.top * HEIGHT / height))
    w = min(WIDTH, round((shape.left + shape.width) * WIDTH / width)) - x
    h = min(HEIGHT, round((shape.top + shape.height) * HEIGHT / height)) - y
    if w <= 0 or h <= 0:
        return None
    box = _Box(id=uuid.uuid4().hex, x=x, y=y, w=w, h=h)
    if isinstance(shape, Shape) and shape.text.strip():
        first = next((r for p in shape.text_frame.paragraphs for r in p.runs if r.text), None)
        font = first.font if first else shape.text_frame.paragraphs[0].font
        size = round(font.size * HEIGHT / height) if font.size else 24
        return SlideText(
            **box,
            kind="text",
            text=shape.text.replace("\v", "\n"),
            size=min(160, max(6, size)),
            bold=bool(font.bold),
            italic=bool(font.italic),
            underline=bool(font.underline),
            font=_font(font.name),
            align=next(
                (k for k, v in _ALIGN.items() if v == shape.text_frame.paragraphs[0].alignment),
                "left",
            ),
            color=_color(font.color, "#202638"),
        )
    if isinstance(shape, Shape) and shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
        kind = next((k for k, v in _SHAPES.items() if v == shape.auto_shape_type), None)
        if kind:
            return SlideShape(
                **box,
                kind="shape",
                shape="line" if kind == "rectangle" and shape.name == "AgenticOS line" else kind,
                color=_fill(shape.fill, "#897BEE"),
            )
    if isinstance(shape, Picture):
        data = shape.image.blob
        if len(data) > _MAX_IMAGE_BYTES:
            raise ValueError("Picture exceeds the presentation limit")
        try:
            image_format = _image_format(data)
        except OSError, ValueError, SyntaxError, Image.DecompressionBombError:
            return None
        return SlideImage(
            **box,
            kind="image",
            alt=shape.name[:256],
            src=f"data:image/{image_format};base64,{base64.b64encode(data).decode('ascii')}",
        )
    if isinstance(shape, GraphicFrame) and shape.has_chart:
        chart = shape.chart
        if points := _points(chart):
            return SlideChart(
                **box,
                kind="chart",
                points=points,
                plot=next((k for k, v in _PLOTS.items() if v == chart.chart_type), "column"),
                color=_fill(chart.series[0].format.fill, "#6155CF"),
            )
    return None


def _read_slides(content: bytes) -> SlideImport:
    package = safe_unzip(content)
    with ZipFile(package) as archive:
        # Keep the XML object graph small even under more generous chat limits.
        if sum(item.file_size for item in archive.infolist()) > _MAX_PACKAGE_BYTES:
            raise ValueError("Presentation expands beyond the import limit")
    presentation = Presentation(package)
    width, height = presentation.slide_width, presentation.slide_height
    if not width or not height or not 1 <= len(presentation.slides) <= MAX_SLIDES:
        raise ValueError("Invalid slide size or count")
    slides: list[SlidePage] = []
    skipped = count = size = 0
    for slide in presentation.slides:
        items: list[SlideItem] = []
        if len(slide.shapes) > MAX_ITEMS:
            raise ValueError("Too many objects on a slide")
        for shape in slide.shapes:
            count += 1
            if count > MAX_SHAPES:
                raise ValueError("Too many objects in the presentation")
            item = _read_item(shape, width, height)
            if item is None:
                skipped += 1
                continue
            # A single large embedded picture can be placed hundreds of times.
            size += len(item.model_dump_json().encode())
            if size > settings.ARTIFACT_MAX_BYTES:
                raise ValueError("The editable presentation would be too large")
            items.append(item)
        slides.append(
            SlidePage(
                id=uuid.uuid4().hex,
                items=items,
                background=_fill(slide.background.fill, "#FFFFFF"),
            )
        )
    return SlideImport(deck=SlideDeck(slides=slides), skipped=skipped)


def import_slides(content: bytes) -> SlideImport:
    """Read a self-contained deck without resolving external images or spreadsheets."""

    if len(content) > settings.ARTIFACT_MAX_BYTES:
        raise BadRequestError(message="The PowerPoint file exceeds the app size limit")
    try:
        return _read_slides(content)
    except (
        BadZipFile,
        zlib.error,
        PythonPptxError,
        OSError,
        SyntaxError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        OverflowError,
        RuntimeError,
    ) as exc:
        # Missing or wrongly typed OOXML parts surface as lookup and attribute
        # errors within python-pptx. Keep the failing filenames out of the API.
        raise BadRequestError(message="Cannot read this PowerPoint presentation") from exc
