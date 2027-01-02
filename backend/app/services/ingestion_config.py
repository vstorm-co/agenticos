"""How a collection's documents are read, split and described.

Every one of these choices used to be a deployment setting. `PDF_PARSER` named
one parser for the whole installation, `RAG_CHUNK_SIZE` one chunk size, and
`RAG_IMAGE_DESCRIPTION_MODEL` one model - read from the environment, invisible
in the product, and the same for a scanned archive of contracts as for a folder
of Markdown notes. This module moves that decision onto the collection, where
the person who owns the documents can see it and change it.

Those variables are gone rather than kept as defaults. Leaving them would have
meant two places to look and one of them unreachable from the product, so the
field defaults below are the only defaults; what stays in `Settings` is the
deployment's half - where vectors live, and the credentials and network
addresses a tenant must not choose (see :func:`rag_settings_for`).

Three things are worth stating before reading the models below.

**The parser is per collection and may be overridden per upload; the embedding
model is neither.** Changing which parser reads PDFs affects only documents
ingested afterwards, so an override for one file is meaningful and harmless.
The embedding model is not like that: `PgVectorStore` writes
`embedding vector(N)` into the collection's table at creation, with `N`
derived from the model name, so a second model either produces vectors that
cannot be written at all or vectors that sit next to the first model's and are
compared against them as though they meant the same thing. It is therefore
recorded on the knowledge base at creation and enforced at ingest - see
:meth:`IngestionConfigService.check_embedding_model`.

**The model comes from a model profile, not from a name.** Everything else on
this platform picks a model by profile id and lets
:class:`app.services.model_profile.ModelProfileService` unseal the credential
for the organization that owns it. Image description was the last caller
constructing `Agent("some/model")` and letting Pydantic AI find a key in the
environment, which on a multi-tenant deployment bills one organization's
ingestion to a platform-wide key.

**Image description is off by default.** The deployment flag it replaces
(`RAG_ENABLE_IMAGE_DESCRIPTION`) defaulted to on because it cost nothing to
say so - the model came from `AI_MODEL` and the key from the environment.
Turning it on now means choosing a model profile whose key the organization
pays for, which is a decision somebody should make rather than inherit.
"""

import logging
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_ai.settings import ModelSettings, ThinkingEffort
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.core.field_errors import field_problems, refused_field
from app.core.permissions import Perm
from app.core.secret_kinds import (
    NOT_STORED_FOR_ADDRESS,
    ApiKeySecret,
    SecretKind,
    may_send,
    unseal_secret,
)
from app.core.vault import VaultScope
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.service_connection import ServiceConnection, ServiceConnectionKind
from app.repositories import organization_secret_repo, service_connection_repo
from app.services.authz import Action, AuthorizationService, SecretTarget
from app.services.authz.types import Principal
from app.services.model_profile import ModelProfileService
from app.services.rag import embedding_providers
from app.services.rag._pictures import PictureStore
from app.services.rag.config import (
    EMBEDDING_DIMENSIONS,
    PdfParser,
    RAGSettings,
)
from app.services.rag.docling import ParserTaskStore
from app.services.rag.documents import DocumentProcessor
from app.services.rag.image_describer import (
    IMAGE_DESCRIPTION_PROMPT,
    BaseImageDescriber,
    DeferredDescriber,
    DescriptionCache,
    PydanticAIImageDescriber,
)
from app.services.rag.parser_errors import ParserEndpoint


async def _authorized(
    db: AsyncSession,
    ctx: Principal,
    secret: OrganizationSecret,
    perm: Perm = Perm.SECRETS_VIEW,
    **_: object,
) -> bool:
    decision = await AuthorizationService(db).authorize(
        ctx,
        Action.SECRETS_VIEW,
        SecretTarget(secret_id=secret.id, row=secret),
    )
    return decision.allowed


__all__ = [
    "ChunkingStrategy",
    "DoclingTableMode",
    "ImageDescription",
    "ImageDescriptionOverride",
    "IngestionConfig",
    "IngestionConfigService",
    "IngestionOverride",
    "LiteParseOutputFormat",
    "LlamaParseTier",
    "PdfParserName",
    "PyMuPDFOutputFormat",
    "deployment_defaults",
    "parse_override",
]


class PdfParserName(StrEnum):
    """Which of the six implemented parsers reads a PDF.

    `pymupdf` is local, fast and free, and the only one that extracts embedded
    images for description. `llamaparse` is a cloud service billed per page
    that returns markdown. `liteparse` is local and layout-aware, keeping
    tables as ASCII grids rather than flattening them into markdown. `docling`
    is the organization's own Docling Serve, reached through a service connection:
    page-accurate markdown with tables and OCR, on hardware the organization runs.
    `openai_vision` draws every page and has a vision model (dots.ocr, olmOCR, a
    Qwen-VL) behind an OpenAI-compatible API read it, ignoring the text layer.
    `markdown_http` sends the file to any server answering the Markdown contract
    (MinerU, Marker, the organization's own). The last three name a
    `document_parser` service connection of the same provider.
    """

    PYMUPDF = "pymupdf"
    LLAMAPARSE = "llamaparse"
    LITEPARSE = "liteparse"
    DOCLING = "docling"
    OPENAI_VISION = "openai_vision"
    MARKDOWN_HTTP = "markdown_http"

    @property
    def connected(self) -> bool:
        """Whether this parser sends documents to a `document_parser` connection."""
        return self in CONNECTED_PARSERS


