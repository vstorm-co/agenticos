"""RAG Data Models.

Structures used to interface with the RAG feature."""

import uuid
from enum import StrEnum
from typing import Any, Literal, NewType

from pydantic import BaseModel, Field, computed_field, model_validator

from app.db.vector_tables import VectorWriterKind
from app.services.rag._blocks import PageDialect, Span

# The parser-created `Document.id` stamped on every chunk as `parent_doc_id`,
# distinct from the relational `RAGDocument.id` UUID (which records it separately
# as `RAGDocument.vector_document_id`, a `String(255)`). Filters and the scope's
# authorized-document set both carry *vector* document ids; a trusted relational
# id must be translated to its `vector_document_id` before it reaches the store,
# or the predicate matches nothing. The newtype keeps the two namespaces from
# being compared by accident (FA-039, design R6).
VectorDocumentId = NewType("VectorDocumentId", str)


class DocumentImage(BaseModel):
    """An image extracted from a document page."""

    image_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    page_num: int = 0
    image_bytes: bytes = b""
    description: str = ""
    mime_type: str = "image/png"
    kind: Literal["picture"] = "picture"
    sha256: str = ""
    bbox: tuple[float, float, float, float] | None = Field(
        default=None,
        description=(
            "Where the picture is drawn, in points from the top left of the page the parser "
            "measured (PyMuPDF: unrotated; LiteParse: as displayed, rotation applied), the same "
            "space as the page's `page_size`; None when the parser does not report placements."
        ),
    )
    alt_text: str | None = Field(
        default=None,
        description=(
            "The alternative text the document's author gave the picture (a tagged PDF's "
            "`Figure`), handed to the describer as a hint; None when it has none."
        ),
    )
    link: str | None = Field(
        default=None,
        description=(
            "The web address the picture links to (a full-size file, the page it shows), "
            "written beside its description; None when it links nowhere."
        ),
    )


SkipReason = Literal["grouped", "duplicate", "clipped", "hidden", "folded", "unreadable"]
"""Why a picture a page draws is not described on its own.

`grouped`: rendered with the pictures it overlaps, as one; `duplicate`: the same
picture placed again at the same place; `clipped`: nothing of it is visible;
`hidden`: a later opaque picture covers it; `folded`: shown inside another
picture's render; `unreadable`: its stored bytes could not be read.
"""


class SkippedPicture(BaseModel):
    """A picture a page draws that is not described on its own, and why."""

    bbox: tuple[float, float, float, float] | None = Field(
        default=None,
        description="Where it shows, in the space of `DocumentImage.bbox`; None when nothing shows.",
    )
    reason: SkipReason
    refers_to: str | None = Field(
        default=None,
        description="The `image_id` of the picture that describes it (the group, the one over it).",
    )


class DocumentPage(BaseModel):
    """Content of document's page."""

    page_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    page_num: int
    content: str
    parent_doc_id: str | None = None
    images: list[DocumentImage] = Field(default_factory=list)
    page_size: tuple[float, float] | None = Field(
        default=None,
        description="Width and height in points of the page as the parser measured it; None when not reported.",
    )
    rotation: int = Field(
        default=0,
        exclude=True,
        description=(
            "The quarter turns, in degrees clockwise, the page is displayed with when "
            "`page_size` and its pictures' boxes are measured before them."
        ),
    )
    missing_pictures: int = Field(
        default=0,
        ge=0,
        exclude=True,
        description="Pictures the page names that the parser could not extract; counted as failed.",
    )
    ocr_failed: bool = Field(default=False, exclude=True)
    scan_deferred: bool = Field(
        default=False,
        exclude=True,
        description="A scan the model reads when indexed, left unread by a preview parse.",
    )
    skipped_pictures: list[SkippedPicture] = Field(
        default_factory=list,
        exclude=True,
        description="Pictures the page draws that are not described on their own, for the preview.",
    )
    picture_spans: list[Span] = Field(
        default_factory=list,
        exclude=True,
        description="Where the picture tokens, later their lines, sit in `content`, as offsets.",
    )
    dialect: PageDialect = Field(
        default="markdown",
        description=(
            "The syntax the parser wrote `content` in: `markdown` when it emits markdown, "
            "`text` when the page is plain text with no structure marks."
        ),
    )


class DocumentPageChunk(DocumentPage):
    """Content of chunked document's page."""

    chunk_content: str
    chunk_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    chunk_num: int = 0
    image_count: int | None = Field(
        default=None,
        ge=0,
        description="Image count on the source page; None derives it from legacy inline images.",
    )


