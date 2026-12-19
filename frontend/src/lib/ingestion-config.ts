/**
 * The ingestion contract as the browser needs it: the options that exist, the
 * bounds the API enforces, and the two questions a form has to answer before it
 * sends anything - "is this valid" and "did anybody actually change it".
 *
 * The vocabulary is duplicated from the backend rather than fetched, because
 * there is no endpoint that publishes it: `IngestionConfig` is a field of the
 * KB schemas, not a capability with a `config_schema`. What that costs is one
 * place to update when a parser is added; what it buys is labels that say what
 * a parser is *for*, which a generated form could not.
 */

import { FileCode2, FileText, FileType2, ScanEye, ScanText } from "lucide-react";
import type { ComponentType } from "react";

import { brandMark } from "@/components/icons/brand-icon";

import type { Translate } from "@/lib/agent-step-captions";
import type {
  ChunkingStrategy,
  ConnectedPdfParser,
  DoclingTableMode,
  ImageDescriptionConfig,
  IngestionConfig,
  IngestionOverride,
  LiteParseOutputFormat,
  LlamaParseTier,
  PdfParser,
  PyMuPDFOutputFormat,
  ThinkingEffort,
} from "@/types";

/**
 * What the model is asked about each image when nobody has said otherwise.
 *
 * i18n-exempt: a prompt, not copy. It is a field value posted to the API and stored on
 * the collection, so what matters is the sentence the model was asked - not the locale
 * of whoever last opened the editor.
 */
export const DEFAULT_IMAGE_PROMPT =
  // i18n-exempt: see above.
  [
    "Describe this image for a search index, so that someone who cannot see it learns everything it shows. Describe every detail you can see, and leave nothing out because it looks minor.",
    "1. Say what kind of image it is (photo, chart, table, diagram, schematic, screenshot, map, drawing, logo) and what it shows as a whole.",
    "2. Transcribe all visible text exactly as written, in its original language: titles, labels, legends, axis names and ticks, units, numbers, footnotes, codes, part numbers and the text of screenshots.",
    "3. For a chart or table, give every value you can read with its label and unit, then the trends, highest and lowest values it shows. Write a table row by row as column: value pairs separated by semicolons.",
    "4. For a diagram, schematic or flow, name every element and say how the elements connect: what leads to what, in which direction, and with which label or value.",
    "5. For a photo or drawing, describe the objects, people, setting, positions, colours, quantities and any visible condition or defect.",
    "Write only what is visible. Where something cannot be read, say so instead of guessing. Put the most important information first and keep the rest dense, within 4,000 characters, because a longer description is cut at its end. Start directly with the description, without a preamble or a comment on image quality unless it hides content. Write plain sentences without Markdown, headings or lists: the description is stored as one line of text. Write in the language of the text in the image, or in English when it has none.",
  ].join("\n");

/**
 * The defaults a collection gets when nobody chooses.
 *
 * These *are* the API's defaults now. They used to be only an approximation of
 * them: the API filled a missing object from environment variables an operator
 * could have set differently, so posting these would silently overrule a
 * deployment's own settings. Those variables are gone - how a collection parses
 * is a per-collection choice and the field defaults are the only defaults - so
 * this and the server agree by construction.
 *
 * Still a starting point for an editor somebody deliberately opened rather than
 * something to post on their behalf: what a collection actually got is on the
 * collection, and is what every read-out here is driven from.
 */
export const DEFAULT_INGESTION_CONFIG: IngestionConfig = {
  pdf_parser: "pymupdf",
  ocr: false,
  llamaparse_tier: "agentic",
  llamaparse_secret_id: null,
  ocr_endpoint_id: null,
  parser_connection_id: null,
  vision_prompt: null,
  docling_ocr_languages: [],
  docling_ocr_preset: "auto",
  docling_table_mode: "accurate",
  auto_ocr: true,
  ocr_language: "eng",
  liteparse_output_format: "markdown",
  liteparse_remove_headers_footers: true,
  pymupdf_output_format: "markdown",
  pymupdf_remove_headers_footers: true,
  liteparse_dpi: 150,
  max_pages: 1000,
  parse_timeout_seconds: 600,
  chunk_size: 2500,
  chunk_overlap: 200,
  chunking_strategy: "recursive",
  describe_images: false,
  image_description: {
    model_profile_id: null,
    prompt: DEFAULT_IMAGE_PROMPT,
    temperature: null,
    thinking: null,
    min_image_area_percent: 0.5,
    max_image_area_percent: 90,
  },
};