CONNECTED_PARSERS = frozenset(
    {PdfParserName.DOCLING, PdfParserName.OPENAI_VISION, PdfParserName.MARKDOWN_HTTP}
)
"""The parsers that name a document parser connection, whose provider is the parser's name."""

PARSER_LABELS: dict[str, str] = {
    "docling": "Docling Serve",
    "openai_vision": "vision model",
    "markdown_http": "Markdown parser",
}


class DoclingTableMode(StrEnum):
    """How closely Docling reads table structure. Ignored by the other parsers."""

    FAST = "fast"
    ACCURATE = "accurate"


class LlamaParseTier(StrEnum):
    """LlamaParse's own quality/price ladder. Ignored by the other parsers."""

    FAST = "fast"
    COST_EFFECTIVE = "cost_effective"
    AGENTIC = "agentic"
    AGENTIC_PLUS = "agentic_plus"


class PyMuPDFOutputFormat(StrEnum):
    """What PyMuPDF renders a page as.

    `markdown` reads tables as tables, in place, and escapes plain text where it
    would otherwise read as markup. `text` is the earlier output: the page's text
    blocks joined, nothing detected, nothing escaped.
    """

    MARKDOWN = "markdown"
    TEXT = "text"


class LiteParseOutputFormat(StrEnum):
    """What LiteParse renders a page as.

    `json` is the binding's own default and carries bounding boxes we do not
    index, so it is not offered: for RAG the choice is between reconstructed
    markdown and the spatial text grid.
    """

    MARKDOWN = "markdown"
    TEXT = "text"


class ChunkingStrategy(StrEnum):
    """How a parsed page is cut into the pieces that get embedded."""

    RECURSIVE = "recursive"
    MARKDOWN = "markdown"
    FIXED = "fixed"
    STRUCTURED = "structured"


class ImageDescription(BaseModel):
    """The model that turns pictures inside a document into searchable text."""

    model_config = ConfigDict(extra="forbid")

    model_profile_id: UUID | None = Field(
        default=None,
        json_schema_extra={"x-resource": "model_profile"},
        description=(
            "Which of the organization's model profiles reads the images; null "
            "uses the organization's default profile."
        ),
    )
    prompt: str = Field(
        default=IMAGE_DESCRIPTION_PROMPT,
        min_length=1,
        max_length=4000,
        description="What the model is asked to say about each image.",
    )
    temperature: float | None = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description=(
            "Unset means the parameter is not sent at all, which is not the same "
            "as sending zero: reasoning models reject temperature outright."
        ),
    )
    thinking: ThinkingEffort | None = Field(
        default=None,
        description=(
            "How hard the model reasons before describing an image. Unset means "
            "no reasoning is requested; a level a provider does not have maps to "
            "its closest one."
        ),
    )

    min_image_area_percent: float = Field(
        default=0.5,
        ge=0.0,
        le=100.0,
        description=(
            "Pictures drawn smaller than this share of their page are not described: "
            "icons, bullets and rules cost a model call each and add nothing to search. "
            "0 describes every picture."
        ),
    )
    max_image_area_percent: float = Field(
        default=90.0,
        ge=0.0,
        le=100.0,
        description=(
            "Pictures drawn over more than this share of their page are not described: "
            "a full-page background or a scanned page behind its own text costs a model "
            "call and repeats what the page already says. 100 describes every picture."
        ),
    )

    def model_settings(self) -> ModelSettings:
        """The provider parameters this configuration asks for, and no others.

        Built by omission rather than by defaulting, for the reason
        :class:`app.agents.spec.ModelSettingsSpec` gives: a `temperature` key
        with a value nobody chose is a request some models refuse outright.
        """
        chosen: ModelSettings = {}
        if self.temperature is not None:
            chosen["temperature"] = self.temperature
        if self.thinking is not None:
            chosen["thinking"] = self.thinking
        return chosen