class DocumentMetadata(BaseModel):
    """Metadata of a document.

    The FA-039 filter dimensions are typed fields rather than free-form
    `additional_info`, so `PgVectorStore._build_chunk_metadata` (which already
    dumps `model_dump()` onto every chunk) writes them per chunk with no change
    to the write path. They are all optional so existing stored JSONB stays
    readable (missing keys take the default).

    - `organization_id` is **security-bearing**: it is the tenant conjunct the
      store ANDs into every retrieval query, and it is written only from trusted
      worker context (never from an uploader form or model input).
    - `source`, `document_type`, `organizational_unit`, `doc_date` are business
      metadata; `document_type` is the stored filetype/extension (FA-039 P1;
      a richer semantic `document_category` is deferred), `doc_date` is a pure
      calendar date normalized to ISO `YYYY-MM-DD` at ingestion.
    """

    filename: str
    filesize: int
    filetype: str
    source_path: str = ""  # original path: local path, s3://bucket/key, gdrive://file_id
    content_hash: str = ""  # SHA256 hash for deduplication
    source_revision: str = ""  # a synced source's own revision of the file, when it has one
    organization_id: str | None = None
    # Trusted worker correlation, excluded from public chunk metadata.
    rag_document_id: uuid.UUID | None = Field(default=None, exclude=True)
    ingestion_attempt: int | None = Field(default=None, exclude=True)
    writer_kind: VectorWriterKind = Field(default=VectorWriterKind.DOCUMENT, exclude=True)
    source: str | None = None
    document_type: str | None = None
    organizational_unit: str | None = None
    doc_date: str | None = None  # ISO YYYY-MM-DD
    additional_info: dict[str, Any] | None = None


class PictureOutcome(BaseModel):
    """How many pictures of a document were given to the describer, and how many of those failed."""

    failed: int = 0
    total: int = 0


class PictureFate(StrEnum):
    """What became of one picture a parser found."""

    DESCRIBED = "described"
    FAILED = "failed"
    TOO_SMALL = "too_small"
    TOO_LARGE = "too_large"
    """Drawn over more of its page than the collection describes: a background or a scan."""
    PENDING = "pending"
    """Found by a preview parse, which sends nothing to the model: read when indexed."""
    SKIPPED = "skipped"
    """Not described on its own: `PictureRecord.reason` says why."""


DESCRIPTION_MAX_CHARS = 4000
"""The longest picture description kept: what the built-in prompt asks the model to
stay within, and what a preview shows. The indexed text takes the collection's
chunk size of it."""


class PictureRecord(BaseModel):
    """One picture a parse found: where it is drawn and what the model said about it.

    Kept for the upload preview, which shows each picture beside the page it came
    from. `bbox` and `page_size` share the parser's coordinate space and are None
    when the parser does not report placements.
    """

    page_num: int
    fate: PictureFate
    bbox: tuple[float, float, float, float] | None = None
    page_size: tuple[float, float] | None = None
    description: str = Field(default="", max_length=DESCRIPTION_MAX_CHARS)
    scan: bool = Field(
        default=False,
        description="The whole page, a scan with no text layer, rather than a picture on it.",
    )
    reason: SkipReason | None = Field(default=None, description="Why a `skipped` picture is.")
    refers_to: int | None = Field(
        default=None,
        description=(
            "For a `skipped` picture, the picture that describes it, by its place (from 1) "
            "in the document's list of pictures."
        ),
    )


class PictureFailures(BaseModel):
    """Pictures of a document the description model could not describe."""

    failed: int
    total: int


class IngestionWarnings(BaseModel):
    """What went wrong without failing the document, kept on its tracking row.

    Only controlled counts, never provider text: the row is read by everyone who
    can see the knowledge base.
    """

    image_description: PictureFailures | None = None