/**
 * What the form for a new knowledge base starts from: the defaults, with pictures
 * described and scanned pages read by a model.
 *
 * Both on because a base that skips them leaves a diagram's labels and a scan's
 * every word out of the index, and nobody finds out until a search misses. Not
 * the API's defaults: there is no model to read with until somebody picks one,
 * and the form cannot pick for them - no profile says it reads images - so it
 * asks, and a client posting no configuration gets text alone rather than a
 * refusal.
 */
export const NEW_KB_INGESTION_CONFIG: IngestionConfig = {
  ...DEFAULT_INGESTION_CONFIG,
  ocr: true,
  describe_images: true,
};

/** Whether `config` sends something to a model without naming the model. */
export function readingModelUnchosen(config: IngestionConfig): boolean {
  return readsWithModel(config) && config.image_description.model_profile_id === null;
}

/**
 * One option in a menu, as keys under `kb`.
 *
 * Keys rather than words for the usual reason - a module constant cannot call a
 * translator - and *both* fields, including the labels that are product names. Keying
 * half a table of four is what leaves the next reader guessing which half (#446).
 */
interface Choice<T extends string> {
  readonly value: T;
  readonly labelKey: string;
  /** The one sentence that decides whether somebody picks this. */
  readonly hintKey: string;
  /**
   * The mark drawn beside the label, where the choice has one.
   *
   * A component rather than a name, so a brand and a lucide icon can sit in the
   * same table: `brandMark("llamaparse")` builds one from the generated path
   * data, and the two parsers with no public brand take a lucide icon. Only one
   * of the three is a product, and pretending otherwise is how a menu ends up
   * with one logo and two blanks (#940).
   *
   * Optional because most choices here are settings rather than products - an
   * output format has nothing to draw.
   */
  readonly Icon?: ComponentType<{ className?: string }>;
}

export const PDF_PARSERS: readonly Choice<PdfParser>[] = [
  {
    value: "pymupdf",
    labelKey: "parserPymupdf",
    hintKey: "parserPymupdfHint",
    // A library, not a product with a mark. `FileText` says "reads the text
    // that is already in the file", which is what it does.
    Icon: FileText,
  },
  {
    value: "llamaparse",
    labelKey: "parserLlamaparse",
    hintKey: "parserLlamaparseHint",
    // The only one of the three with a brand, generated from LlamaIndex's own
    // mark by `bun run gen:brand-icons` - never a hand-authored path (#156).
    Icon: brandMark("llamaparse"),
  },
  {
    value: "liteparse",
    labelKey: "parserLiteparse",
    hintKey: "parserLiteparseHint",
    // Also no public mark. `ScanText` for the one that looks at the page rather
    // than at the text layer.
    Icon: ScanText,
  },
  {
    value: "docling",
    labelKey: "parserDocling",
    hintKey: "parserDoclingHint",
    // A self-hosted service of the organization's own, with no mark in the brand set.
    Icon: FileType2,
  },
  {
    value: "openai_vision",
    labelKey: "parserVision",
    hintKey: "parserVisionHint",
    // A model that looks at each page rather than at its text layer.
    Icon: ScanEye,
  },
  {
    value: "markdown_http",
    labelKey: "parserMarkdown",
    hintKey: "parserMarkdownHint",
    // Any server answering the documented contract: what comes back is Markdown.
    Icon: FileCode2,
  },
];

/** The parsers that convert through a `document_parser` connection of their own name. */
export const CONNECTED_PARSERS: readonly ConnectedPdfParser[] = [
  "docling",
  "openai_vision",
  "markdown_http",
];

