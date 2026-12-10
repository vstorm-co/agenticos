"""RAG configuration."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class DocumentExtensions(StrEnum):
    """Extensions supported by the RAG ingestion pipeline."""

    PDF = ".pdf"
    DOCX = ".docx"
    MD = ".md"
    TXT = ".txt"


# Extensions read by the built-in text reader, whichever parser is configured:
# `TextDocumentParser` handles these and the parser choice never enters into it.
TEXT_FORMATS: set[str] = {".txt", ".md"}

# Everything a built-in reader can take, so every parser accepts it: the text
# formats always, and `.docx` when the chosen parser does not claim it -
# `DocxDocumentParser` reads it then, tables as markdown. A parser that claims
# `.docx` (LiteParse, LlamaParse, Docling) reads it itself.
NATIVE_FORMATS: set[str] = TEXT_FORMATS | {".docx"}

# Extensions each parser is routed for, *in addition* to the native ones.
#
# These sets are a promise, not a wish list: `/rag/supported-formats`
# advertises them, `RAGDocumentService.upload` accepts on them, and
# `DocumentProcessor.process_file` has to be able to route every one. They
# used to be aspirational - LiteParse claimed `.xlsx`/`.pptx`/images and
# LlamaParse claimed thirty formats down to `.mp3`, while `process_file`
# routed four extensions and raised `ValueError` on everything else. Nothing
# refused the upload: the file was stored, a document row was created and the
# ingestion task was dispatched, so the failure surfaced in a worker minutes
# later as a document stuck at "processing" with no explanation on screen.
#
# `tests/services/test_supported_formats.py` pins each set against what the
# pipeline actually routes, so widening one here without teaching the parser
# fails the suite rather than the user's upload.
# Not `.docx`: a free PyMuPDF lays a Word table out as a column of loose cells,
# so the built-in reader takes `.docx` under PyMuPDF (see `DocxDocumentParser`).
PYMUPDF_PDF_FORMATS: set[str] = {".pdf"}

# LiteParse reads PDFs directly through PDFium and converts everything else to
# PDF first. The two conversion paths differ in what they need installed, which
# is the only reason they are separate constants: images are converted by the
# Rust core itself (`crates/liteparse/src/conversion.rs`, native since v2.8.0),
# while office documents are converted by shelling out to LibreOffice, so those
# formats are readable only where LibreOffice is on PATH.
#
# `LiteParseParser.libreoffice_available()` is what answers that at runtime;
# advertising the union and probing is better than advertising the intersection,
# because the intersection would hide `.docx` support from every deployment that
# does have LibreOffice.
LITEPARSE_IMAGE_FORMATS: set[str] = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".tiff",
    ".tif",
    ".webp",
    ".svg",
}

# Mirrors OFFICE_EXTENSIONS + PRESENTATION_EXTENSIONS, then SPREADSHEET_EXTENSIONS,
# in liteparse's `conversion.rs`. Kept in that order so the two can be diffed.
# Split in two because the first set is paginated when a PDF parser reads it
# and the second is not, which is what a citation's page rests on (#2489).
LITEPARSE_PAGED_OFFICE_FORMATS: set[str] = {
    ".doc",
    ".docx",
    ".docm",
    ".dot",
    ".dotm",
    ".dotx",
    ".odt",
    ".ott",
    ".rtf",
    ".pages",
    ".ppt",
    ".pptx",
    ".pptm",
    ".pot",
    ".potm",
    ".potx",
    ".odp",
    ".otp",
    ".key",
}

LITEPARSE_SPREADSHEET_FORMATS: set[str] = {
    ".xls",
    ".xlsx",
    ".xlsm",
    ".xlsb",
    ".ods",
    ".ots",
    ".csv",
    ".tsv",
    ".numbers",
}

LITEPARSE_OFFICE_FORMATS: set[str] = LITEPARSE_PAGED_OFFICE_FORMATS | LITEPARSE_SPREADSHEET_FORMATS

LITEPARSE_PDF_FORMATS: set[str] = {".pdf"} | LITEPARSE_IMAGE_FORMATS | LITEPARSE_OFFICE_FORMATS

# LlamaParse uploads the file and lets the cloud service identify it, so the
# extension list is a genuine capability rather than local routing. It stays
# narrower than the ~130 formats LlamaParse markets: this is the set the
# integration is wired and tested for.
LLAMAPARSE_PDF_FORMATS: set[str] = {
    ".pdf",
    ".doc",
    ".docx",
    ".pptx",
    ".ppt",
    ".rtf",
    ".epub",
    ".jpg",
    ".jpeg",
    ".png",
    ".html",
    ".htm",
    ".xlsx",
    ".xls",
    ".csv",
}

# Docling Serve converts these. The extensions are the ones its documented
# input formats cover that this pipeline stores; `.md` and `.txt` stay with the
# built-in reader.
DOCLING_PDF_FORMATS: set[str] = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".bmp",
    ".webp",
    ".docx",
    ".pptx",
    ".xlsx",
    ".html",
    ".htm",
    ".csv",
}

# A vision model reads what can be drawn as pages: a PDF, a picture, and an office
# document LibreOffice turns into a PDF first. A spreadsheet has no pages to draw.
VISION_IMAGE_FORMATS: set[str] = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VISION_PDF_FORMATS: set[str] = {".pdf"} | VISION_IMAGE_FORMATS | LITEPARSE_PAGED_OFFICE_FORMATS

# What a server answering the Markdown contract is sent. Which of these it actually
# reads is its own answer: one it does not take is refused by the server.
MARKDOWN_HTTP_PDF_FORMATS: set[str] = (
    DOCLING_PDF_FORMATS | LITEPARSE_PAGED_OFFICE_FORMATS | {".xls", ".ods", ".gif", ".epub"}
)

PYMUPDF_FORMATS: set[str] = NATIVE_FORMATS | PYMUPDF_PDF_FORMATS
LITEPARSE_FORMATS: set[str] = NATIVE_FORMATS | LITEPARSE_PDF_FORMATS
LLAMAPARSE_FORMATS: set[str] = NATIVE_FORMATS | LLAMAPARSE_PDF_FORMATS
DOCLING_FORMATS: set[str] = NATIVE_FORMATS | DOCLING_PDF_FORMATS
VISION_FORMATS: set[str] = NATIVE_FORMATS | VISION_PDF_FORMATS
MARKDOWN_HTTP_FORMATS: set[str] = NATIVE_FORMATS | MARKDOWN_HTTP_PDF_FORMATS

PARSER_FORMATS: dict[str, set[str]] = {
    "pymupdf": PYMUPDF_FORMATS,
    "liteparse": LITEPARSE_FORMATS,
    "llamaparse": LLAMAPARSE_FORMATS,
    "docling": DOCLING_FORMATS,
    "openai_vision": VISION_FORMATS,
    "markdown_http": MARKDOWN_HTTP_FORMATS,
}


def get_supported_formats(parser_name: str = "pymupdf") -> set[str]:
    """The formats a parser is routed for; an unknown name is an error, never PyMuPDF's set.

    Raises:
        KeyError: If `parser_name` names no parser.
    """
    return PARSER_FORMATS[parser_name]


EMBEDDING_DIMENSIONS: dict[str, int] = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    "voyage-3": 1024,
    "voyage-3-lite": 512,
    "voyage-code-3": 1024,
    "gemini-embedding-exp-03-07": 3072,
    # Namespaced, as OpenRouter lists them. The first three are the embedding
    # models its EU endpoint serves; each answers at its default width, since no
    # request here asks for another.
    "mistralai/mistral-embed-2312": 1024,
    "mistralai/codestral-embed-2505": 1536,
    "google/gemini-embedding-2": 3072,
    "google/gemini-embedding-001": 3072,
    "amazon.titan-embed-text-v2:0": 1024,
    "amazon.titan-embed-text-v1": 1536,
    "cohere.embed-multilingual-v3": 1024,
    "cohere.embed-english-v3": 1024,
    "eu.cohere.embed-v4:0": 1536,
    "us.cohere.embed-v4:0": 1536,
    "cohere.embed-v4:0": 1536,
    "global.cohere.embed-v4:0": 1536,
    "amazon.titan-embed-image-v1": 1024,
    "amazon.nova-2-multimodal-embeddings-v1:0": 3072,
    "twelvelabs.marengo-embed-3-0-v1:0": 512,
    "eu.twelvelabs.marengo-embed-3-0-v1:0": 512,
    "us.twelvelabs.marengo-embed-3-0-v1:0": 512,
    "eu.twelvelabs.marengo-embed-2-7-v1:0": 1024,
    "us.twelvelabs.marengo-embed-2-7-v1:0": 1024,
    "mistral-embed": 1024,
    "codestral-embed": 1536,
    "all-MiniLM-L6-v2": 384,
    "all-mpnet-base-v2": 768,
    "bge-small-en-v1.5": 384,
    "bge-base-en-v1.5": 768,
    "bge-large-en-v1.5": 1024,
    # Served by Ollama's OpenAI-compatible `/v1/embeddings`; the widths are the
    # models' own and `tests/test_embedding_providers.py` holds the catalog to them.
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "bge-m3": 1024,
    "snowflake-arctic-embed": 1024,
    "all-minilm": 384,
}


class EmbeddingsConfig(BaseModel):
    """Embeddings configuration. Dimension is auto-derived from model name."""

    model: str = "text-embedding-3-large"
    dim: int = 3072

    @model_validator(mode="after")
    def set_dim_from_model(self) -> EmbeddingsConfig:
        if self.model in EMBEDDING_DIMENSIONS:
            self.dim = EMBEDDING_DIMENSIONS[self.model]
        return self


class DocumentParser(BaseModel):
    """Document parsing settings (non-PDF files)."""

    method: str = "python_native"


class PdfParser(BaseModel):
    """PDF parsing settings."""

    method: str = "pymupdf"  # pymupdf, llamaparse, liteparse, docling, openai_vision, markdown_http
    api_key: str = ""
    tier: str = "agentic"
    # LiteParse-specific. ocr_server_url=None falls back to bundled Tesseract.
    # Set to e.g. "http://easyocr:8000" to use an external OCR microservice.
    liteparse_ocr_server_url: str | None = None
    # Tesseract language codes are three letters: "eng", not "en".
    liteparse_ocr_language: str = "eng"
    liteparse_timeout_seconds: float = 600.0
    liteparse_auto_ocr: bool = True
    pymupdf_output_format: str = "markdown"
    pymupdf_remove_headers_footers: bool = True
    liteparse_output_format: str = "markdown"
    liteparse_remove_headers_footers: bool = True
    liteparse_dpi: float = 150.0
    liteparse_max_pages: int = 1000
    # The document parser connection Docling, the vision parser and the Markdown
    # parser send documents to, resolved: its address, key and (for a vision
    # connection) model. Their page limit, deadline and drawing resolution are the
    # `liteparse_*` values above; renaming them would touch every stored caller for
    # no gain.
    parser_connection_id: UUID | None = None
    parser_base_url: str | None = None
    parser_api_key: str = Field(default="", repr=False)
    parser_model: str | None = None
    vision_prompt: str | None = None
    docling_ocr_languages: list[str] = Field(default_factory=list)
    docling_ocr_preset: str = "auto"
    docling_table_mode: str = "accurate"


# The collection a caller gets when they name none: the `--collection` default on
# every `rag-*` command, and the one the search and sync request bodies fall back to.
#
# It was `documents`, which is the tracking table's own name once the store prefixes
# it - so the documented first-run ingest, `rag-ingest ./docs/guide.pdf` with no
# `--collection`, aimed the quickstart at `rag_documents` and failed creating an
# index on a column that table does not have (#345). A name is now refused when the
# models declare its table, and a default that is refused is not a default, so this
# moved rather than the refusal being softened. `RAGSettings` carried a
# `collection_name` field spelling the same value once more; nothing read it, so it
# is gone rather than moved here.
#
# `tests/test_reserved_collection_names.py` asserts this never names a model table
# again, which is the only guard that survives somebody editing the line.
DEFAULT_COLLECTION_NAME = "default"


class RAGSettings(BaseModel):
    """RAG pipeline configuration."""

    allowed_extensions: list[DocumentExtensions] = Field(
        default_factory=lambda: list(DocumentExtensions)
    )

    chunk_size: int = 2500
    chunk_overlap: int = 200
    chunking_strategy: str = "recursive"
    enable_hybrid_search: bool = False
    enable_ocr: bool = False

    # HNSW filtered-ANN recall mitigation (FA-039). The tenant conjunct is now
    # mandatory on every search and, on a shared physical table where one org is
    # a fraction of the rows, is a highly selective filter - a plain HNSW scan
    # walks the graph within `ef_search` and can return fewer than `k` in-scope
    # rows even when more exist deeper. Iterative index scan keeps the scan
    # expanding past `ef_search` until it has `k` rows that pass the filter,
    # bounded by `max_scan_tuples`; the raised `ef_search` is the fallback.
    #
    # `iterative_scan` and `max_scan_tuples` require pgvector >= 0.8.0. On an
    # older image set `hnsw_iterative_scan = false`: the store then tunes only
    # `ef_search` (available on every pgvector), a stopgap that does not claim
    # the same recall. The store applies these per search transaction, so
    # unfiltered paths and other statements are unaffected.
    hnsw_iterative_scan: bool = True
    hnsw_max_scan_tuples: int = 20000
    hnsw_ef_search: int = 100

    embeddings_config: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)

    document_parser: DocumentParser = Field(default_factory=DocumentParser)
    pdf_parser: PdfParser = Field(default_factory=PdfParser)
    enable_image_description: bool = True
    min_image_area_percent: float = Field(default=0.5, ge=0.0, le=100.0)
    max_image_area_percent: float = Field(default=90.0, ge=0.0, le=100.0)
    image_description_model: str = ""
    gdrive_ingestion: bool = True