class IngestionConfig(BaseModel):
    """What a collection's owner chose. Stored on `knowledge_bases`.

    The defaults are the values the template shipped as environment defaults, so
    a collection created without an opinion behaves as this platform always did
    - with the single exception noted in the module docstring.
    """

    model_config = ConfigDict(extra="forbid")

    pdf_parser: PdfParserName = Field(
        default=PdfParserName.PYMUPDF,
        description="Which parser reads PDFs and every other format it claims. Only .txt and .md use the built-in reader.",
    )
    ocr: bool = Field(
        default=False,
        description=(
            "Read scanned pages as images. PyMuPDF falls back to the image model "
            "for a page with almost no text; LiteParse runs its own OCR; Docling "
            "OCRs the pages it finds no text on, or every page when auto OCR is off."
        ),
    )
    llamaparse_tier: LlamaParseTier = Field(
        default=LlamaParseTier.AGENTIC,
        description="LlamaParse quality tier. Ignored by the other parsers.",
    )
    llamaparse_secret_id: UUID | None = Field(
        default=None,
        json_schema_extra={"x-resource": "secret"},
        description=(
            "The organization vault key LlamaParse calls are billed to. Required "
            "when the parser is LlamaParse - there is no deployment key. Ignored "
            "by the other parsers."
        ),
    )
    ocr_endpoint_id: UUID | None = Field(
        default=None,
        json_schema_extra={"x-resource": "local_service"},
        description=(
            "The OCR server LiteParse sends pages to: a service connection of kind "
            "`ocr`, the organization's own or the deployment's. Omit to run the "
            "Tesseract bundled with the worker. Ignored by the other parsers."
        ),
    )
    auto_ocr: bool = Field(
        default=True,
        description=(
            "Let LiteParse or Docling decide per document whether OCR is needed, "
            "using a cheap text-layer check. OCR dominates the cost of a parse and "
            "most documents are born digital and need none of it. Turn this off to "
            "OCR every page unconditionally."
        ),
    )
    ocr_language: str = Field(
        default="eng",
        pattern=r"^[a-z]{3}(\+[a-z]{3})*$",
        description=(
            "Tesseract language code for LiteParse's OCR - three letters, "
            "'eng' not 'en', and '+'-joined for several ('eng+pol')."
        ),
    )
    pymupdf_output_format: PyMuPDFOutputFormat = Field(
        default=PyMuPDFOutputFormat.MARKDOWN,
        description=(
            "What PyMuPDF returns. Markdown puts tables back as tables where they "
            "sit on the page and escapes text that would read as markup; text keeps "
            "the page's text blocks as they are, with no table detection."
        ),
    )
    pymupdf_remove_headers_footers: bool = Field(
        default=True,
        description=(
            "Let PyMuPDF drop running headers and footers: text at the top or bottom "
            "of at least 70% of the pages (or of the odd or even ones), the same or "
            "differing only in the page number. The first page each one is on keeps "
            "it. Turn this off to keep every line of a page."
        ),
    )
    liteparse_output_format: LiteParseOutputFormat = Field(
        default=LiteParseOutputFormat.MARKDOWN,
        description=(
            "What LiteParse returns. Markdown reconstructs headings, tables and "
            "lists from the layout, which is what the markdown chunking strategy "
            "splits on; text keeps the spatial grid instead."
        ),
    )
    liteparse_remove_headers_footers: bool = Field(
        default=True,
        description=(
            "Let LiteParse drop running headers and footers by the same rule as "
            "PyMuPDF: text at the top or bottom of at least 70% of the pages (or of "
            "the odd or even ones), the same or differing only in the page number. "
            "The first page each one is on keeps it. Turn this off to keep every line."
        ),
    )
    liteparse_dpi: float = Field(
        default=150.0,
        ge=72.0,
        le=600.0,
        description="Rendering resolution for OCR. Higher reads faint scans; slower.",
    )
    max_pages: int = Field(
        default=1000,
        ge=1,
        le=10000,
        description=(
            "Pages LiteParse or Docling reads before it stops. The setting that "
            "actually bounds the cost of one document - the timeout only bounds the wait."
        ),
    )
    parse_timeout_seconds: float = Field(
        default=600.0,
        gt=0.0,
        le=3600.0,
        description=(
            "How long LiteParse may spend on one document. Docling is given the same "
            "limit, capped at 3000 seconds so its refusal arrives before the job's own."
        ),
    )
    parser_connection_id: UUID | None = Field(
        default=None,
        json_schema_extra={"x-resource": "local_service"},
        description=(
            "The `document_parser` service connection the parser sends documents to, "
            "whose provider is the parser. Required for `docling`, `openai_vision` and "
            "`markdown_http`; ignored by the others."
        ),
    )
    vision_prompt: str | None = Field(
        default=None,
        min_length=1,
        max_length=4000,
        description=(
            "What the vision model is asked for each page; empty uses the built-in "
            "Markdown prompt. Ignored by the other parsers."
        ),
    )
    docling_ocr_languages: list[Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "Two-letter language codes Docling's OCR reads ('de', 'en'). Empty leaves "
            "the choice to the engine. Ignored by the other parsers."
        ),
    )
    docling_ocr_preset: str = Field(
        default="auto",
        pattern=r"^[a-z0-9_-]{1,64}$",
        description="Docling's OCR engine preset. Ignored by the other parsers.",
    )
    docling_table_mode: DoclingTableMode = Field(
        default=DoclingTableMode.ACCURATE,
        description="How closely Docling reads table structure. Ignored by the other parsers.",
    )
    chunk_size: int = Field(
        default=2500, ge=64, le=8192, description="Characters per embedded chunk."
    )
    chunk_overlap: int = Field(
        default=200,
        ge=0,
        le=4096,
        description="Characters each chunk repeats from the previous one.",
    )
    chunking_strategy: ChunkingStrategy = Field(default=ChunkingStrategy.RECURSIVE)
    describe_images: bool = Field(
        default=False,
        description=(
            "Send images found in a document to a model and index what it says. "
            "Requires a usable model profile, which is checked when this is set."
        ),
    )
    image_description: ImageDescription = Field(default_factory=ImageDescription)

    @property
    def reads_with_model(self) -> bool:
        """Whether a model reads part of each document: its pictures, or its scans.

        PyMuPDF reads a scanned page by sending it to the image model, so its OCR
        needs that model as much as describing pictures does. The other parsers
        OCR on their own.
        """
        return self.describe_images or (self.ocr and self.pdf_parser is PdfParserName.PYMUPDF)

    @model_validator(mode="after")
    def overlap_fits_inside_a_chunk(self) -> IngestionConfig:
        """An overlap as large as the chunk advances by almost nothing.

        :class:`app.services.rag._splitters.RecursiveCharacterSplitter` carries
        as much of the previous chunk as still fits, so an overlap equal to the
        chunk size leaves room for roughly one new piece each time: 200 words at
        `chunk_size=100` come out as 174 chunks holding nineteen times the
        source text. It terminates, and it is not chunking. Refusing the pair
        here means the form is what says so.
        """
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) must be smaller than "
                f"chunk_size ({self.chunk_size})"
            )
        return self