/** Whether a parser sends documents to a connection, which then has to be chosen. */
export function isConnectedParser(parser: PdfParser): parser is ConnectedPdfParser {
  return (CONNECTED_PARSERS as readonly string[]).includes(parser);
}

/** The parsers that stop after a page limit and a timeout: every one but PyMuPDF and LlamaParse. */
function isPageLimited(parser: PdfParser): boolean {
  return parser === "liteparse" || isConnectedParser(parser);
}

export const DOCLING_TABLE_MODES: readonly Choice<DoclingTableMode>[] = [
  { value: "accurate", labelKey: "tableModeAccurate", hintKey: "tableModeAccurateHint" },
  { value: "fast", labelKey: "tableModeFast", hintKey: "tableModeFastHint" },
];

export const LITEPARSE_OUTPUT_FORMATS: readonly Choice<LiteParseOutputFormat>[] = [
  {
    value: "markdown",
    labelKey: "formatMarkdown",
    hintKey: "formatMarkdownHint",
  },
  {
    value: "text",
    labelKey: "formatText",
    hintKey: "formatTextHint",
  },
];

export const PYMUPDF_OUTPUT_FORMATS: readonly Choice<PyMuPDFOutputFormat>[] = [
  {
    value: "markdown",
    labelKey: "pymupdfFormatMarkdown",
    hintKey: "pymupdfFormatMarkdownHint",
  },
  {
    value: "text",
    labelKey: "pymupdfFormatText",
    hintKey: "pymupdfFormatTextHint",
  },
];

export const LLAMAPARSE_TIERS: readonly Choice<LlamaParseTier>[] = [
  { value: "fast", labelKey: "tierFast", hintKey: "tierFastHint" },
  { value: "cost_effective", labelKey: "tierCostEffective", hintKey: "tierCostEffectiveHint" },
  { value: "agentic", labelKey: "tierAgentic", hintKey: "tierAgenticHint" },
  { value: "agentic_plus", labelKey: "tierAgenticPlus", hintKey: "tierAgenticPlusHint" },
];

export const CHUNKING_STRATEGIES: readonly Choice<ChunkingStrategy>[] = [
  {
    value: "recursive",
    labelKey: "chunkingRecursive",
    hintKey: "chunkingRecursiveHint",
  },
  {
    value: "markdown",
    labelKey: "chunkingMarkdown",
    hintKey: "chunkingMarkdownHint",
  },
  {
    value: "structured",
    labelKey: "chunkingStructured",
    hintKey: "chunkingStructuredHint",
  },
  { value: "fixed", labelKey: "chunkingFixed", hintKey: "chunkingFixedHint" },
];

/** In the order the ladder climbs, which is the order they belong in a menu. */
export const THINKING_EFFORTS: readonly ThinkingEffort[] = [
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
];

/**
 * The bounds the API enforces, restated so a form can refuse before a round trip.
 *
 * Kept beside the validator that reads them rather than inlined into markup: a
 * `min` attribute is a hint a keyboard can walk past, and the same numbers have
 * to appear in the message that explains the refusal.
 */
export const INGESTION_LIMITS = {
  chunkSize: { min: 64, max: 8192 },
  chunkOverlap: { min: 0, max: 4096 },
  /** Exclusive at the bottom: the API takes `0 < x <= 3600`. */
  parseTimeoutSeconds: { max: 3600 },
  liteparseDpi: { min: 72, max: 600 },
  maxPages: { min: 1, max: 10000 },
  prompt: { maxLength: 4000 },
  doclingLanguages: { max: 8 },
  temperature: { min: 0, max: 2 },
  minImageAreaPercent: { min: 0, max: 100 },
  maxImageAreaPercent: { min: 0, max: 100 },
} as const;

/**
 * Tesseract language codes, which are three letters and not the two-letter ISO
 * codes used for UI locales - "eng", not "en". Several are joined with `+`.
 *
 * The same expression the API enforces. Worth refusing here rather than on a
 * round trip: "pl" reads as a plausible answer and is the one Tesseract has no
 * pack for, so the parse would succeed and return nothing.
 */
