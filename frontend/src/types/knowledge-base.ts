import type { AgentUsage } from "./agents";
import type { StorableSecretKind } from "./secrets";

export type KBScope = "personal" | "org" | "app";

/**
 * Which parser reads the PDFs put into a collection.
 *
 * Every format the chosen parser reads goes through it; only txt and md are always
 * read by the built-in text reader.
 */
export type PdfParser =
  "pymupdf" | "llamaparse" | "liteparse" | "docling" | "openai_vision" | "markdown_http";

/** The parsers that convert through a `document_parser` service connection. */
export type ConnectedPdfParser = "docling" | "openai_vision" | "markdown_http";

/** How closely Docling reconstructs tables: `fast` is quicker, `accurate` more faithful. */
export type DoclingTableMode = "fast" | "accurate";

/** LlamaParse's own quality/price ladder. Ignored by the other parsers. */
export type LlamaParseTier = "fast" | "cost_effective" | "agentic" | "agentic_plus";

/**
 * What LiteParse renders a page as. Ignored by the other parsers.
 *
 * `markdown` reconstructs headings, tables and lists from the spatial layout,
 * which is what the `markdown` chunking strategy splits on. `text` keeps the
 * grid, where a table stays aligned but carries no structure.
 */
export type LiteParseOutputFormat = "markdown" | "text";

/**
 * What PyMuPDF renders a page as. Ignored by the other parsers.
 *
 * `markdown` keeps tables and escapes text that could be misread as formatting;
 * `text` is the plain text earlier versions produced.
 */
export type PyMuPDFOutputFormat = "markdown" | "text";

/** How a parsed document is cut into the pieces that get embedded. */
export type ChunkingStrategy = "recursive" | "markdown" | "structured" | "fixed";

/** Pydantic AI's reasoning ladder. A level a provider lacks maps to its closest. */
export type ThinkingEffort = "minimal" | "low" | "medium" | "high" | "xhigh";

/**
 * The model that turns pictures inside a document into searchable text.
 *
 * `temperature` and `thinking` are `null` when nothing was chosen, and that is
 * not a synonym for a value: an unset parameter is never sent, and reasoning
 * models reject `temperature` however it is spelled.
 */
export interface ImageDescriptionConfig {
  /** `null` uses the organization's default model profile. */
  model_profile_id: string | null;
  prompt: string;
  temperature: number | null;
  thinking: ThinkingEffort | null;
  /**
   * Pictures covering less than this share of the page (0-100) are not described.
   * LlamaParse reports no pictures to describe, so it has no use for it.
   */
  min_image_area_percent: number;
  /** Pictures covering more than this share of the page (0-100) are not described: backgrounds, scans. */
  max_image_area_percent: number;
}

/**
 * How the documents put into one collection are parsed, chunked and described.
 *
 * Every field is required on the wire - the API answers a complete object and
 * both create and update replace it wholesale. The per-upload departure from it
 * is `IngestionOverride`, where every field is optional.
 */
export interface IngestionConfig {
  pdf_parser: PdfParser;
  ocr: boolean;
  llamaparse_tier: LlamaParseTier;
  /**
   * The org vault key LlamaParse is billed to. There is no deployment key: a
   * collection parsing with LlamaParse is refused until it names one.
   */
  llamaparse_secret_id?: string | null;
  /**
   * The OCR server LiteParse sends pages to - a service connection of kind `ocr`.
   * Null runs the Tesseract bundled with the worker.
   */
  ocr_endpoint_id?: string | null;
  /**
   * The server this collection converts through - a service connection of kind
   * `document_parser` whose style is the parser: Docling Serve, a vision model or
   * a Markdown server. Required while the parser is one of those; collection-level
   * only, like the OCR server, so an upload cannot change it.
   */
  parser_connection_id?: string | null;
  /** What the vision model is asked for each page. Null uses the built-in prompt. */
  vision_prompt?: string | null;
  /** Two-letter ISO 639-1 codes Docling's OCR reads, at most eight. Empty uses the engine's default. */
  docling_ocr_languages: string[];
  /** Docling's OCR engine preset: `auto`, `easyocr`, `rapidocr`, `tesseract`... */
  docling_ocr_preset: string;
  docling_table_mode: DoclingTableMode;
  /**
   * Whether LiteParse decides per document if OCR is worth running.
   *
   * Only consulted when `ocr` is on. OCR dominates the cost of a parse and most
   * documents are born digital, so leaving this on is the difference between
   * OCRing every page and OCRing the scans.
   */
  auto_ocr: boolean;
  /** Tesseract code - three letters, `+`-joined for several ("eng+pol"). */
  ocr_language: string;
  liteparse_output_format: LiteParseOutputFormat;
  liteparse_remove_headers_footers: boolean;
  pymupdf_output_format: PyMuPDFOutputFormat;
  /** Whether PyMuPDF drops running headers and footers, page numbers ignored when matching. */
  pymupdf_remove_headers_footers: boolean;
  liteparse_dpi: number;
  /** Pages a parser reads before it stops - what actually bounds the cost. */
  max_pages: number;
  parse_timeout_seconds: number;
  chunk_size: number;
  chunk_overlap: number;
  chunking_strategy: ChunkingStrategy;
  describe_images: boolean;
  image_description: ImageDescriptionConfig;
}