class ImageDescriptionOverride(BaseModel):
    """The image-description fields for one upload; unset fields inherit.

    `None` is a value here, not an absence: sending `model_profile_id: null`
    asks for the organization's default profile even when the collection names a
    specific one. Omitting the key inherits. Pydantic's `model_fields_set` is
    what tells the two apart, which is why the merge below uses
    `exclude_unset`.
    """

    model_config = ConfigDict(extra="forbid")

    model_profile_id: UUID | None = None
    prompt: str | None = Field(default=None, min_length=1, max_length=4000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    thinking: ThinkingEffort | None = None
    min_image_area_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    max_image_area_percent: float | None = Field(default=None, ge=0.0, le=100.0)

    @field_validator("min_image_area_percent", "max_image_area_percent")
    @classmethod
    def _not_null(cls, value: float | None, info: ValidationInfo) -> float:
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null; omit it to inherit")
        return value

    def applied_to(self, base: ImageDescription) -> ImageDescription:
        return base.model_copy(update=self.model_dump(exclude_unset=True))


logger = logging.getLogger(__name__)


class IngestionOverride(BaseModel):
    """One upload's departures from its collection's configuration.

    Everything the collection can be configured with is here except the
    embedding model, which is not a per-document choice - see the module
    docstring. An empty override is the ordinary case and means "as configured".
    """

    model_config = ConfigDict(extra="forbid")

    pdf_parser: PdfParserName | None = None
    ocr: bool | None = None
    llamaparse_tier: LlamaParseTier | None = None
    auto_ocr: bool | None = None
    ocr_language: str | None = Field(default=None, pattern=r"^[a-z]{3}(\+[a-z]{3})*$")
    pymupdf_output_format: PyMuPDFOutputFormat | None = None
    pymupdf_remove_headers_footers: bool | None = None
    liteparse_output_format: LiteParseOutputFormat | None = None
    liteparse_remove_headers_footers: bool | None = None
    liteparse_dpi: float | None = Field(default=None, ge=72.0, le=600.0)
    max_pages: int | None = Field(default=None, ge=1, le=10000)
    parse_timeout_seconds: float | None = Field(default=None, gt=0.0, le=3600.0)
    docling_ocr_languages: list[Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]] | None = (
        Field(default=None, max_length=8)
    )
    docling_ocr_preset: str | None = Field(default=None, pattern=r"^[a-z0-9_-]{1,64}$")
    docling_table_mode: DoclingTableMode | None = None
    chunk_size: int | None = Field(default=None, ge=64, le=8192)
    chunk_overlap: int | None = Field(default=None, ge=0, le=4096)
    chunking_strategy: ChunkingStrategy | None = None
    describe_images: bool | None = None
    image_description: ImageDescriptionOverride | None = None

    @property
    def is_empty(self) -> bool:
        """Whether this override asks for anything at all.

        A document records the override it was ingested with, and recording an
        object that says nothing would make every upload look like a departure.
        """
        return not self.model_fields_set

    def applied_to(self, base: IngestionConfig) -> IngestionConfig:
        """The configuration this upload actually runs with.

        Re-validated rather than copied, because the merged pair is what has to
        be legal: a collection with `chunk_size=512` and an override setting
        `chunk_overlap=600` is two individually valid numbers and one
        configuration that does not terminate.

        Raises:
            BadRequestError: If the merged configuration is not legal. The
                refusal is about the form field the override arrived in, so it
                leaves as the same refusal :func:`parse_override` raises for a
                field the override could not be read from at all - a raw
                `ValidationError` reaches no handler, so the upload answered a
                500 for a number the caller typed (#874). The pair rule names
                neither field in `loc`, so the refusal falls back to
                `ingestion_config` - the same field the 422 names when the pair
                arrives as a collection's own settings, so the form marks one
                place whichever entry point refused.
        """
        changes = self.model_dump(exclude_unset=True, exclude={"image_description"})
        if self.image_description is not None:
            changes["image_description"] = self.image_description.applied_to(base.image_description)
        try:
            return IngestionConfig.model_validate({**base.model_dump(), **changes})
        except ValidationError as exc:
            raise BadRequestError(
                message="The 'ingestion' field is not a valid override for this collection",
                details={"fields": field_problems(exc.errors(), root="ingestion_config")},
            ) from exc


def parse_override(raw: str | None) -> IngestionOverride | None:
    """Read a per-upload override off a multipart form field.

    An upload is `multipart/form-data`, so its settings cannot travel as a
    JSON body next to the file. They travel as one field holding JSON rather
    than as a dozen flat fields, so the wire format is the same shape as the
    stored configuration and the nested image-description group survives.

    Raises:
        BadRequestError: If the field is not valid JSON for an override. Silently
            ignoring it would ingest the document with the collection's settings
            while the caller believed otherwise, which is the one outcome an
            override must never have.
    """
    if raw is None or not raw.strip():
        return None
    try:
        return IngestionOverride.model_validate_json(raw)
    except ValidationError as exc:
        raise BadRequestError(
            message="The 'ingestion' field is not a valid ingestion override",
            details={"fields": field_problems(exc.errors(), root="ingestion_config")},
        ) from exc