const OCR_LANGUAGE_PATTERN = /^[a-z]{3}(\+[a-z]{3})*$/;

/** Docling's languages are ISO 639-1: two letters, unlike Tesseract's three. */
export const DOCLING_LANGUAGE_PATTERN = /^[a-z]{2}$/;

const DOCLING_PRESET_PATTERN = /^[a-z0-9_-]{1,64}$/;

/**
 * The names `IngestionSettings` shows a refusal under, for `submitFailure`.
 *
 * They are the server's own field names, which is what makes the routing work:
 * a problem reported about `ingestion_config.chunk_size` is matched by its leaf.
 * `ingestion_config` itself is here for the one rule that is about two fields at
 * once - an overlap that does not fit inside a chunk - which the server
 * attributes to the object rather than to either of them.
 *
 * `model_profile_id` is deliberately absent. The server refuses an unusable
 * profile with a message that names the profile and no field at all, so there is
 * nothing to route; it reaches the person as a toast carrying that sentence,
 * and the picker badges a keyless profile before they ever submit.
 */
export const INGESTION_FORM_FIELDS: readonly string[] = [
  "ingestion_config",
  "pdf_parser",
  "llamaparse_secret_id",
  "ocr_endpoint_id",
  "ocr_language",
  "parser_connection_id",
  "vision_prompt",
  "docling_ocr_languages",
  "docling_ocr_preset",
  "docling_table_mode",
  "parse_timeout_seconds",
  "liteparse_dpi",
  "pymupdf_output_format",
  "min_image_area_percent",
  "max_image_area_percent",
  "max_pages",
  "chunk_size",
  "chunk_overlap",
  "prompt",
];

/**
 * Everything this configuration would be refused for, keyed by the field to say
 * it under. Empty when the API would accept it.
 *
 * This is not a substitute for the server's answer - `describe_images` needs a
 * model profile it can resolve, which only the server knows - and nothing here
 * is allowed to hide one. It covers the refusals whose whole input is on screen,
 * so that typing an overlap larger than a chunk is answered where it is typed
 * rather than after a submit that discards the rest of the form.
 */
