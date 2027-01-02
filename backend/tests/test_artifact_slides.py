"""Verify editing, bounded imports and real round trips through the slide converters."""

import base64
import io
from contextlib import closing
from uuid import uuid4
from zipfile import ZipFile

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.shapes.autoshape import Shape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.shapes.picture import Picture
from pptx.shapes.shapetree import SlideShapes
from pptx.util import Pt
from pydantic import ValidationError

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.artifact_slides import (
    Plot,
    ShapeKind,
    SlideChart,
    SlideDeck,
    SlideImage,
    SlideImport,
    SlidePage,
    SlidePoint,
    SlideShape,
    SlideText,
)
from app.services import artifact_slides as slides
from app.services.authz.types import Credential, Execution, Principal

_PATH = f"{settings.API_V1_STR}/apps/slides"


def _image(fmt: str = "PNG") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (10, 8), (55, 11, 99)).save(output, fmt)
    return output.getvalue()


def _deck() -> SlideDeck:
    return SlideDeck(
        slides=[
            SlidePage(
                id="start",
                background="#313040",
                items=[
                    SlideText(
                        kind="text",
                        id="title",
                        x=44,
                        y=18,
                        w=700,
                        h=84,
                        text="Dział 3\nProgress",
                        bold=True,
                        color="#FFEEDD",
                        size=30,
                    ),
                    SlideImage(
                        kind="image",
                        id="pic",
                        x=56,
                        y=150,
                        w=200,
                        h=160,
                        alt="Logo",
                        src=f"data:image/png;base64,{base64.b64encode(_image()).decode('ascii')}",
                    ),
                    SlideChart(
                        kind="chart",
                        id="numbers",
                        x=300,
                        y=154,
                        w=600,
                        h=234,
                        color="#AA55CC",
                        points=[
                            SlidePoint(label="North", value=12.5),
                            SlidePoint(label="East", value=-30.25),
                        ],
                    ),
                ],
            ),
            SlidePage(id="end", background="#FFFFFF", items=[]),
        ]
    )


@pytest.mark.anyio
async def test_editable_pptx_objects_survive_an_api_round_trip(client: AsyncClient) -> None:
    context = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role=OrgRoleName.VIEWER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    deck = _deck()
    exported = await client.post(f"{_PATH}/export", json=deck.model_dump())
    assert exported.status_code == 200
    assert exported.headers["cache-control"] == "private, no-store"
    assert exported.headers["content-type"].endswith("presentationml.presentation")
    doc = Presentation(io.BytesIO(exported.content))
    assert len(doc.slides) == 2
    title, picture, chart = doc.slides[0].shapes
    assert isinstance(title, Shape) and title.text == "Dział 3\nProgress"
    assert isinstance(picture, Picture) and picture.image.blob == _image()
    assert isinstance(chart, GraphicFrame)
    assert chart.chart.series[0].values == (12.5, -30.25)
    imported = await client.post(
        f"{_PATH}/import", files={"file": ("edited.pptx", exported.content)}
    )
    assert imported.status_code == 200
    result = SlideImport.model_validate(imported.json())
    assert result.skipped == 0
    assert [page.background for page in result.deck.slides] == ["#313040", "#FFFFFF"]
    assert [s.model_dump(exclude={"id"}) for s in result.deck.slides[0].items] == [
        s.model_dump(exclude={"id"}) for s in deck.slides[0].items
    ]


@pytest.mark.anyio
@pytest.mark.security
async def test_slide_conversions_require_app_access(client: AsyncClient) -> None:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal.anonymous(uuid4())
    assert (await client.post(f"{_PATH}/export", json=_deck().model_dump())).status_code == 403
    assert (
        await client.post(f"{_PATH}/import", files={"file": ("a.pptx", b"x")})
    ).status_code == 403


_CHART_LABELS = (
    "=A2",
    "=" + "1" * 127,
    "{=SUM(B2:B3)}",
    "'=A2",
    "https://invalid.invalid/",
    "ftps://example.com/",
    "file:///reports/budget.xlsx",
)


