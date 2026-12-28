"""Editable slide interchange. Geometry is in points on a 960 by 540 canvas."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import settings

WIDTH = 960
HEIGHT = 540
MAX_SLIDES = 50
MAX_ITEMS = 50
MAX_POINTS = 24
MAX_SHAPES = 300

type Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
type Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class SlideObject(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Identifier
    x: int = Field(ge=0, lt=WIDTH)
    y: int = Field(ge=0, lt=HEIGHT)
    w: int = Field(ge=1, le=WIDTH)
    h: int = Field(ge=1, le=HEIGHT)

    @model_validator(mode="after")
    def inside_slide(self) -> Self:
        if self.x + self.w > WIDTH or self.y + self.h > HEIGHT:
            raise ValueError("An object extends beyond the slide")
        return self


type SlideFont = Literal[
    "Arial", "Georgia", "Verdana", "Trebuchet MS", "Times New Roman", "Courier New"
]
type Alignment = Literal["left", "center", "right"]
type Plot = Literal["column", "bar", "line", "area"]
type ShapeKind = Literal["rectangle", "ellipse", "line", "arrow"]


class SlideShape(SlideObject):
    kind: Literal["shape"]
    shape: ShapeKind
    color: Color


class SlideText(SlideObject):
    kind: Literal["text"]
    text: str = Field(max_length=8192)
    size: int = Field(ge=6, le=160)
    bold: bool
    font: SlideFont = "Arial"
    italic: bool = False
    underline: bool = False
    align: Alignment = "left"
    color: Color


class SlideImage(SlideObject):
    kind: Literal["image"]
    src: str = Field(
        max_length=4_000_000, pattern=r"^data:image/(png|jpeg);base64,[A-Za-z0-9+/]+={0,2}$"
    )
    alt: str = Field(max_length=256)


class SlidePoint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    label: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f]+$")
    value: float = Field(ge=-1e12, le=1e12, allow_inf_nan=False)


class SlideChart(SlideObject):
    kind: Literal["chart"]
    plot: Plot = "column"
    points: list[SlidePoint] = Field(min_length=1, max_length=MAX_POINTS)
    color: Color


type SlideItem = Annotated[
    SlideText | SlideImage | SlideChart | SlideShape, Field(discriminator="kind")
]


class SlidePage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Identifier
    background: Color
    items: list[SlideItem] = Field(max_length=MAX_ITEMS)


class SlideDeck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    slides: list[SlidePage] = Field(min_length=1, max_length=MAX_SLIDES)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if sum(len(page.items) for page in self.slides) > MAX_SHAPES:
            raise ValueError("Too many objects in the presentation")
        if len(self.model_dump_json().encode()) > settings.ARTIFACT_MAX_BYTES:
            raise ValueError("Presentation exceeds the app size limit")
        return self


class SlideImport(BaseModel):
    deck: SlideDeck
    skipped: int