export function ingestionProblems(
  config: IngestionConfig,
  t: Translate,
): Readonly<Record<string, string>> {
  const problems: Record<string, string> = {};
  const { chunkSize, chunkOverlap, parseTimeoutSeconds, liteparseDpi, maxPages, prompt } =
    INGESTION_LIMITS;

  if (!isWhole(config.chunk_size, chunkSize.min, chunkSize.max)) {
    problems.chunk_size = t("problemWholeBetween", { min: chunkSize.min, max: chunkSize.max });
  }
  if (!isWhole(config.chunk_overlap, chunkOverlap.min, chunkOverlap.max)) {
    problems.chunk_overlap = t("problemWholeBetween", {
      min: chunkOverlap.min,
      max: chunkOverlap.max,
    });
  } else if (config.chunk_overlap >= config.chunk_size) {
    // The server's own rule, said in the same breath: an overlap that reaches
    // the end of a chunk means every chunk is the previous one.
    problems.chunk_overlap = t("problemOverlapTooLarge", { size: config.chunk_size });
  }
  if (
    !Number.isFinite(config.parse_timeout_seconds) ||
    config.parse_timeout_seconds <= 0 ||
    config.parse_timeout_seconds > parseTimeoutSeconds.max
  ) {
    problems.parse_timeout_seconds = t("problemTimeoutRange", { max: parseTimeoutSeconds.max });
  }
  if (!OCR_LANGUAGE_PATTERN.test(config.ocr_language.trim())) {
    problems.ocr_language = t("problemOcrLanguage");
  }
  if (!isWhole(config.liteparse_dpi, liteparseDpi.min, liteparseDpi.max)) {
    problems.liteparse_dpi = t("problemWholeBetween", {
      min: liteparseDpi.min,
      max: liteparseDpi.max,
    });
  }
  if (!isWhole(config.max_pages, maxPages.min, maxPages.max)) {
    problems.max_pages = t("problemWholeBetween", { min: maxPages.min, max: maxPages.max });
  }
  if (
    config.docling_ocr_languages.length > INGESTION_LIMITS.doclingLanguages.max ||
    !config.docling_ocr_languages.every((code) => DOCLING_LANGUAGE_PATTERN.test(code))
  ) {
    problems.docling_ocr_languages = t("problemDoclingLanguages", {
      max: INGESTION_LIMITS.doclingLanguages.max,
    });
  }
  if (!DOCLING_PRESET_PATTERN.test(config.docling_ocr_preset)) {
    problems.docling_ocr_preset = t("problemDoclingPreset");
  }
  const visionPrompt = config.vision_prompt ?? null;
  if (visionPrompt !== null && visionPrompt.length > prompt.maxLength) {
    problems.vision_prompt = t("problemPromptLength", { max: prompt.maxLength });
  }
  const minArea = config.image_description.min_image_area_percent;
  if (
    !Number.isFinite(minArea) ||
    minArea < INGESTION_LIMITS.minImageAreaPercent.min ||
    minArea > INGESTION_LIMITS.minImageAreaPercent.max
  ) {
    problems.min_image_area_percent = t("problemPercentBetween", {
      min: INGESTION_LIMITS.minImageAreaPercent.min,
      max: INGESTION_LIMITS.minImageAreaPercent.max,
    });
  }
  const maxArea = config.image_description.max_image_area_percent;
  if (
    !Number.isFinite(maxArea) ||
    maxArea < INGESTION_LIMITS.maxImageAreaPercent.min ||
    maxArea > INGESTION_LIMITS.maxImageAreaPercent.max
  ) {
    problems.max_image_area_percent = t("problemPercentBetween", {
      min: INGESTION_LIMITS.maxImageAreaPercent.min,
      max: INGESTION_LIMITS.maxImageAreaPercent.max,
    });
  } else if (Number.isFinite(minArea) && maxArea <= minArea) {
    problems.max_image_area_percent = t("problemMaxAboveMin");
  }
  const text = config.image_description.prompt;
  if (text.length === 0 || text.length > prompt.maxLength) {
    problems.prompt = t("problemPromptLength", { max: prompt.maxLength });
  }
  return problems;
}

/** A setting `IngestionSettings` stops rendering under some config, by problem key. */
type HideableField =
  | "max_pages"
  | "parse_timeout_seconds"
  | "liteparse_dpi"
  | "ocr_language"
  | "docling_ocr_languages"
  | "docling_ocr_preset"
  | "vision_prompt"
  | "prompt"
  | "min_image_area_percent"
  | "max_image_area_percent";

/**
 * The fields `IngestionSettings` does not render for this config.
 *
 * Mirrors the conditions in that component: the page limit and timeout appear
 * for every parser but PyMuPDF and LlamaParse, the render resolution while
 * LiteParse runs OCR or a vision model reads the pages, the OCR language while
 * LiteParse or a Markdown server runs OCR, Docling's language and preset only
 * for Docling, the vision prompt only for a vision model, and the image prompt
 * only while images are described.
 */
function hiddenFields(config: IngestionConfig): HideableField[] {
  const hidden: HideableField[] = [];
  const parser = config.pdf_parser;
  if (!isPageLimited(parser)) {
    hidden.push("max_pages", "parse_timeout_seconds");
  }
  if (parser !== "docling") {
    hidden.push("docling_ocr_languages", "docling_ocr_preset");
  }
  if (parser !== "openai_vision") {
    hidden.push("vision_prompt");
  }
  if (!((parser === "liteparse" && config.ocr) || parser === "openai_vision")) {
    hidden.push("liteparse_dpi");
  }
  if (!(config.ocr && (parser === "liteparse" || parser === "markdown_http"))) {
    hidden.push("ocr_language");
  }
  if (!readsWithModel(config)) {
    hidden.push("prompt");
  }
  if (!config.describe_images || config.pdf_parser === "llamaparse") {
    hidden.push("min_image_area_percent", "max_image_area_percent");
  }
  return hidden;
}