/**
 * One upload's departures from its collection's configuration.
 *
 * Sent as a JSON string in the multipart field `ingestion`, which is why it has
 * no schema of its own on the wire and is spelled as a partial here. An omitted
 * key inherits the collection's setting; a present one applies to this document
 * and is recorded on it.
 */
export type IngestionOverride = Partial<Omit<IngestionConfig, "image_description">> & {
  image_description?: Partial<ImageDescriptionConfig>;
};

export interface KnowledgeBaseDetail extends KnowledgeBase {
  /** Effective access returned by single-base reads and mutations. */
  can_edit: boolean;
}

export interface KnowledgeBase {
  gap_drafter_agent_id?: string | null;
  gap_classifier_agent_id?: string | null;
  id: string;
  organization_id: string | null;
  owner_user_id: string | null;
  name: string;
  description: string | null;
  scope: KBScope;
  collection_name: string;
  is_default: boolean;
  /** Whether files can be versions of one document here. */
  editions_enabled: boolean;
  ingestion_config: IngestionConfig;
  /**
   * What this collection's vectors were built with, recorded once at creation.
   *
   * Read-only, and not an oversight: the store writes `embedding vector(N)` when
   * the collection is made, and two models of equal width write into different
   * spaces that search would go on comparing. It is on no create or update
   * schema, and sending it is silently ignored - so it is stated as fact here,
   * never offered as a control.
   */
  embedding_model: string;
  embedding_dim: number;
  /**
   * Whose endpoint serves that model - a provider id from
   * `GET /rag/embedding-models`.
   *
   * Editable, unlike the model above, and the difference is the point: the same
   * model at the same width produces vectors in the same space wherever it is
   * served from, so moving a collection to another provider (a rotated key, an
   * organization's own account) leaves everything already indexed valid, while
   * moving it to another *model* would not.
   */
  embedding_provider: string;
  embedding_secret_id: string | null;
  /**
   * The connection a keyless or custom provider is reached at - a service
   * connection of kind `embedding`. Null for a keyed catalog provider, whose
   * address is the vendor's.
   */
  embedding_endpoint_id: string | null;
  embedding_base_url?: string | null;
  created_at: string;
  updated_at: string | null;
  /**
   * What the collection holds. Answered by the listing only.
   *
   * Derived per request from the tracked-documents table, so the single-row
   * responses - create, read, update - leave all three at zero rather than
   * counting to restate what the caller just did. Read them off the list.
   *
   * `document_count` includes documents still parsing and documents that failed;
   * `indexed_count` is how many finished. The two disagreeing is the only place
   * a half-broken collection shows up in a listing.
   */
  document_count: number;
  indexed_count: number;
  /** Files that could not be read and wait to be tried again. */
  failed_count?: number;
  chunk_count: number;
  /** The kinds of file among its documents, such as `pdf`, in alphabetical order. */
  file_types?: string[];
  /** `org` is everyone; `private` is its owner and whoever it is shared with. */
  visibility?: string;
  /**
   * The agents whose draft binds this, among those the caller may see (#2075).
   * Optional because only the listings carry it.
   */
  used_by?: AgentUsage[];
  /** The groups it is shared with, by name (#2072). Only the listings carry it. */
  shared_groups?: string[];
}

export interface KnowledgeBaseList {
  items: KnowledgeBase[];
  total: number;
}