@pytest.fixture
def chart_label_pptx() -> bytes:
    deck = _deck()
    chart = deck.slides[0].items[2]
    assert isinstance(chart, SlideChart)
    chart.points = [SlidePoint(label=label, value=i) for i, label in enumerate(_CHART_LABELS)]
    return slides.export_slides(deck)


def test_powerpoint_and_reimport_preserve_chart_labels_verbatim(chart_label_pptx: bytes) -> None:
    frame = Presentation(io.BytesIO(chart_label_pptx)).slides[0].shapes[2]
    assert isinstance(frame, GraphicFrame)
    assert tuple(frame.chart.plots[0].categories) == _CHART_LABELS

    result = slides.import_slides(chart_label_pptx)
    assert result.skipped == 0
    chart = result.deck.slides[0].items[2]
    assert isinstance(chart, SlideChart)
    assert tuple(point.label for point in chart.points) == _CHART_LABELS


@pytest.mark.security
def test_embedded_chart_workbook_keeps_text_without_formulas_or_links(
    chart_label_pptx: bytes,
) -> None:
    with ZipFile(io.BytesIO(chart_label_pptx)) as package:
        content = package.read(next(name for name in package.namelist() if name.endswith(".xlsx")))
    with closing(load_workbook(io.BytesIO(content), data_only=False)) as workbook:
        sheet = workbook["Sheet1"]
        assert sheet["B1"].value == "1"
        assert [cell.value for cell in sheet["B"][1:]] == list(range(len(_CHART_LABELS)))
        for row in sheet.iter_rows():
            for cell in row:
                assert cell.data_type != "f"
                assert cell.hyperlink is None
        assert [(cell.data_type, cell.value) for cell in sheet["A"][1:]] == [
            ("s", label) for label in _CHART_LABELS
        ]


def test_import_reports_skipped_objects_and_keeps_supported_objects() -> None:
    doc = Presentation()
    page = doc.slides.add_slide(doc.slide_layouts[6])
    no_style = page.shapes.add_textbox(Pt(-10), Pt(10), Pt(300), Pt(40))
    no_style.text = "Text"
    page.shapes.add_shape(MSO_SHAPE.CLOUD, Pt(20), Pt(40), Pt(50), Pt(80))
    hidden = page.shapes.add_textbox(Pt(-500), Pt(20), Pt(200), Pt(50))
    hidden.text = "Outside"
    page.shapes.add_picture(io.BytesIO(_image("GIF")), Pt(50), Pt(50), Pt(20), Pt(20))
    page.shapes.add_picture(io.BytesIO(_image("JPEG")), Pt(70), Pt(90), Pt(25), Pt(20))
    data = ChartData()
    data.categories = ["A", "B"]
    data.add_series("old", [5, 4])
    data.add_series("new", [7, 9])
    page.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Pt(0), Pt(0), Pt(200), Pt(120), data)
    output = io.BytesIO()
    doc.save(output)
    result = slides.import_slides(output.getvalue())
    text, image = result.deck.slides[0].items
    assert result.skipped == 4
    assert isinstance(text, SlideText) and text.x == 0 and text.color == "#202638"
    assert isinstance(image, SlideImage) and image.src.startswith("data:image/jpeg;")


@pytest.mark.security
def test_invalid_decks_or_external_images_cannot_be_exported() -> None:
    deck = _deck()
    with pytest.raises(ValidationError):
        SlideDeck(slides=[])
    image = deck.slides[0].items[1]
    assert isinstance(image, SlideImage)
    with pytest.raises(ValidationError):
        SlideImage.model_validate({**image.model_dump(), "src": "https://invalid.invalid/file.png"})
    with pytest.raises(ValidationError):
        SlideImage.model_validate({**image.model_dump(), "x": 959})
    png = image.src
    for invalid in [png.replace("image/png", "image/jpeg"), "data:image/png;base64,QQ=="]:
        image.src = invalid
        with pytest.raises(BadRequestError):
            slides.export_slides(deck)