function resetToDefault<K extends keyof IngestionConfig>(config: IngestionConfig, key: K): void {
  config[key] = DEFAULT_INGESTION_CONFIG[key];
}

/**
 * Whether the collection's OCR switch reaches the parser. LlamaParse reads
 * scanned pages itself and is never handed the setting, so under it the switch
 * is shown off and locked rather than offered as a choice that changes nothing.
 */
/**
 * Whether a model reads part of each document: its pictures, or its scans.
 *
 * PyMuPDF reads a scanned page by sending it to the image model, so its OCR
 * needs that model as much as describing pictures does; the other parsers OCR
 * on their own. The server's `IngestionConfig.reads_with_model`.
 */
export function readsWithModel(config: IngestionConfig): boolean {
  return config.describe_images || (config.ocr && config.pdf_parser === "pymupdf");
}

export const OCR_APPLIES = {
  pymupdf: true,
  liteparse: true,
  llamaparse: false,
  docling: true,
  // The model reads every page as a picture, scanned or not: there is no OCR to switch.
  openai_vision: false,
  markdown_http: true,
} as const satisfies Record<PdfParser, boolean>;

/**
 * Put a hidden field holding a refused value back to its default.
 *
 * A field the form stops showing keeps its value, so switching back finds what
 * was set - but a value the server refuses would then block submission with the
 * only field naming the problem out of sight (#1930). A valid value is kept; an
 * invalid one goes back to the default.
 */
export function settleHiddenFields(config: IngestionConfig, t: Translate): IngestionConfig {
  if (config.ocr && !OCR_APPLIES[config.pdf_parser]) {
    config = { ...config, ocr: false };
  }
  const problems = ingestionProblems(config, t);
  const stale = hiddenFields(config).filter((field) => field in problems);
  if (stale.length === 0) {
    return config;
  }
  const settled: IngestionConfig = { ...config };
  // The picture sizes are checked as a pair, so a hidden pair that fails goes back
  // whole: a minimum kept at 95 would still refuse the maximum's default of 90.
  const sizes = ["min_image_area_percent", "max_image_area_percent"] as const;
  if (stale.some((field) => (sizes as readonly string[]).includes(field))) {
    stale.push(...sizes.filter((field) => !stale.includes(field)));
  }
  for (const field of stale) {
    if (
      field === "prompt" ||
      field === "min_image_area_percent" ||
      field === "max_image_area_percent"
    ) {
      settled.image_description = {
        ...settled.image_description,
        [field]: DEFAULT_INGESTION_CONFIG.image_description[field],
      };
    } else {
      resetToDefault(settled, field);
    }
  }
  return settled;
}

/**
 * The configuration with another parser chosen.
 *
 * A connection belongs to one parser - a Docling Serve cannot read for a vision
 * model - so moving to a different connected parser forgets it, rather than
 * submitting one the server refuses under a picker that cannot show it.
 */
export function chooseParser(
  config: IngestionConfig,
  parser: PdfParser,
  t: Translate,
): IngestionConfig {
  const forgets = parser !== config.pdf_parser && isConnectedParser(parser);
  return settleHiddenFields(
    {
      ...config,
      pdf_parser: parser,
      parser_connection_id: forgets ? null : config.parser_connection_id,
    },
    t,
  );
}

function isWhole(value: number, min: number, max: number): boolean {
  return Number.isInteger(value) && value >= min && value <= max;
}

/**
 * Read a number field back, keeping "nothing typed" out of the model.
 *
 * `Number("")` is 0, which for a chunk size is both a valid-looking number and a
 * value the API refuses - so an emptied box would silently become a refusal
 * about zero rather than a box somebody is halfway through editing. NaN stays
 * NaN and `ingestionProblems` names it.
 */
export function toNumber(raw: string): number {
  return raw.trim() === "" ? Number.NaN : Number(raw);
}