export interface CreateKnowledgeBaseInput {
  name: string;
  description?: string;
  scope: KBScope;
  /** Limit an organization collection to these groups and people (#2072); it is created private. */
  group_ids?: string[];
  user_ids?: string[];
  /**
   * Omit to inherit this deployment's defaults, which is what most collections
   * want. Present, it is taken whole - there is no merging with the defaults.
   */
  ingestion_config?: IngestionConfig;
  /**
   * Frozen at creation: the vector column is created at this model's width.
   * One the chosen provider serves; there is no deployment default.
   */
  embedding_model?: string;
  /** Whose endpoint serves it. Required for a new collection - there is no deployment default. */
  embedding_provider?: string;
  /**
   * The org vault key that pays for embeddings. Required for a personal or
   * organization collection on a keyed provider; there is no deployment-wide
   * key to fall back to.
   */
  embedding_secret_id?: string;
  /** The service connection a keyless or custom provider is reached at. Required for one. */
  embedding_endpoint_id?: string;
  embedding_base_url?: string | null;
  /** From a passing test of exactly these values. Required for a custom provider. */
  probe_token?: string;
}

/**
 * What a collection's embeddings may be re-pointed at after the fact.
 *
 * A null key means "leave the key alone": a collection is never left without
 * one, because there is no deployment-wide key to fall back to.
 */
export interface EmbeddingProviderInput {
  embedding_provider?: string;
  embedding_secret_id?: string;
  embedding_endpoint_id?: string;
  embedding_base_url?: string | null;
  /** Only a custom provider may change the model. */
  embedding_model?: string;
  /** From a passing test of exactly these values. */
  probe_token?: string;
  /** Save without a test; the server audits it. */
  unverified?: boolean;
}

/**
 * A change to a knowledge base, as `PATCH /kb/{id}` takes it: any of its parts,
 * saved together. An embedding change needs `probe_token` or `unverified`.
 */
export interface KnowledgeBaseUpdateInput extends EmbeddingProviderInput {
  name?: string;
  description?: string;
  /** Off, every file is searched and nothing is grouped; the groups are kept. */
  editions_enabled?: boolean;
  ingestion_config?: IngestionConfig;
}

/** One provider a collection can embed through, from `GET /rag/embedding-models`. */
export interface EmbeddingProvider {
  provider: string;
  name: string;
  models: { model: string; dim: number }[];
  /**
   * An endpoint on the deployment's own network that takes no key - an Ollama.
   * The picker asks for no key, and it is the only kind of provider an
   * app-scoped collection may embed through.
   */
  keyless: boolean;
  /**
   * Serves any model its endpoint names - a custom OpenAI-compatible gateway.
   * It lists no models, the model is typed, and the endpoint is a service
   * connection.
   */
  any_model: boolean;
  secret_kind?: StorableSecretKind | null;
}

export interface EmbeddingModels {
  providers: EmbeddingProvider[];
}

/**
 * The models one custom endpoint serves, from `GET /rag/embedding-models/{provider}`.
 *
 * `live` is the endpoint's own listing narrowed to this build's catalog, and may
 * be empty; `curated` is the whole catalog, because the endpoint could not be asked.
 */
export interface EndpointEmbeddingModels {
  provider: string;
  models: EmbeddingProvider["models"];
  source: "live" | "curated";
}

/** A single document tracked in a KB's underlying vector collection. */
export interface KBDocument {
  id: string;
  /** Which document the file is a version of, when it is in a group. */
  edition?: {
    group_id: string;
    document: string;
    label: string;
    /** Which version it is, 1 being the oldest, and how many there are. */
    number: number;
    count: number;
    /** False for an older version, for a duplicate, and for one that is not indexed yet. */
    searched: boolean;
    /** Another file of the same version is searched in its place. */
    duplicate: boolean;
    decided_by: "person" | "pattern";
  } | null;
  collection_name: string;
  filename: string;
  filetype: string | null;
  filesize: number | null;
  /**
   * `rag_documents.status`, as the worker wrote it - `stored`, `processing`, `done` or
   * `error`. Read it through `ragStatus` in `@/lib/rag-status`.
   *
   * Not narrowed to those tokens, because the column is a free `String(20)` and
   * nothing constrains it to them. This used to claim `pending | completed |
   * failed`, three words the backend has never written, and the badge built on
   * that union drew every finished document as its raw token (#356).
   */
  status: string;
  error_message: string | null;
  ingestion_progress?: {
    stage: "waiting" | "parsing" | "reading_pages" | "describing_pictures" | "indexing";
    completed: number | null;
    total: number | null;
    milestone_at: string;
    may_be_stuck: boolean;
  } | null;
  /** Pictures the model could not describe, once ingestion finished; `null` when none failed. */
  ingestion_warnings?: { image_description: { failed: number; total: number } } | null;
  vector_document_id: string | null;
  chunk_count: number;
  has_file: boolean;
  /** A stored parsed snapshot or completed indexed content is available. */
  has_parsed_content: boolean;
  /**
   * A stored original's preview parse: `parsing`, `parsed` or `failed`; `null`
   * when nobody has asked for one. Indexing is a separate step (`status`).
   */
  parse_state?: "parsing" | "parsed" | "failed" | null;
  created_at: string;
  completed_at: string | null;
  /**
   * What actually read this document, rather than what the collection is
   * configured with today.
   *
   * Recorded for the current ingestion attempt. Uploads and retries use the
   * collection's current settings plus pending upload changes, while explicit
   * indexing of an imported original starts an attempt with the destination
   * configuration. Changing settings alone never reparses an existing document.
   * `null` on documents ingested before any of this
   * was recorded.
   */
  parser: string | null;
  image_description_model: string | null;
  embedding_model: string | null;
  /** Whether this one document was uploaded with a departure from the collection. */
  was_overridden: boolean;
  /**
   * Which part of the organization this document was ingested as belonging to,
   * and so what a retrieval can narrow to. `null` for a document ingested
   * before anything wrote the dimension, and for one filed under nothing.
   */
  organizational_unit: string | null;
}

