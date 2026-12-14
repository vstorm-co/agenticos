"use client";

import { useEffect, useState, type ReactNode } from "react";
import { X } from "lucide-react";

import { ModelProfilePicker } from "@/components/agents/model-profile-picker";
import { ImageSizePreview } from "@/components/kb/image-size-preview";
import { InlineServiceConnection } from "@/components/kb/inline-service-connection";
import {
  Badge,
  Input,
  Label,
  OptionalSetting,
  OptionalSlider,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  MarkdownEditor,
  MoreOptions,
} from "@/components/ui";
import { InlineSecret } from "@/components/vault/inline-secret";
import { ProviderRow } from "@/components/vault/provider-row";
import { useServiceConnections, useModelProviders, usePermissions, useSecrets } from "@/hooks";
import {
  chooseParser,
  CHUNKING_STRATEGIES,
  CONNECTED_PARSERS,
  DEFAULT_IMAGE_PROMPT,
  DOCLING_LANGUAGE_PATTERN,
  DOCLING_TABLE_MODES,
  hintOf,
  INGESTION_LIMITS,
  isConnectedParser,
  LITEPARSE_OUTPUT_FORMATS,
  PYMUPDF_OUTPUT_FORMATS,
  LLAMAPARSE_TIERS,
  OCR_APPLIES,
  PDF_PARSERS,
  readsWithModel,
  settleHiddenFields,
  THINKING_EFFORTS,
  toNumber,
} from "@/lib/ingestion-config";
import type {
  ChunkingStrategy,
  ConnectedPdfParser,
  DoclingTableMode,
  ImageDescriptionConfig,
  IngestionConfig,
  LiteParseOutputFormat,
  PyMuPDFOutputFormat,
  LlamaParseTier,
  PdfParser,
  ThinkingEffort,
} from "@/types";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";

export interface IngestionSettingsProps {
  value: IngestionConfig;
  onChange: (value: IngestionConfig) => void;
  /**
   * Prefix for every control id.
   *
   * Two of these are on the knowledge base page at once - the collection's own
   * and the one a single upload departs from - and a duplicated id points every
   * second label at the first form's control.
   */
  idPrefix: string;
  /**
   * What the server refused, by the field it named. Keys are the config's own
   * field names, plus `ingestion_config` for a refusal about the object as a
   * whole, which is how the overlap rule arrives.
   */
  errors?: Readonly<Record<string, string>>;
  disabled?: boolean;
  /**
   * Leave the parser out, for a form that asks for it above as `ParserCards`
   * and folds the rest of these settings away.
   */
  withoutParser?: boolean;
  /**
   * Leave out what a model reads, for a form that shows `ModelReadingSettings`
   * on its own above the fold.
   */
  withoutModelReading?: boolean;
  /** App-scoped collections cannot use organization keys or connections. */
  deploymentOnly?: boolean;
  /**
   * The parsers with a connection this form may offer. Only the collection's own
   * for one upload's override: the connection is the collection's, and an upload
   * cannot name one, so a parser needing another would have nothing to read with.
   */
  connectedParsers?: readonly ConnectedPdfParser[];
  /**
   * Show the collection's parser connection read-only, and leave out its vision
   * prompt. An upload's override changes neither, so offering them would ignore
   * the choice.
   */
  connectionLocked?: boolean;
  /** Told whether a language typed but not yet added is refused, so the form can hold submit. */
  onDraftInvalid?: (invalid: boolean) => void;
}

/**
 * How the documents put into one collection are read.
 *
 * The same form serves three places, because they are three views of one object:
 * a collection is created with it, edited with it, and one upload departs from
 * it. Writing the upload form separately is how the two would drift into
 * offering different parsers.
 *
 * Fields a parser ignores are not rendered - LlamaParse's tier means nothing to
 * PyMuPDF, and a control that changes nothing is worse than an absent one. The
 * values behind them are kept, so switching back finds the tier that was set.
 */
/** What a key here is for, which is also the id its mark is drawn from. */
const LLAMAPARSE = "llamaparse";

// What the OCR switch does under the parser that is chosen - one parser's
// behaviour, not a list of all of them.
const SCANNED_PAGES_HINT = {
  pymupdf: "scannedPagesPymupdf",
  liteparse: "scannedPagesLiteparse",
  llamaparse: "scannedPagesLlamaparse",
  docling: "scannedPagesDocling",
  openai_vision: "scannedPagesVision",
  markdown_http: "scannedPagesMarkdown",
} as const satisfies Record<PdfParser, string>;

// Where a page limit and timeout are explained, per parser that has them.
const PAGE_LIMIT_HINTS = {
  docling: { pages: "whereDoclingStops", timeout: "howLongDoclingMay" },
  openai_vision: { pages: "whereVisionStops", timeout: "howLongVisionMay" },
  markdown_http: { pages: "whereMarkdownStops", timeout: "howLongMarkdownMay" },
} as const satisfies Record<ConnectedPdfParser, { pages: string; timeout: string }>;

/** Sentinel for the Tesseract bundled with the worker - a Select item may not be empty. */
const BUILT_IN_OCR = "__built_in__";