class Document(BaseModel):
    """A Document object that describes an ingested file."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    pages: list[DocumentPage]
    chunked_pages: list[DocumentPageChunk] | None = None
    metadata: DocumentMetadata
    picture_outcome: PictureOutcome | None = Field(
        default=None,
        exclude=True,
        description="Pictures whose description failed, of all described; None when none were attempted.",
    )
    pictures: list[PictureRecord] = Field(
        default_factory=list,
        exclude=True,
        description="Every picture the parser found, described or not, in page order.",
    )

    def ingestion_warnings(self) -> IngestionWarnings | None:
        outcome = self.picture_outcome
        if outcome is None or not outcome.failed:
            return None
        return IngestionWarnings(
            image_description=PictureFailures(failed=outcome.failed, total=outcome.total)
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def num_pages(self) -> int:
        return len(self.pages)

    @model_validator(mode="after")
    def connect_pages(self) -> Document:
        for page in self.pages:
            page.parent_doc_id = self.id
        return self


class DocumentChunk(BaseModel):
    """A stored chunk read back from a vector store, as it was indexed."""

    content: str
    page_num: int = 0
    chunk_num: int = 0


class StoredChunk(BaseModel):
    """A chunk as indexed - its text and the vector it was stored with - for a test."""

    content: str
    embedding: list[float]
    embedding_text: int | None = None
    """The rules it was embedded under (`metadata.embedding_text`); `None` before them."""


class ParentContextMode(StrEnum):
    """How much surrounding context a retrieved chunk is returned with.

    Small-to-big retrieval: matching and ranking always run on the precise small
    chunks; this only decides what is *returned* to the model alongside a match.

    - `OFF` returns the matched chunk exactly as it was indexed - the default,
      and byte-for-byte the pre-#1651 behaviour.
    - `WINDOW` returns the matched chunk plus its immediate neighbours in the
      same document (by `page_num`/`chunk_num` order).
    - `PARENT` returns the whole parent document's chunks in order.

    Both expansions are assembled on the return path only, bounded in size, and
    confined to the caller's own retrieval scope (they pull siblings of an
    already-matched `parent_doc_id`, which carries the same tenant tag).
    """

    OFF = "off"
    WINDOW = "window"
    PARENT = "parent"


class SearchResult(BaseModel):
    """A schema of vector store query output.

    `content` and `score` are always the matched small chunk's, so ranking and
    citation are unaffected by any parent-context expansion. `expanded_content`
    is the larger surrounding passage assembled on the return path when a
    `ParentContextMode` other than `OFF` is in effect, and stays `None`
    otherwise - so a formatter that prefers it falls back to `content` for an
    unexpanded result.

    `score` is what ranks the result, and after hybrid search or query-variant
    fusion it is a reciprocal-rank value that says nothing about how close the
    match was. `similarity` keeps the chunk's cosine similarity to the query
    through fusion, so "nothing relevant was found" can still be judged.
    """

    content: str
    score: float
    similarity: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    parent_doc_id: str | None = None
    expanded_content: str | None = None
    overlay_token: uuid.UUID | None = Field(default=None, exclude=True)


class IngestionStatus(StrEnum):
    """A collection of available ingestion statuses."""

    NEW = "new"
    PROCESSING = "processing"
    ADDING = "adding"
    DONE = "done"
    ERROR = "error"


class IngestionResult(BaseModel):
    """A schema to handle document ingestion results.

    `chunk_count` is how many vectors the store now holds for this document. It
    is carried here because the caller records it on the `rag_documents` row and
    has no other way to learn it: it had no field to read, so every call site
    took `complete_ingestion`'s default and every document ever ingested claimed
    zero chunks (#147).

    `replaced_document_id` is the vector document a `replace=True` ingest
    deleted to make room for this one, and is carried for the same reason: the
    tracking row that pointed at it is now stale, and the caller cannot work out
    which row that was. Left unretired, its `chunk_count` keeps being summed
    into the collection's total, so a nightly sync reports a collection growing
    by its own size every night while the vector store holds one copy.

    `refused` marks an `ERROR` the ingester chose rather than one it hit: the
    collection or its knowledge base was removed while the file was parsed, so
    nothing was written. Trying again cannot succeed, so the worker ends the job
    instead of handing it to a retry (#2561).

    `model_unusable` names the cause of one such refusal: the model that describes
    pictures cannot be used at all, so a sync that meets it stops instead of
    meeting it again on every later file.

    `warnings` is what went wrong in a document that still indexed.
    """

    status: IngestionStatus = IngestionStatus.NEW
    message: str | None = None
    error_message: str | None = None
    document_id: str | None = None
    chunk_count: int = 0
    replaced_document_id: str | None = None
    refused: bool = False
    model_unusable: bool = False
    warnings: IngestionWarnings | None = None


class CollectionInfo(BaseModel):
    """Collection of information about given collection."""

    name: str
    total_vectors: int
    dim: int


class DocumentInfo(BaseModel):
    """Information about a document stored in a collection."""

    document_id: str
    filename: str | None = None
    filesize: int | None = None
    filetype: str | None = None
    chunk_count: int = 0
    additional_info: dict[str, Any] | None = None