export interface KBDocumentQuery {
  name_contains?: string;
  parser?: PdfParser | "unrecorded";
  status?: "stored" | "processing" | "done" | "error" | "parsing" | "missing_pictures";
  sort_by?: "filename" | "parser" | "status";
  direction?: "asc" | "desc";
  /** Without the files a newer version replaces, only those, or only files in no document. */
  versions?: "current" | "older" | "ungrouped";
}

export interface KBDocumentList {
  items: KBDocument[];
  total: number;
}

/**
 * Whether a KB's documents are still indexing - all of them, not one loaded page.
 *
 * `indexing` while any is queued or being ingested and `complete` once none is;
 * a failed document is terminal and shows in `failed_count` instead (#2486).
 */
export interface KBIngestion {
  indexing_status: "indexing" | "complete";
  processing_count: number;
  parsing_count?: number;
  indexed_count: number;
  failed_count: number;
}

/**
 * One page of a document as the parser left it, chunk by chunk.
 *
 * Chunks arrive separately rather than joined because that is what was actually
 * indexed - adjacent chunks repeat their configured overlap, and a silent join
 * would present the duplication as the parser's mistake.
 */
export interface KBParsedPage {
  page_num: number;
  chunks: string[];
  /**
   * Whether anything on this page is worth embedding. An unreadable scan comes
   * back as an empty fenced code block - not whitespace - so this is the
   * server's answer, not something a `.trim()` on the client can reproduce.
   */
  has_text: boolean;
}

/**
 * A picture a preview parse found, and what became of it.
 *
 * `bbox` is where it is drawn, in points from the top left of a page of
 * `page_size`; both are null when the parser does not report placements.
 */
export interface KBParsedPicture {
  page_num: number;
  /**
   * `pending`: a preview sends nothing to a model; it is read when indexed.
   * `skipped`: not described on its own; `reason` says why.
   */
  fate: "described" | "failed" | "too_small" | "too_large" | "pending" | "skipped";
  bbox: [number, number, number, number] | null;
  page_size: [number, number] | null;
  /** The whole page, a scan with no text layer, rather than a picture on it. */
  scan?: boolean;
  /** What the model said, for a described picture only. */
  description: string;
  /**
   * Why a `skipped` picture is: drawn with the pictures it overlaps as one (`grouped`),
   * the same picture placed again (`duplicate`), cut away (`clipped`), covered by a
   * later picture (`hidden`), shown inside another picture (`folded`), unreadable.
   */
  reason?: SkippedPictureReason | null;
  /** The picture that describes a `skipped` one, by its place (from 1) in the list. */
  refers_to?: number | null;
}

export type SkippedPictureReason =
  "grouped" | "duplicate" | "clipped" | "hidden" | "folded" | "unreadable";

/** How a document parsed: the stored chunks, reconstructed in page order. */
export interface KBParsedContent {
  id: string;
  filename: string;
  parser: string | null;
  chunk_count: number;
  has_text: boolean;
  pages: KBParsedPage[];
  /** Whether the settings it was parsed with send pictures to a model. */
  describes_pictures?: boolean;
  /** The `provider:model` that read its pictures or scans, if one did. */
  image_model?: string | null;
  /** The pictures a preview parse found; empty for an indexed document. */
  pictures?: KBParsedPicture[];
}

/** One page of a PDF original, in points. */
export interface KBDocumentPage {
  page_num: number;
  width: number;
  height: number;
}