@pytest.mark.security
def test_bad_files_and_size_limits_are_checked_before_conversion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(BadRequestError):
        slides.import_slides(b"not a zip")
    deck = _deck()
    file = slides.export_slides(deck)
    with monkeypatch.context() as patch:
        patch.setattr(settings, "ARTIFACT_MAX_BYTES", 128)
        with pytest.raises(BadRequestError):
            slides.import_slides(file)
        with pytest.raises(ValidationError):
            SlideDeck(slides=deck.slides)
    for attr in ["MAX_ITEMS", "MAX_SLIDES", "MAX_SHAPES"]:
        with monkeypatch.context() as patch:
            patch.setattr(slides, attr, 1)
            with pytest.raises(BadRequestError):
                slides.import_slides(file)
    with pytest.raises(ValidationError):
        SlideDeck(
            slides=[deck.slides[0].model_copy(update={"items": deck.slides[0].items * 12})] * 10
        )


@pytest.mark.security
def test_powerpoint_expansion_and_images_have_independent_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck = _deck()
    image = deck.slides[0].items[1]
    assert isinstance(image, SlideImage)
    image.alt = ""
    package = slides.export_slides(deck)
    for attr in ["_MAX_PACKAGE_BYTES", "_MAX_IMAGE_BYTES"]:
        with monkeypatch.context() as patch:
            patch.setattr(slides, attr, 1)
            with pytest.raises(BadRequestError):
                slides.import_slides(package)
    with monkeypatch.context() as patch:
        patch.setattr(slides, "_MAX_IMAGE_PIXELS", 79)
        assert slides.import_slides(package).skipped == 1
        with pytest.raises(BadRequestError):
            slides.export_slides(deck)

    # Repeated objects expand independently of their zipped file size.
    text = deck.slides[0].items[0]
    assert isinstance(text, SlideText)
    text.text = "X" * 8000
    deck.slides[0].items = [text.model_copy(update={"id": str(i)}) for i in range(10)]
    package = slides.export_slides(deck)
    monkeypatch.setattr(settings, "ARTIFACT_MAX_BYTES", len(package))
    with pytest.raises(BadRequestError):
        slides.import_slides(package)


def test_incomplete_or_discontinuous_charts_are_counted_as_skipped() -> None:
    presentation = Presentation(io.BytesIO(slides.export_slides(_deck())))
    frame = presentation.slides[0].shapes[2]
    assert isinstance(frame, GraphicFrame)
    points = frame.chart.element.xpath(".//c:val//c:pt")
    points[1].set("idx", "9")
    for step in range(2):
        if step:
            points[1].getparent().remove(points[1])
        output = io.BytesIO()
        presentation.save(output)
        result = slides.import_slides(output.getvalue())
        assert result.skipped == 1
        assert [item.kind for item in result.deck.slides[0].items] == ["text", "image"]


def test_chart_adapter_rejects_an_unexpected_library_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(SlideShapes, "add_chart", lambda *args: None)
    with pytest.raises(TypeError, match="frame containing a chart"):
        slides.export_slides(_deck())


@pytest.mark.parametrize(
    ("plot", "shape"),
    [("column", "rectangle"), ("bar", "ellipse"), ("line", "line"), ("area", "arrow")],
)
def test_edited_objects_are_native_and_survive_a_round_trip(plot: Plot, shape: ShapeKind) -> None:
    deck = _deck()
    text, _, chart = deck.slides[0].items
    assert isinstance(text, SlideText) and isinstance(chart, SlideChart)
    text.font = "Georgia"
    text.italic = text.underline = True
    text.align = "center"
    chart.plot = plot
    deck.slides[0].items.append(
        SlideShape(
            kind="shape", shape=shape, id="callout", x=55, y=20, w=130, h=15, color="#123456"
        )
    )
    result = slides.import_slides(slides.export_slides(deck))
    assert result.skipped == 0
    assert [s.model_dump(exclude={"id"}) for s in result.deck.slides[0].items] == [
        s.model_dump(exclude={"id"}) for s in deck.slides[0].items
    ]