def deployment_defaults() -> IngestionConfig:
    """The configuration a collection gets when nobody chooses one.

    Deliberately not read from the environment. How a collection parses its
    documents is a per-collection choice that lives on the row, and an
    installation-wide `PDF_PARSER`/`RAG_CHUNK_SIZE` is a leftover from the
    template this project was generated from: it makes the same form produce
    different collections on two deployments, and there is nowhere in the
    product to see or change it.

    The field defaults on :class:`IngestionConfig` are therefore the only
    defaults. Anyone wanting different ones sets them on the collection, where
    they are visible, auditable and per tenant.
    """
    return IngestionConfig()


def chosen_embedding(model: str | None, *, measured_dim: int | None = None) -> tuple[str, int]:
    """The embedding model a new collection will index with, and its width.

    A named model must be one this build knows the width of, because the vector
    column is created at that number and a wrong guess poisons the collection
    from its first insert. There is no deployment default to fall back to: the
    form offers the models the chosen provider serves, and one of them has to
    be chosen.

    Args:
        model: The model the form named.
        measured_dim: The width a custom endpoint answered with when it was
            tested. Given for a provider that serves any model, whose width no
            catalog states; it replaces the catalog's lookup.

    Raises:
        BadRequestError: If no model was named, or the named one has no known
            dimension - on the `embedding_model` field either way.
    """
    if model is None:
        raise refused_field(
            "embedding_model",
            "Choose the embedding model this collection indexes with; there is no "
            "deployment-wide default.",
        )
    if measured_dim is not None:
        if not 1 <= measured_dim <= embedding_providers.MAX_MEASURED_DIM:
            raise refused_field(
                "embedding_model",
                f"A collection can index vectors of 1 to {embedding_providers.MAX_MEASURED_DIM} "
                f"dimensions; this endpoint answered with {measured_dim}.",
                dim=measured_dim,
            )
        return model, measured_dim
    if model not in EMBEDDING_DIMENSIONS:
        raise refused_field(
            "embedding_model",
            f"'{model}' is not an embedding model this build knows. "
            f"Choose one of: {', '.join(sorted(EMBEDDING_DIMENSIONS))}.",
        )
    return model, EMBEDDING_DIMENSIONS[model]


def rag_settings_for(
    config: IngestionConfig,
    *,
    llamaparse_api_key: str | None = None,
    ocr_server_url: str | None = None,
    parser: ParserEndpoint | None = None,
) -> RAGSettings:
    """Turn a collection's choices into the settings object the pipeline takes.

    `llamaparse_api_key` is the resolved credential of the vault key the
    configuration names; `ocr_server_url` the address of the service connection it
    names; `parser` the address, key and model of the document parser connection it
    names. They
    arrive resolved because the configuration holds ids, not values: a credential
    must not sit in a stored row, and an address is a row an operator may edit or
    turn off between two parses.
    """
    return RAGSettings(
        chunk_size=config.chunk_size,
        chunk_overlap=config.chunk_overlap,
        chunking_strategy=config.chunking_strategy.value,
        enable_ocr=config.ocr,
        pdf_parser=PdfParser(
            method=config.pdf_parser.value,
            api_key=llamaparse_api_key or "",
            tier=config.llamaparse_tier.value,
            liteparse_ocr_server_url=ocr_server_url,
            liteparse_ocr_language=config.ocr_language,
            liteparse_timeout_seconds=config.parse_timeout_seconds,
            liteparse_auto_ocr=config.auto_ocr,
            pymupdf_output_format=config.pymupdf_output_format.value,
            pymupdf_remove_headers_footers=config.pymupdf_remove_headers_footers,
            liteparse_output_format=config.liteparse_output_format.value,
            liteparse_remove_headers_footers=config.liteparse_remove_headers_footers,
            liteparse_dpi=config.liteparse_dpi,
            liteparse_max_pages=config.max_pages,
            parser_connection_id=parser.connection_id if parser else None,
            parser_base_url=parser.base_url if parser else None,
            parser_api_key=(parser.api_key or "") if parser else "",
            parser_model=parser.model if parser else None,
            vision_prompt=config.vision_prompt,
            docling_ocr_languages=list(config.docling_ocr_languages),
            docling_ocr_preset=config.docling_ocr_preset,
            docling_table_mode=config.docling_table_mode.value,
        ),
        enable_image_description=config.describe_images,
        min_image_area_percent=config.image_description.min_image_area_percent,
        max_image_area_percent=config.image_description.max_image_area_percent,
    )


def _chosen_reading_model(config: IngestionConfig) -> UUID:
    """The model profile that reads this collection's pictures or scans.

    There is no organization default to fall back on, and the model profile
    service's own refusal speaks of an agent. A collection that switched OCR on
    under PyMuPDF may not know that this asks for a model at all.

    Raises:
        BadRequestError: If no model profile is chosen.
    """
    chosen = config.image_description.model_profile_id
    if chosen is not None:
        return chosen
    if config.describe_images:
        message = (
            "This knowledge base describes pictures and has no model chosen to describe "
            "them. Choose one under Read by a model in its settings."
        )
    else:
        message = (
            "This knowledge base reads scanned pages with PyMuPDF, which sends them to a "
            "model, and has no model chosen. Choose one under Read by a model in its "
            "settings, or turn OCR off."
        )
    raise refused_field("model_profile_id", message)