export function IngestionSettings({
  value,
  onChange,
  idPrefix,
  errors = {},
  disabled,
  withoutParser = false,
  withoutModelReading = false,
  deploymentOnly = false,
  connectedParsers = CONNECTED_PARSERS,
  connectionLocked = false,
  onDraftInvalid,
}: IngestionSettingsProps) {
  const t = useTranslations("kb");
  const tVault = useTranslations("vault");
  const { secrets } = useSecrets();
  const llamaparseKeys = secrets.filter((secret) => secret.purpose === LLAMAPARSE);
  // Only LiteParse and the connected parsers send pages anywhere, so the list of
  // servers is fetched only while one of them is the parser on screen.
  const { connections: services } = useServiceConnections(
    value.pdf_parser === "liteparse" || isConnectedParser(value.pdf_parser),
  );
  const scopedServices = services.filter(
    (service) => !deploymentOnly || service.organization_id === null,
  );
  const ocrServers = scopedServices.filter(
    (service) => service.kind === "ocr" && service.is_active,
  );
  // A connection reads for the parser of its own name: a vision model is no Docling Serve.
  const parserServers = scopedServices.filter(
    (service) =>
      service.kind === "document_parser" &&
      service.provider === value.pdf_parser &&
      service.is_active,
  );
  const [languageDraft, setLanguageDraft] = useState("");
  const [languageProblem, setLanguageProblem] = useState(false);
  const draftInvalid =
    value.pdf_parser === "docling" &&
    languageDraft.trim() !== "" &&
    !DOCLING_LANGUAGE_PATTERN.test(languageDraft.trim().toLowerCase());
  useEffect(() => {
    onDraftInvalid?.(draftInvalid);
    return () => onDraftInvalid?.(false);
  }, [draftInvalid, onDraftInvalid]);
  const id = (suffix: string) => `${idPrefix}-${suffix}`;
  // Every change goes through `settleHiddenFields`, so turning a setting off
  // cannot leave a refused value behind a field that is no longer on screen.
  const set = <K extends keyof IngestionConfig>(key: K, next: IngestionConfig[K]) =>
    onChange(settleHiddenFields({ ...value, [key]: next }, t));

  const parser = PDF_PARSERS.find((choice) => choice.value === value.pdf_parser);
  const parsers = PDF_PARSERS.filter(
    (choice) =>
      (!isConnectedParser(choice.value) || connectedParsers.includes(choice.value)) &&
      (!deploymentOnly || choice.value !== "llamaparse"),
  );

  const maxPagesField = (description: string) => (
    <OptionalSetting
      htmlFor={id("max-pages")}
      label={t("maximumPages")}
      description={description}
      error={errors.max_pages}
      disabled={disabled}
    >
      <Input
        id={id("max-pages")}
        type="number"
        min={INGESTION_LIMITS.maxPages.min}
        max={INGESTION_LIMITS.maxPages.max}
        value={Number.isNaN(value.max_pages) ? "" : value.max_pages}
        disabled={disabled}
        aria-invalid={errors.max_pages !== undefined}
        aria-describedby={errors.max_pages === undefined ? undefined : `${id("max-pages")}-error`}
        onChange={(event) => set("max_pages", toNumber(event.target.value))}
      />
    </OptionalSetting>
  );

  const timeoutField = (description: string) => (
    <OptionalSetting
      htmlFor={id("timeout")}
      label={t("parseTimeoutSeconds")}
      description={description}
      error={errors.parse_timeout_seconds}
      disabled={disabled}
    >
      <Input
        id={id("timeout")}
        type="number"
        min={1}
        max={INGESTION_LIMITS.parseTimeoutSeconds.max}
        value={Number.isNaN(value.parse_timeout_seconds) ? "" : value.parse_timeout_seconds}
        disabled={disabled}
        aria-invalid={errors.parse_timeout_seconds !== undefined}
        aria-describedby={
          errors.parse_timeout_seconds === undefined ? undefined : `${id("timeout")}-error`
        }
        onChange={(event) => set("parse_timeout_seconds", toNumber(event.target.value))}
      />
    </OptionalSetting>
  );

  const addLanguage = () => {
    const code = languageDraft.trim().toLowerCase();
    if (code === "") return;
    if (!DOCLING_LANGUAGE_PATTERN.test(code)) {
      setLanguageProblem(true);
      return;
    }
    setLanguageProblem(false);
    setLanguageDraft("");
    if (!value.docling_ocr_languages.includes(code)) {
      set("docling_ocr_languages", [...value.docling_ocr_languages, code]);
    }
  };

  return (
    <div className="space-y-6">
      {/* The refusal that names no single field: the chunk rule is about two of
          them, and pinning it to either would blame the one nobody edited. */}
      {errors.ingestion_config && (
        <p className="text-destructive text-xs">{errors.ingestion_config}</p>
      )}

      <Group label={t("parsing")}>
        {/* The parser and its tier are one decision, so they share a row; the
            toggles below are yes/no sentences and read better at full width. */}
        <div className="grid gap-4 sm:grid-cols-2">
          {!withoutParser && (
            <OptionalSetting
              htmlFor={id("parser")}
              label={t("pdfParser")}
              description={`${parser === undefined ? "" : t(parser.hintKey)} ${t("builtInReadersRegardless")}`}
              error={errors.pdf_parser}
              disabled={disabled}
            >
              <Select
                value={value.pdf_parser}
                disabled={disabled}
                onValueChange={(next) => onChange(chooseParser(value, next as PdfParser, t))}
              >
                <SelectTrigger id={id("parser")} aria-invalid={errors.pdf_parser !== undefined}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {parsers.map((choice) => (
                    <SelectItem
                      key={choice.value}
                      value={choice.value}
                      textValue={t(choice.labelKey)}
                    >
                      {/* `textValue` because the child is no longer a bare string:
                        the trigger and the type-ahead both read it, and without
                        it a Radix item renders its own markup into the trigger. */}
                      <span className="flex items-center gap-2">
                        {choice.Icon && <choice.Icon className="text-foreground/60 h-4 w-4" />}
                        <span>{t(choice.labelKey)}</span>
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </OptionalSetting>
          )}

          {value.pdf_parser === "llamaparse" && (
            <OptionalSetting
              htmlFor={id("tier")}
              label={t("llamaparseTier")}
              description={hintOf(LLAMAPARSE_TIERS, value.llamaparse_tier, t)}
              disabled={disabled}
            >
              <Select
                value={value.llamaparse_tier}
                disabled={disabled}
                onValueChange={(next) => set("llamaparse_tier", next as LlamaParseTier)}
              >
                <SelectTrigger id={id("tier")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {LLAMAPARSE_TIERS.map((choice) => (
                    <SelectItem key={choice.value} value={choice.value}>
                      {t(choice.labelKey)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </OptionalSetting>
          )}

          {value.pdf_parser === "llamaparse" && (
            <OptionalSetting
              htmlFor={id("llamaparse-key")}
              label={t("llamaparseKey")}
              description={t("whoseAccountEachParse")}
              disabled={disabled}
            >
              {/* Controlled on an empty string, the way the embedding picker is:
                  there is no deployment key to stand in for "none chosen", so the
                  select reads as empty until a key is picked and the server
                  refuses a LlamaParse collection without one. */}
              <Select
                value={value.llamaparse_secret_id ?? ""}
                disabled={disabled}
                onValueChange={(next) => set("llamaparse_secret_id", next)}
              >
                <SelectTrigger
                  id={id("llamaparse-key")}
                  aria-invalid={errors.llamaparse_secret_id !== undefined}
                >
                  <SelectValue placeholder={t("chooseKey")} />
                </SelectTrigger>
                <SelectContent empty={tVault("noKeysYet")}>
                  {llamaparseKeys.map((secret) => (
                    <SelectItem key={secret.id} value={secret.id} textValue={secret.name}>
                      {/* Every key in this list is a LlamaParse key - that is
                          the filter - so the mark is the constant. The masked
                          tail is what tells two of them apart, and without it
                          two keys both called "LlamaParse" were one row twice. */}
                      <ProviderRow provider={LLAMAPARSE} name={secret.name} hint={secret.hint} />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {/* A key can be added here rather than in another tab: the choice
                  being made is "whose account is billed", and being told to go
                  and store one somewhere else is the same dead end every other
                  picker had. */}
              <InlineSecret
                kind="api_key"
                purpose={LLAMAPARSE}
                suggestedName="LlamaParse"
                helpUrl="https://cloud.llamaindex.ai/api-key"
                disabled={disabled}
                onCreated={(secretId) => set("llamaparse_secret_id", secretId)}
              />
            </OptionalSetting>
          )}

          {isConnectedParser(value.pdf_parser) && (
            <OptionalSetting
              htmlFor={id("parser-connection")}
              label={t("parserConnection")}
              description={t("parserConnectionHint")}
              error={errors.parser_connection_id}
              disabled={disabled}
            >
              {connectionLocked ? (
                <p className="text-sm">
                  {services.find((service) => service.id === value.parser_connection_id)?.name ??
                    ""}
                </p>
              ) : (
                <Select
                  value={value.parser_connection_id ?? ""}
                  disabled={disabled}
                  onValueChange={(next) => set("parser_connection_id", next)}
                >
                  <SelectTrigger
                    id={id("parser-connection")}
                    aria-invalid={errors.parser_connection_id !== undefined}
                  >
                    <SelectValue placeholder={t("chooseServer")} />
                  </SelectTrigger>
                  <SelectContent>
                    {parserServers.map((service) => (
                      <SelectItem key={service.id} value={service.id} textValue={service.name}>
                        {service.organization_id === null
                          ? t("deploymentWideNamed", { name: service.name })
                          : service.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              {/* Keyed servers are registered in the full dialog this opens. */}
              {!connectionLocked && !deploymentOnly && (
                <InlineServiceConnection
                  kind="document_parser"
                  provider={value.pdf_parser}
                  disabled={disabled}
                  onCreated={(serviceId) => set("parser_connection_id", serviceId)}
                />
              )}
            </OptionalSetting>
          )}
        </div>

        {/* PyMuPDF reads a scan with the model, so its switch sits with the model. */}
        {value.pdf_parser !== "pymupdf" && (
          <Toggle
            htmlFor={id("ocr")}
            label={t("readScannedPages")}
            description={t(SCANNED_PAGES_HINT[value.pdf_parser])}
            checked={value.ocr && OCR_APPLIES[value.pdf_parser]}
            disabled={disabled || !OCR_APPLIES[value.pdf_parser]}
            onChange={(next) => set("ocr", next)}
          />
        )}

        {(value.pdf_parser === "liteparse" || value.pdf_parser === "docling") && value.ocr && (
          <Toggle
            htmlFor={id("auto-ocr")}
            label={t("onlyOcrPagesNeed")}
            description={t("liteparseReadsTextLayer")}
            checked={value.auto_ocr}
            disabled={disabled}
            onChange={(next) => set("auto_ocr", next)}
          />
        )}

        {/* Where scanned pages go, how finely they are rendered and in which
            language they are read only mean something while scanned pages are
            read at all - with OCR off they were three settings that changed
            nothing, shown to everybody. */}
        {value.pdf_parser === "liteparse" && value.ocr && (
          <OptionalSetting
            htmlFor={id("ocr-server")}
            label={t("ocrServerSetting")}
            description={t("ocrServerHint")}
            error={errors.ocr_endpoint_id}
            disabled={disabled}
          >
            <Select
              value={value.ocr_endpoint_id ?? BUILT_IN_OCR}
              disabled={disabled}
              onValueChange={(next) => set("ocr_endpoint_id", next === BUILT_IN_OCR ? null : next)}
            >
              <SelectTrigger
                id={id("ocr-server")}
                aria-invalid={errors.ocr_endpoint_id !== undefined}
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={BUILT_IN_OCR}>{t("builtInTesseract")}</SelectItem>
                {ocrServers.map((service) => (
                  <SelectItem key={service.id} value={service.id} textValue={service.name}>
                    {service.organization_id === null
                      ? t("deploymentWideNamed", { name: service.name })
                      : service.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </OptionalSetting>
        )}

        {value.pdf_parser === "docling" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <OptionalSetting
              htmlFor={id("docling-languages")}
              label={t("doclingLanguages")}
              description={t("doclingLanguagesHint", {
                max: INGESTION_LIMITS.doclingLanguages.max,
              })}
              error={
                errors.docling_ocr_languages ??
                (languageProblem ? t("doclingLanguageInvalid") : undefined)
              }
              disabled={disabled}
            >
              <div className="space-y-2">
                {value.docling_ocr_languages.length > 0 && (
                  <ul className="flex flex-wrap gap-1.5">
                    {value.docling_ocr_languages.map((code) => (
                      <li key={code}>
                        <Badge variant="secondary" className="gap-1">
                          {code}
                          <button
                            type="button"
                            aria-label={t("removeLanguage", { code })}
                            disabled={disabled}
                            onClick={() =>
                              set(
                                "docling_ocr_languages",
                                value.docling_ocr_languages.filter((item) => item !== code),
                              )
                            }
                          >
                            <X className="h-3 w-3" aria-hidden />
                          </button>
                        </Badge>
                      </li>
                    ))}
                  </ul>
                )}
                <Input
                  id={id("docling-languages")}
                  value={languageDraft}
                  disabled={disabled}
                  spellCheck={false}
                  placeholder={t("doclingLanguagePlaceholder")}
                  aria-invalid={languageProblem || errors.docling_ocr_languages !== undefined}
                  onChange={(event) => {
                    setLanguageDraft(event.target.value);
                    setLanguageProblem(false);
                  }}
                  onBlur={addLanguage}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === ",") {
                      event.preventDefault();
                      addLanguage();
                    }
                  }}
                />
              </div>
            </OptionalSetting>

            <OptionalSetting
              htmlFor={id("docling-preset")}
              label={t("doclingPreset")}
              description={t("doclingPresetHint")}
              error={errors.docling_ocr_preset}
              disabled={disabled}
            >
              <Input
                id={id("docling-preset")}
                value={value.docling_ocr_preset}
                disabled={disabled}
                spellCheck={false}
                aria-invalid={errors.docling_ocr_preset !== undefined}
                onChange={(event) => set("docling_ocr_preset", event.target.value)}
              />
            </OptionalSetting>

            <OptionalSetting
              htmlFor={id("docling-table-mode")}
              label={t("tableMode")}
              description={hintOf(DOCLING_TABLE_MODES, value.docling_table_mode, t)}
              disabled={disabled}
            >
              <Select
                value={value.docling_table_mode}
                disabled={disabled}
                onValueChange={(next) => set("docling_table_mode", next as DoclingTableMode)}
              >
                <SelectTrigger id={id("docling-table-mode")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {DOCLING_TABLE_MODES.map((choice) => (
                    <SelectItem key={choice.value} value={choice.value}>
                      {t(choice.labelKey)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </OptionalSetting>
          </div>
        )}

        {value.pdf_parser === "openai_vision" && !connectionLocked && (
          <OptionalSetting
            htmlFor={id("vision-prompt")}
            label={t("visionPrompt")}
            description={t("visionPromptHint")}
            error={errors.vision_prompt}
            onReset={value.vision_prompt == null ? undefined : () => set("vision_prompt", null)}
            resetLabel={t("useStandardPrompt")}
            disabled={disabled}
          >
            <MarkdownEditor
              id={id("vision-prompt")}
              label={t("visionPrompt")}
              rows={3}
              value={value.vision_prompt ?? ""}
              placeholder={t("visionPromptPlaceholder")}
              disabled={disabled}
              maxLength={INGESTION_LIMITS.prompt.maxLength}
              invalid={errors.vision_prompt !== undefined}
              describedBy={
                errors.vision_prompt === undefined ? undefined : `${id("vision-prompt")}-error`
              }
              // Empty is "the built-in prompt": the server takes no blank one.
              onChange={(next) => set("vision_prompt", next.trim() === "" ? null : next)}
            />
          </OptionalSetting>
        )}

        {value.pdf_parser === "openai_vision" && (
          <OptionalSetting
            htmlFor={id("vision-dpi")}
            label={t("visionResolutionDpi")}
            description={t("visionResolutionHint")}
            error={errors.liteparse_dpi}
            disabled={disabled}
          >
            <Input
              id={id("vision-dpi")}
              type="number"
              min={INGESTION_LIMITS.liteparseDpi.min}
              max={INGESTION_LIMITS.liteparseDpi.max}
              value={Number.isNaN(value.liteparse_dpi) ? "" : value.liteparse_dpi}
              disabled={disabled}
              aria-invalid={errors.liteparse_dpi !== undefined}
              aria-describedby={
                errors.liteparse_dpi === undefined ? undefined : `${id("vision-dpi")}-error`
              }
              onChange={(event) => set("liteparse_dpi", toNumber(event.target.value))}
            />
          </OptionalSetting>
        )}

        {value.pdf_parser === "markdown_http" && value.ocr && (
          <OptionalSetting
            htmlFor={id("markdown-ocr-language")}
            label={t("ocrLanguage")}
            description={t("markdownOcrLanguageHint")}
            error={errors.ocr_language}
            disabled={disabled}
          >
            <Input
              id={id("markdown-ocr-language")}
              value={value.ocr_language}
              disabled={disabled}
              spellCheck={false}
              placeholder={t("eng")}
              aria-invalid={errors.ocr_language !== undefined}
              aria-describedby={
                errors.ocr_language === undefined
                  ? undefined
                  : `${id("markdown-ocr-language")}-error`
              }
              onChange={(event) => set("ocr_language", event.target.value)}
            />
          </OptionalSetting>
        )}

        {isConnectedParser(value.pdf_parser) && (
          <div className="grid gap-4 sm:grid-cols-2">
            {maxPagesField(t(PAGE_LIMIT_HINTS[value.pdf_parser].pages))}
            {timeoutField(t(PAGE_LIMIT_HINTS[value.pdf_parser].timeout))}
          </div>
        )}

        {value.pdf_parser === "pymupdf" && (
          <Toggle
            htmlFor={id("pymupdf-headers-footers")}
            label={t("removeHeadersFooters")}
            description={t("removeHeadersFootersHint")}
            checked={value.pymupdf_remove_headers_footers}
            disabled={disabled}
            onChange={(next) => set("pymupdf_remove_headers_footers", next)}
          />
        )}

        {value.pdf_parser === "liteparse" && (
          <Toggle
            htmlFor={id("liteparse-headers-footers")}
            label={t("removeHeadersFooters")}
            description={t("removeHeadersFootersHint")}
            checked={value.liteparse_remove_headers_footers}
            disabled={disabled}
            onChange={(next) => set("liteparse_remove_headers_footers", next)}
          />
        )}

        {value.pdf_parser === "pymupdf" && (
          <OptionalSetting
            htmlFor={id("pymupdf-output-format")}
            label={t("pymupdfOutputFormat")}
            description={hintOf(PYMUPDF_OUTPUT_FORMATS, value.pymupdf_output_format, t)}
            error={errors.pymupdf_output_format}
            disabled={disabled}
          >
            <Select
              value={value.pymupdf_output_format}
              disabled={disabled}
              onValueChange={(next) => set("pymupdf_output_format", next as PyMuPDFOutputFormat)}
            >
              <SelectTrigger id={id("pymupdf-output-format")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PYMUPDF_OUTPUT_FORMATS.map((choice) => (
                  <SelectItem key={choice.value} value={choice.value}>
                    {t(choice.labelKey)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </OptionalSetting>
        )}

        {value.pdf_parser === "liteparse" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <OptionalSetting
              htmlFor={id("output-format")}
              label={t("output")}
              description={hintOf(LITEPARSE_OUTPUT_FORMATS, value.liteparse_output_format, t)}
              disabled={disabled}
            >
              <Select
                value={value.liteparse_output_format}
                disabled={disabled}
                onValueChange={(next) =>
                  set("liteparse_output_format", next as LiteParseOutputFormat)
                }
              >
                <SelectTrigger id={id("output-format")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {LITEPARSE_OUTPUT_FORMATS.map((choice) => (
                    <SelectItem key={choice.value} value={choice.value}>
                      {t(choice.labelKey)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </OptionalSetting>

            {maxPagesField(t("whereLiteparseStopsWhat"))}

            {value.ocr && (
              <>
                <OptionalSetting
                  htmlFor={id("dpi")}
                  label={t("ocrResolutionDpi")}
                  description={t("howFinelyPageRendered")}
                  error={errors.liteparse_dpi}
                  disabled={disabled}
                >
                  <Input
                    id={id("dpi")}
                    type="number"
                    min={INGESTION_LIMITS.liteparseDpi.min}
                    max={INGESTION_LIMITS.liteparseDpi.max}
                    value={Number.isNaN(value.liteparse_dpi) ? "" : value.liteparse_dpi}
                    disabled={disabled}
                    aria-invalid={errors.liteparse_dpi !== undefined}
                    aria-describedby={
                      errors.liteparse_dpi === undefined ? undefined : `${id("dpi")}-error`
                    }
                    onChange={(event) => set("liteparse_dpi", toNumber(event.target.value))}
                  />
                </OptionalSetting>

                <OptionalSetting
                  htmlFor={id("ocr-language")}
                  label={t("ocrLanguage")}
                  description={t("ocrLanguageHint")}
                  error={errors.ocr_language}
                  disabled={disabled}
                >
                  <Input
                    id={id("ocr-language")}
                    value={value.ocr_language}
                    disabled={disabled}
                    spellCheck={false}
                    placeholder={t("eng")}
                    aria-invalid={errors.ocr_language !== undefined}
                    aria-describedby={
                      errors.ocr_language === undefined ? undefined : `${id("ocr-language")}-error`
                    }
                    onChange={(event) => set("ocr_language", event.target.value)}
                  />
                </OptionalSetting>
              </>
            )}

            {timeoutField(t("howLongLiteparseMay"))}
          </div>
        )}
      </Group>

      <Group label={t("chunking")}>
        <div className="grid gap-4 sm:grid-cols-3">
          <OptionalSetting
            htmlFor={id("chunk-size")}
            label={t("chunkSize")}
            description={t("charactersPerEmbeddedPiece")}
            error={errors.chunk_size}
            disabled={disabled}
          >
            <Input
              id={id("chunk-size")}
              type="number"
              min={INGESTION_LIMITS.chunkSize.min}
              max={INGESTION_LIMITS.chunkSize.max}
              value={Number.isNaN(value.chunk_size) ? "" : value.chunk_size}
              disabled={disabled}
              aria-invalid={errors.chunk_size !== undefined}
              aria-describedby={
                errors.chunk_size === undefined ? undefined : `${id("chunk-size")}-error`
              }
              onChange={(event) => set("chunk_size", toNumber(event.target.value))}
            />
          </OptionalSetting>

          <OptionalSetting
            htmlFor={id("chunk-overlap")}
            label={t("overlap")}
            description={t("charactersEachPieceRepeats")}
            error={errors.chunk_overlap}
            disabled={disabled}
          >
            <Input
              id={id("chunk-overlap")}
              type="number"
              min={INGESTION_LIMITS.chunkOverlap.min}
              max={INGESTION_LIMITS.chunkOverlap.max}
              value={Number.isNaN(value.chunk_overlap) ? "" : value.chunk_overlap}
              disabled={disabled}
              aria-invalid={errors.chunk_overlap !== undefined}
              aria-describedby={
                errors.chunk_overlap === undefined ? undefined : `${id("chunk-overlap")}-error`
              }
              onChange={(event) => set("chunk_overlap", toNumber(event.target.value))}
            />
          </OptionalSetting>

          <OptionalSetting
            htmlFor={id("strategy")}
            label={t("strategy")}
            description={hintOf(CHUNKING_STRATEGIES, value.chunking_strategy, t)}
            disabled={disabled}
          >
            <Select
              value={value.chunking_strategy}
              disabled={disabled}
              onValueChange={(next) => set("chunking_strategy", next as ChunkingStrategy)}
            >
              <SelectTrigger id={id("strategy")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {CHUNKING_STRATEGIES.map((choice) => (
                  <SelectItem key={choice.value} value={choice.value}>
                    {t(choice.labelKey)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </OptionalSetting>
        </div>
      </Group>

      {!withoutModelReading && (
        <ModelReadingSettings
          value={value}
          onChange={onChange}
          idPrefix={idPrefix}
          errors={errors}
          disabled={disabled}
        />
      )}
    </div>
  );
}

/**
 * The select's word for "no reasoning was asked for".
 *
 * A Radix item cannot carry an empty value, and `null` is not a string, so the
 * absent state needs a name of its own on the way through the control.
 */
const NOT_REQUESTED = "not-requested";

/**
 * What a model reads in each document: its pictures and, under PyMuPDF, its scans.
 *
 * Its own section rather than a fold: every picture and scanned page it reads is
 * a model call billed to that model's key, which should be seen where the
 * collection is set up. One model serves both, chosen and tuned the way the
 * Builder chooses an agent's.
 */
export function ModelReadingSettings({
  value,
  onChange,
  idPrefix,
  errors = {},
  disabled,
}: Pick<IngestionSettingsProps, "value" | "onChange" | "idPrefix" | "errors" | "disabled">) {
  const t = useTranslations("kb");
  const { profiles, profilesStatus } = useModelProviders();
  const { can } = usePermissions();
  const id = (suffix: string) => `${idPrefix}-${suffix}`;
  const set = <K extends keyof IngestionConfig>(key: K, next: IngestionConfig[K]) =>
    onChange(settleHiddenFields({ ...value, [key]: next }, t));
  const setImage = <K extends keyof ImageDescriptionConfig>(
    key: K,
    next: ImageDescriptionConfig[K],
  ) =>
    onChange(
      settleHiddenFields(
        { ...value, image_description: { ...value.image_description, [key]: next } },
        t,
      ),
    );
  const scansByModel = value.pdf_parser === "pymupdf";
  const measured = value.describe_images && value.pdf_parser !== "llamaparse";
  const refused = ["prompt", "min_image_area_percent"].some((field) => field in errors);

  return (
    <Group label={t("readByModel")}>
      <p className="text-muted-foreground -mt-2 text-xs">{t("readByModelHint")}</p>
      <Toggle
        htmlFor={id("describe-images")}
        label={t("describeImages")}
        description={t("sendPicturesInsideDocument")}
        checked={value.describe_images}
        disabled={disabled}
        onChange={(next) => set("describe_images", next)}
      />
      {scansByModel && (
        <Toggle
          htmlFor={id("ocr")}
          label={t("readScannedPages")}
          description={t("scannedPagesPymupdf")}
          checked={value.ocr}
          disabled={disabled}
          onChange={(next) => set("ocr", next)}
        />
      )}

      {readsWithModel(value) && (
        <div className="space-y-4" role="group" aria-label={t("model2")}>
          {/* The Builder's control, minus the bin: a collection is a fine place
              to define the model that reads it and the key that pays for it,
              not to delete a model every agent may point at. And only for
              somebody who may create one - a model profile is
              `connections:manage`, which a collection editor need not hold. */}
          <ModelProfilePicker
            allowAdd={can(Perm.connectionsManage)}
            profiles={profiles}
            profilesStatus={profilesStatus}
            value={value.image_description.model_profile_id}
            onChange={(next) => setImage("model_profile_id", next)}
            disabled={disabled}
          />
          {value.image_description.model_profile_id === null && (
            <p className="text-muted-foreground text-xs">{t("chooseReadingModel")}</p>
          )}
          <MoreOptions label={t("modelSettings")} open={refused ? true : undefined}>
            <div className="space-y-6">
              <OptionalSetting
                htmlFor={id("prompt")}
                label={t("prompt")}
                description={t("whatModelAskedSay")}
                error={errors.prompt}
                onReset={
                  value.image_description.prompt === DEFAULT_IMAGE_PROMPT
                    ? undefined
                    : () => setImage("prompt", DEFAULT_IMAGE_PROMPT)
                }
                resetLabel={t("useStandardPrompt")}
                disabled={disabled}
              >
                {/* A model prompt, several sentences long, so the control the
                    Builder uses for an agent's instructions (#940). */}
                <MarkdownEditor
                  id={id("prompt")}
                  label={t("prompt")}
                  rows={3}
                  value={value.image_description.prompt}
                  disabled={disabled}
                  maxLength={INGESTION_LIMITS.prompt.maxLength}
                  invalid={errors.prompt !== undefined}
                  describedBy={errors.prompt === undefined ? undefined : `${id("prompt")}-error`}
                  onChange={(next) => setImage("prompt", next)}
                />
              </OptionalSetting>

              <OptionalSlider
                id={id("temperature")}
                label={t("temperature")}
                description={t("howVariedEachDescription")}
                max={INGESTION_LIMITS.temperature.max}
                value={value.image_description.temperature ?? undefined}
                resting={1}
                disabled={disabled}
                onChange={(next) => setImage("temperature", next ?? null)}
              />

              <OptionalSetting
                htmlFor={id("thinking")}
                label={t("reasoning")}
                description={t("howHardModelThinks")}
                disabled={disabled}
              >
                {/* Not a switch, and not a slider: the resting state is "no
                    reasoning was asked for", which is a third answer rather
                    than the bottom of the ladder - `minimal` still requests it. */}
                <Select
                  value={value.image_description.thinking ?? NOT_REQUESTED}
                  disabled={disabled}
                  onValueChange={(next) =>
                    setImage("thinking", next === NOT_REQUESTED ? null : (next as ThinkingEffort))
                  }
                >
                  <SelectTrigger id={id("thinking")}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NOT_REQUESTED}>{t("notRequested")}</SelectItem>
                    {THINKING_EFFORTS.map((effort) => (
                      <SelectItem key={effort} value={effort}>
                        {effort}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </OptionalSetting>

              {measured &&
                (["min_image_area_percent", "max_image_area_percent"] as const).map((field) => (
                  <PictureSizeField
                    key={field}
                    field={field}
                    id={id(
                      field === "min_image_area_percent" ? "min-image-size" : "max-image-size",
                    )}
                    value={value.image_description[field]}
                    error={errors[field]}
                    disabled={disabled}
                    onChange={(next) => setImage(field, next)}
                  />
                ))}
            </div>
          </MoreOptions>
        </div>
      )}
    </Group>
  );
}

/**
 * The parser, as the three choices it is - for a form where it is the one
 * parsing decision most people make, and the rest of these settings wait folded.
 *
 * Cards rather than a select because the difference is the point: one reads
 * the text a PDF already carries, one is a paid service that rebuilds layout,
 * one runs its own OCR. A select shows a name and hides the sentence that
 * decides between them.
 */
export function ParserCards({
  value,
  onChange,
  disabled,
  error,
  deploymentOnly = false,
}: {
  value: IngestionConfig;
  onChange: (value: IngestionConfig) => void;
  disabled?: boolean;
  error?: string;
  deploymentOnly?: boolean;
}) {
  const t = useTranslations("kb");
  return (
    <div className="space-y-1.5">
      <div
        role="radiogroup"
        aria-label={t("pdfParser")}
        className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3"
      >
        {PDF_PARSERS.filter((choice) => !deploymentOnly || choice.value !== "llamaparse").map(
          (choice) => (
            <button
              key={choice.value}
              type="button"
              role="radio"
              aria-checked={value.pdf_parser === choice.value}
              disabled={disabled}
              onClick={() => onChange(chooseParser(value, choice.value, t))}
              className={cn(
                "flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-colors disabled:opacity-50",
                value.pdf_parser === choice.value
                  ? "border-foreground/40 bg-accent"
                  : "hover:bg-accent/50",
              )}
            >
              <span className="flex items-center gap-1.5 text-sm font-medium">
                {choice.Icon && <choice.Icon className="h-4 w-4 shrink-0" aria-hidden />}
                {t(choice.labelKey)}
              </span>
              <span className="text-muted-foreground text-xs">{t(choice.hintKey)}</span>
            </button>
          ),
        )}
      </div>
      {error && <p className="text-destructive text-xs">{error}</p>}
      <p className="text-muted-foreground text-xs">{t("builtInReadersRegardless")}</p>
    </div>
  );
}

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section role="group" aria-label={label} className="space-y-4">
      <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">{label}</p>
      {children}
    </section>
  );
}

/** A yes/no setting, laid out the way the Builder lays its reasoning switch out. */
function Toggle({
  htmlFor,
  label,
  description,
  checked,
  onChange,
  disabled,
}: {
  htmlFor: string;
  label: string;
  description: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <Label htmlFor={htmlFor}>{label}</Label>
        <p className="text-muted-foreground mt-1 text-xs">{description}</p>
      </div>
      <Switch
        id={htmlFor}
        checked={checked}
        disabled={disabled}
        onCheckedChange={onChange}
        aria-label={label}
      />
    </div>
  );
}

const PICTURE_SIZE_COPY = {
  min_image_area_percent: {
    label: "minimumPictureSize",
    hint: "minimumPictureSizeHint",
    limits: INGESTION_LIMITS.minImageAreaPercent,
  },
  max_image_area_percent: {
    label: "maximumPictureSize",
    hint: "maximumPictureSizeHint",
    limits: INGESTION_LIMITS.maxImageAreaPercent,
  },
} as const;

/** One bound on the share of its page a picture covers, with the A4 preview of that size. */
function PictureSizeField({
  field,
  id,
  value,
  error,
  disabled,
  onChange,
}: {
  field: keyof typeof PICTURE_SIZE_COPY;
  id: string;
  value: number;
  error: string | undefined;
  disabled: boolean | undefined;
  onChange: (next: number) => void;
}) {
  const t = useTranslations("kb");
  const copy = PICTURE_SIZE_COPY[field];
  return (
    <OptionalSetting
      htmlFor={id}
      label={t(copy.label)}
      description={t(copy.hint)}
      error={error}
      disabled={disabled}
    >
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <Input
            id={id}
            type="number"
            className="w-28"
            step="any"
            min={copy.limits.min}
            max={copy.limits.max}
            value={Number.isNaN(value) ? "" : value}
            disabled={disabled}
            aria-invalid={error !== undefined}
            aria-describedby={error === undefined ? undefined : `${id}-error`}
            onChange={(event) => onChange(toNumber(event.target.value))}
          />
          <span className="text-muted-foreground text-sm">{t("minimumPictureSizeUnit")}</span>
        </div>
        {error === undefined && (
          <ImageSizePreview
            percent={value}
            bound={field === "min_image_area_percent" ? "min" : "max"}
          />
        )}
      </div>
    </OptionalSetting>
  );
}