/** Whether two configurations say the same thing. */
export function sameIngestion(a: IngestionConfig, b: IngestionConfig): boolean {
  return ingestionKeys().every((key) => {
    if (key === "image_description") return sameImageDescription(a[key], b[key]);
    if (key === "docling_ocr_languages") return sameList(a[key], b[key]);
    return a[key] === b[key];
  });
}

function sameList(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((item, index) => item === b[index]);
}

function sameImageDescription(a: ImageDescriptionConfig, b: ImageDescriptionConfig): boolean {
  return (
    a.model_profile_id === b.model_profile_id &&
    a.prompt === b.prompt &&
    a.temperature === b.temperature &&
    a.thinking === b.thinking &&
    a.min_image_area_percent === b.min_image_area_percent &&
    a.max_image_area_percent === b.max_image_area_percent
  );
}

/**
 * What `edited` says that `base` does not, in the shape the upload form field
 * takes.
 *
 * Only the keys that differ, because that is what the API means by an override:
 * an omitted key inherits, and a key sent with the collection's own value would
 * be recorded as a departure and mark the document overridden for no reason.
 */
export function ingestionOverride(
  base: IngestionConfig,
  edited: IngestionConfig,
): IngestionOverride {
  const override: IngestionOverride = {};
  for (const key of ingestionKeys()) {
    if (key === "image_description") continue;
    // The connection and the vision prompt are the collection's own, like the OCR
    // server: an upload cannot name another.
    if (key === "parser_connection_id" || key === "vision_prompt") continue;
    if (key === "docling_ocr_languages") {
      if (!sameList(edited[key], base[key])) override[key] = edited[key];
      continue;
    }
    if (edited[key] !== base[key]) assign(override, key, edited[key]);
  }

  const images = imageDescriptionOverride(base.image_description, edited.image_description);
  if (images !== null) override.image_description = images;
  return override;
}

function imageDescriptionOverride(
  base: ImageDescriptionConfig,
  edited: ImageDescriptionConfig,
): Partial<ImageDescriptionConfig> | null {
  const override: Partial<ImageDescriptionConfig> = {};
  if (edited.model_profile_id !== base.model_profile_id) {
    override.model_profile_id = edited.model_profile_id;
  }
  if (edited.prompt !== base.prompt) override.prompt = edited.prompt;
  if (edited.temperature !== base.temperature) override.temperature = edited.temperature;
  if (edited.thinking !== base.thinking) override.thinking = edited.thinking;
  if (edited.min_image_area_percent !== base.min_image_area_percent) {
    override.min_image_area_percent = edited.min_image_area_percent;
  }
  if (edited.max_image_area_percent !== base.max_image_area_percent) {
    override.max_image_area_percent = edited.max_image_area_percent;
  }
  return Object.keys(override).length === 0 ? null : override;
}

/** How many things this upload does differently, for a form that has to say so. */
export function overrideSize(override: IngestionOverride): number {
  const { image_description: images, ...rest } = override;
  return Object.keys(rest).length + (images === undefined ? 0 : Object.keys(images).length);
}

/**
 * Copy one field across without widening it to the union of every field's type.
 *
 * `override[key] = edited[key]` does not typecheck: TypeScript resolves the
 * index and the value independently, so it sees `number | boolean | …` being
 * assigned to `number`. The generic ties them to the same `K`.
 */
function assign<K extends Exclude<keyof IngestionConfig, "image_description">>(
  override: IngestionOverride,
  key: K,
  value: IngestionConfig[K],
): void {
  override[key] = value;
}

/** Every field of the configuration, exhaustively - adding one breaks the build. */
function ingestionKeys(): (keyof IngestionConfig)[] {
  return Object.keys(DEFAULT_INGESTION_CONFIG) as (keyof IngestionConfig)[];
}

/** A choice's hint, or nothing for one this build does not know. */
export function hintOf<T extends string>(
  choices: readonly Choice<T>[],
  value: string,
  t: Translate,
): string {
  const key = choices.find((choice) => choice.value === value)?.hintKey;
  return key === undefined ? "" : t(key);
}