class IngestionConfigService:
    """Resolves a configuration into the things that actually run.

    Three jobs, and they are separate on purpose: proving a configuration is
    usable while a form is still open, refusing a collection whose vectors a new
    embedding model would invalidate, and building the parser a worker runs.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def resolved_image_model(
        self, organization_id: UUID, config: IngestionConfig
    ) -> str | None:
        """The `provider:model` that reads pictures or scans, or `None` if none does.

        Called when a configuration is *set* rather than when it is used, which
        is this platform's habit: a model profile that does not resolve is a
        form error here and an unexplained ingestion failure an hour later
        otherwise. The string it returns is recorded on every document the
        configuration produces, because a profile can be edited or deleted and
        the transcript of what read a document should not change with it.

        Raises:
            NotFoundError: If the named profile is not this organization's.
            BadRequestError: If a model reads the documents and none is chosen,
                or the profile is not a chat model or has no usable credential.
        """
        if not config.reads_with_model:
            return None
        spec = await ModelProfileService(self.db).resolve_for_organization(
            organization_id, profile_id=_chosen_reading_model(config)
        )
        return f"{spec.provider}:{spec.model}"

    def check_embedding_model(
        self, *, collection: str, built_with: str, provider: str, dim: int
    ) -> None:
        """Refuse to index into a collection whose model this build cannot run.

        The store embeds each collection with the model recorded on its row,
        so a collection keeps embedding with what it was built with whatever a
        later catalog offers. What still has to be refused is a model this
        build has *no width for*: the
        vectors could not be produced at all, and the upload would otherwise be
        accepted and die in a worker with nothing on screen. A collection on a
        provider that serves any model recorded its width when it was created, so
        the row is its own answer.

        Raises:
            BadRequestError: If the collection's recorded model has no known
                dimension in this build.
        """
        entry = embedding_providers.get(provider)
        if built_with in EMBEDDING_DIMENSIONS or (
            entry is not None and entry.any_model and entry.serves(built_with, dim)
        ):
            return
        raise BadRequestError(
            message=(
                f"Collection '{collection}' was indexed with '{built_with}', which this "
                "build does not know how to embed with. Upgrade the deployment, or create "
                "a new collection and re-ingest its documents."
            ),
            details={"collection": collection, "built_with": built_with},
        )

    async def build_describer(
        self, organization_id: UUID | None, config: IngestionConfig
    ) -> BaseImageDescriber | None:
        """The image describer this configuration asks for, credentials included.

        Resolved here rather than carried from the request that accepted the
        upload: a sealed credential must not travel through a task argument, and
        the organization that owns the document is enough to unseal it.

        Raises:
            BadRequestError: If the configuration asks a model to read pictures or
                scans and the ingestion has no organization to resolve a profile in - a
                document ingested by a connector sync that predates organization
                stamping, say. Refusing is the point: the alternative is a
                document indexed with its diagrams silently missing, which looks
                exactly like a document whose diagrams were never there.
        """
        if not config.reads_with_model:
            return None
        if organization_id is None:
            raise BadRequestError(
                message=(
                    "This collection has a model read the images in its documents, and this "
                    "ingestion has no organization to resolve a model profile in."
                ),
                details={"model_profile_id": str(config.image_description.model_profile_id)},
            )
        spec = await ModelProfileService(self.db).resolve_for_organization(
            organization_id, profile_id=_chosen_reading_model(config)
        )
        return PydanticAIImageDescriber(
            model=spec.build(),
            prompt=config.image_description.prompt,
            model_settings={**spec.params, **config.image_description.model_settings()},
        )

    async def build_processor(
        self,
        organization_id: UUID | None,
        config: IngestionConfig,
        *,
        task_store: ParserTaskStore | None = None,
        description_cache: DescriptionCache | None = None,
        picture_store: PictureStore | None = None,
        defer_model: bool = False,
    ) -> DocumentProcessor:
        """The parser/chunker pair a document is about to be run through.

        `defer_model` is a preview's parse, which is the parser alone: the model is
        resolved, so a profile that has gone is still refused, but asked nothing.
        What it would read is marked for the preview, and read when indexed.

        `description_cache` keeps each picture's description as it arrives and
        `picture_store` the described pictures; both are used only when the
        collection describes pictures and the model is asked.

        Every credential and address is resolved here, before the document is
        ingested, so a connection that has gone, been turned off or lost its key
        fails before any parsing starts. The queue retries such a failure once,
        as it does a LlamaParse key that is gone.
        """
        rag_settings = rag_settings_for(
            config,
            llamaparse_api_key=await self._llamaparse_key(organization_id, config),
            ocr_server_url=await self._ocr_server_url(organization_id, config),
            parser=await self._parser_endpoint(organization_id, config),
        )
        describer = await self.build_describer(organization_id, config)
        asked = describer is not None and not defer_model
        if describer is not None and defer_model:
            describer = DeferredDescriber()
        return DocumentProcessor(
            settings=rag_settings,
            image_describer=describer,
            parser_task_store=task_store,
            description_cache=description_cache if asked else None,
            picture_store=picture_store if asked else None,
        )

    async def check_llamaparse_secret(
        self, organization_id: UUID | None, config: IngestionConfig, *, ctx: Principal
    ) -> None:
        """Refuse a LlamaParse collection with no key, or with one it may not use.

        Checked while the form is open, because the parse itself refuses too:
        there is no deployment key to fall back to, so a collection on LlamaParse
        with no vault key is one whose first document fails, and the person who
        can fix that is the one filling in this form.

        Naming a key lends it to every upload into the collection, so the caller
        has to be able to see it. One they cannot see reads as one the vault does
        not hold, so the refusal cannot map another member's private keys.

        Raises:
            BadRequestError: If the parser is LlamaParse and no key is named, the
                named key is missing from the vault or not the caller's to see, or
                is for something other than LlamaParse - each on the field that
                was wrong.
        """
        if config.pdf_parser is not PdfParserName.LLAMAPARSE:
            return
        if organization_id is None:
            raise refused_field(
                "pdf_parser",
                "LlamaParse needs a vault key, and an app-scoped collection has no vault. "
                "Choose a parser that runs in the worker.",
            )
        if config.llamaparse_secret_id is None:
            raise refused_field(
                "llamaparse_secret_id",
                "Choose the vault key LlamaParse bills; there is no deployment-wide key.",
            )
        row = await organization_secret_repo.get(
            self.db, config.llamaparse_secret_id, organization_id=organization_id
        )
        if row is None or not await _authorized(self.db, ctx, row):
            raise refused_field(
                "llamaparse_secret_id", "That key is not in this organization's vault."
            )
        if row.purpose != "llamaparse":
            raise refused_field(
                "llamaparse_secret_id", f"That key is for {row.purpose}, not LlamaParse."
            )

    async def check_ocr_endpoint(
        self, organization_id: UUID | None, config: IngestionConfig
    ) -> None:
        """Refuse an OCR server this collection may not name, while the form is open.

        Raises:
            BadRequestError: If the named service connection is not visible to this
                collection, is not an OCR server, or is turned off.
        """
        if config.ocr_endpoint_id is None:
            return
        await self._ocr_service(organization_id, config.ocr_endpoint_id)

    async def check_parser_connection(
        self, organization_id: UUID | None, config: IngestionConfig, *, name_field: bool = True
    ) -> None:
        """Refuse a collection on a connected parser with no usable connection, while the form is open.

        Args:
            name_field: Whether the caller sent `parser_connection_id`. An upload
                never does - it can only switch the parser - so its refusal names no
                field, which would mark a control the upload form does not have.

        Raises:
            BadRequestError: If the parser sends documents to a connection and none is
                named, or the named one is not visible to this collection, is not a
                document parser of that parser's provider, or is turned off.
        """
        if not config.pdf_parser.connected:
            return
        label = PARSER_LABELS[config.pdf_parser.value]
        if config.parser_connection_id is None:
            if not name_field:
                raise BadRequestError(
                    message=(
                        f"This collection has no {label} connection, so an upload cannot "
                        f"choose that parser."
                    )
                )
            raise refused_field(
                "parser_connection_id",
                f"Choose the {label} this collection parses with; there is no "
                "deployment-wide default.",
            )
        await self.document_parser_service(
            organization_id,
            config.parser_connection_id,
            provider=config.pdf_parser.value,
            name_field=name_field,
        )

    async def _parser_endpoint(
        self, organization_id: UUID | None, config: IngestionConfig
    ) -> ParserEndpoint | None:
        """Where a connected parser sends the document, or None for the local parsers.

        Raises:
            BadRequestError: As `resolve_parser_endpoint`, and when no connection is named.
        """
        if not config.pdf_parser.connected:
            return None
        if config.parser_connection_id is None:
            label = PARSER_LABELS[config.pdf_parser.value]
            raise BadRequestError(
                message=f"This collection is set to the {label} parser but names no connection."
            )
        return await self.resolve_parser_endpoint(
            organization_id, config.parser_connection_id, provider=config.pdf_parser.value
        )

    async def resolve_parser_endpoint(
        self, organization_id: UUID | None, service_id: UUID, *, provider: str | None = None
    ) -> ParserEndpoint:
        """A document parser connection resolved for one use: address, key and model.

        `provider` is the one the caller's parser speaks; None takes the connection's
        own, which is how a chat attachment's reader names a connection.

        Raises:
            BadRequestError: If the connection is gone, turned off, not a document
                parser of that provider, or keyed and its key is gone, cannot be
                unsealed or is not an API key. Our own words, so they reach the
                document row whole.
        """
        row = await self.document_parser_service(
            organization_id, service_id, provider=provider, name_field=False
        )
        api_key: str | None = None
        if row.requires_key:
            api_key = await self._connection_key(row)
        return ParserEndpoint(
            connection_id=row.id,
            base_url=row.base_url.rstrip("/"),
            api_key=api_key,
            model=row.model,
        )

    async def _connection_key(self, row: ServiceConnection) -> str:
        """The unsealed key of a keyed document parser connection.

        What the vault or the cipher said stays in the log's exception class; the
        message names the connection and what to do.
        """
        details = {"parser_connection_id": row.id}
        gone = BadRequestError(
            message=(
                f"The vault key of the document parser '{row.name}' no longer holds a "
                "usable key. Choose another key on the connection."
            ),
            details=details,
        )
        if row.secret_id is None or row.organization_id is None:
            raise gone
        secret_row = await organization_secret_repo.get(
            self.db, row.secret_id, organization_id=row.organization_id
        )
        if secret_row is None:
            raise gone
        if not may_send(secret_row.endpoints, row.base_url):
            raise BadRequestError(
                message=(
                    f"The vault key of the document parser '{row.name}' is not stored for "
                    f"the connection's address. {NOT_STORED_FOR_ADDRESS}"
                ),
                details=details,
            )
        try:
            secret = unseal_secret(
                secret_row.sealed_secret,
                kind=SecretKind(secret_row.kind),
                scope=VaultScope.organization(row.organization_id),
                key_version=secret_row.key_version,
            )
        except Exception as exc:
            logger.warning(
                "document_parser_secret_unusable", extra={"error_type": type(exc).__name__}
            )
            raise BadRequestError(
                message=(
                    f"The vault key of the document parser '{row.name}' could not be "
                    "unsealed. Store it again, or choose another."
                ),
                details=details,
            ) from exc
        if not isinstance(secret, ApiKeySecret):
            raise BadRequestError(
                message=(
                    f"The vault entry of the document parser '{row.name}' does not hold "
                    "an API key. Choose one that does."
                ),
                details=details,
            )
        return secret.api_key.get_secret_value()

    async def _llamaparse_key(
        self, organization_id: UUID | None, config: IngestionConfig
    ) -> str | None:
        """The key a LlamaParse parse is billed to, or None for the other parsers.

        Raises rather than degrades: there is no deployment key to fall back to,
        so a missing or unusable key is a parse that cannot happen, and the
        refusal - our own, so it reaches the document row whole - has to say
        which key and why.

        Raises:
            BadRequestError: If the collection parses with LlamaParse and its key
                is unnamed, gone from the vault, cannot be unsealed or is not an
                API key.
        """
        if config.pdf_parser is not PdfParserName.LLAMAPARSE:
            return None
        if config.llamaparse_secret_id is None or organization_id is None:
            raise BadRequestError(
                message=(
                    "This collection parses with LlamaParse but names no vault key to bill, "
                    "and there is no deployment-wide key. Choose one under the collection's "
                    "parsing settings."
                ),
                details={"llamaparse_secret_id": config.llamaparse_secret_id},
            )
        row = await organization_secret_repo.get(
            self.db, config.llamaparse_secret_id, organization_id=organization_id
        )
        if row is None:
            raise BadRequestError(
                message=(
                    "The vault key this collection bills LlamaParse to is no longer in the "
                    "organization's vault. Choose another under the collection's parsing "
                    "settings."
                ),
                details={"llamaparse_secret_id": config.llamaparse_secret_id},
            )
        try:
            secret = unseal_secret(
                row.sealed_secret,
                kind=SecretKind(row.kind),
                scope=VaultScope.organization(organization_id),
                key_version=row.key_version,
            )
        except Exception as exc:
            logger.exception("llamaparse_secret_unusable", extra={"org": str(organization_id)})
            raise BadRequestError(
                message=(
                    "The vault key this collection bills LlamaParse to could not be unsealed. "
                    "Store it again, or choose another."
                ),
                details={"llamaparse_secret_id": config.llamaparse_secret_id},
            ) from exc
        if not isinstance(secret, ApiKeySecret):
            raise BadRequestError(
                message=(
                    "The vault entry this collection bills LlamaParse to does not hold an "
                    "API key. Choose one that does."
                ),
                details={"llamaparse_secret_id": config.llamaparse_secret_id},
            )
        return secret.api_key.get_secret_value()

    async def _ocr_server_url(
        self, organization_id: UUID | None, config: IngestionConfig
    ) -> str | None:
        """Where LiteParse sends pages for OCR, or None for the worker's own Tesseract."""
        if config.ocr_endpoint_id is None:
            return None
        return (await self._ocr_service(organization_id, config.ocr_endpoint_id)).base_url

    async def _ocr_service(
        self, organization_id: UUID | None, service_id: UUID
    ) -> ServiceConnection:
        row = await service_connection_repo.get_visible(
            self.db, service_id, organization_id=organization_id
        )
        if row is None:
            raise refused_field(
                "ocr_endpoint_id", "That service connection is not one this collection may name."
            )
        if row.kind != ServiceConnectionKind.OCR.value:
            raise refused_field(
                "ocr_endpoint_id", f"'{row.name}' is a {row.kind} service, not an OCR server."
            )
        if not row.is_active:
            raise refused_field(
                "ocr_endpoint_id",
                f"'{row.name}' is turned off. Turn it on under Knowledge, or choose another.",
            )
        return row

    async def document_parser_service(
        self,
        organization_id: UUID | None,
        service_id: UUID,
        *,
        provider: str | None = None,
        name_field: bool = True,
        field: str = "parser_connection_id",
    ) -> ServiceConnection:
        """The document parser connection a collection or a chat names, if it may use it.

        With `name_field` false the refusal is plain, because the caller (an upload,
        a worker) never sent the field and a field error would mark a control it
        does not have. `provider` None accepts any document parser.
        """

        def refuse(message: str) -> BadRequestError:
            if name_field:
                return refused_field(field, message)
            return BadRequestError(message=message, details={field: service_id})

        row = await service_connection_repo.get_visible(
            self.db, service_id, organization_id=organization_id
        )
        if row is None:
            raise refuse("That service connection is not one this may name.")
        if row.kind != ServiceConnectionKind.DOCUMENT_PARSER.value:
            raise refuse(f"'{row.name}' is not a document parser.")
        if provider is not None and row.provider != provider:
            raise refuse(
                f"'{row.name}' is a {PARSER_LABELS.get(row.provider, row.provider)}, not a "
                f"{PARSER_LABELS.get(provider, provider)}."
            )
        if not row.is_active:
            raise refuse(
                f"'{row.name}' is turned off. Turn it on under Knowledge, or choose another."
            )
        return row
