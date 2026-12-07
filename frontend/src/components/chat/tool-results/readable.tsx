"use client";

import { useMemo, useState, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ArrowUpRight, ChevronRight } from "lucide-react";

import { shownResult, unframed } from "@/lib/untrusted-text";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";
import { CopyButton } from "../copy-button";
import { MarkdownContent } from "../markdown-content";

/** Rows of a table, entries of an object and items of a list shown before "Show more". */
const ROWS_SHOWN = 8;
const ENTRIES_SHOWN = 24;
const ITEMS_SHOWN = 12;
/** Columns a narrow container keeps; the rest are in each row's details. */
const NARROW_COLUMNS = 3;
/** Columns a table of records gets; the rest of a record opens under its row. */
const TABLE_COLUMNS = 5;
/** Text longer than this is folded to a few lines until the reader opens it. */
const LONG_TEXT_CHARS = 900;
const LONG_TEXT_LINES = 14;
/** A cell holds a value, not a paragraph. */
const CELL_CHARS = 120;
/** A list of values this short reads as one line of tags. */
const TAG_CHARS = 40;

type Fields = Readonly<Record<string, unknown>>;
type Output =
  | { kind: "empty" }
  | { kind: "text"; text: string }
  | { kind: "data"; value: Fields | readonly unknown[] };

function isRecord(value: unknown): value is Fields {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isScalar(value: unknown): value is string | number | boolean | null {
  return (
    value === null ||
    typeof value === "string" ||
    typeof value === "number" ||
    typeof value === "boolean"
  );
}

function isTag(value: unknown): boolean {
  return (
    typeof value === "number" ||
    typeof value === "boolean" ||
    (typeof value === "string" && value.length <= TAG_CHARS && !value.includes("\n"))
  );
}

function parsedStructure(text: string): Fields | readonly unknown[] | null {
  if (!/^[[{]/.test(text)) return null;
  try {
    const value: unknown = JSON.parse(text);
    return isRecord(value) || Array.isArray(value) ? value : null;
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}

/**
 * The text an MCP `CallToolResult` carries, when that envelope is what came back.
 *
 * A server's structured answer wins over its text; text parts are joined in order,
 * and so are the parts of an answer stored as a list of fenced texts. Anything
 * else - including an envelope holding an image - is not unwrapped.
 */
function envelopeText(value: Fields | readonly unknown[]): Fields | string | null {
  if (isRecord(value) && isRecord(value.structuredContent)) return value.structuredContent;
  // A server that answered in several parts is stored as their list, each part
  // fenced on its own (`framed_result` in `backend/app/agents/mcp.py`).
  if (
    Array.isArray(value) &&
    value.every((part) => typeof part === "string") &&
    value.some((part) => unframed(part) !== part)
  ) {
    return value.map((part) => shownResult(part)).join("\n\n");
  }
  const parts = isRecord(value) ? value.content : value;
  if (!Array.isArray(parts) || parts.length === 0) return null;
  const texts: string[] = [];
  for (const part of parts) {
    if (!isRecord(part) || part.type !== "text" || typeof part.text !== "string") return null;
    texts.push(part.text);
  }
  return texts.join("\n\n");
}

/** A tool's result as something to read: nothing, prose, or a structure of values. */
export function readOutput(resultText: string): Output {
  const text = shownResult(resultText).trim();
  if (text === "") return { kind: "empty" };
  const value = parsedStructure(text);
  if (value === null) return { kind: "text", text };
  const inner = envelopeText(value);
  if (inner === null) return { kind: "data", value };
  if (isRecord(inner)) return { kind: "data", value: inner };
  return readOutput(inner);
}

/**
 * The arguments a call was made with, or nothing when it took none.
 *
 * A live frame can carry them as the JSON text the model wrote, and a tool
 * that takes no arguments as `null` - neither is a field the model passed.
 */
export function inputFields(args: unknown): Fields | null {
  const fields = typeof args === "string" ? parsedStructure(args.trim()) : args;
  return isRecord(fields) && Object.keys(fields).length > 0 ? fields : null;
}

const ACRONYMS = /\b(id|ids|url|uri|api|ip|uuid|html|json|csv|pdf|sql|sku|vat)\b/g;

/** `created_at`, `createdAt` and `created-at` all read as *Created at*. */
export function fieldLabel(key: string): string {
  const words = key
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .trim()
    .toLowerCase();
  if (words === "") return key;
  const spelled = words.replace(ACRONYMS, (word) => word.toUpperCase());
  return spelled.charAt(0).toUpperCase() + spelled.slice(1);
}

const MARKDOWN =
  /(^|\n) {0,3}(#{1,6} |[-*+] |\d+\. |> |\|.*\|)|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^)\s]+\)|```/;

function webUrl(text: string): URL | null {
  if (!/^https?:\/\/\S+$/.test(text)) return null;
  try {
    return new URL(text);
  } catch (error) {
    if (error instanceof TypeError) return null;
    throw error;
  }
}

const ISO_DATE =
  /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;

function readableDate(text: string, locale: string): string | null {
  if (!ISO_DATE.test(text)) return null;
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return null;
  // A bare day names a day, not its midnight in some zone: read it in UTC so it
  // does not slip to the day before west of Greenwich.
  return text.length === 10
    ? new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: "UTC" }).format(date)
    : new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

/**
 * A tool's input and output, read rather than printed.
 *
 * What a model gets back from a tool is written for a program: JSON, or text
 * fenced off as data. Here a structure becomes fields, a list of records a table
 * with each record's rest under its row, a link something to click and a
 * timestamp a date; prose an outside server wrote in Markdown is drawn as such,
 * with its images kept as links. The exact text is one toggle away, in the raw
 * view the step offers beside it.
 */
export function ReadableToolResult({
  toolCall,
  resultText,
  error = null,
}: {
  toolCall: ToolCall;
  resultText: string;
  /** Why the call failed, when the platform said so in words of its own. */
  error?: string | null;
}) {
  const t = useTranslations("chat.tools");
  const output = useMemo(() => readOutput(resultText), [resultText]);
  const failed = error !== null || toolCall.status === "error";
  const input = useMemo(() => inputFields(toolCall.args), [toolCall.args]);
  return (
    <div className="@container min-w-0 space-y-3 py-1">
      {input !== null && (
        <Section label={t("input")}>
          <FieldList fields={input} depth={1} />
        </Section>
      )}
      {error !== null || (failed && output.kind === "empty") ? (
        <Section label={t("errorResult")} tone="error">
          <p className="text-destructive text-[13px] leading-relaxed break-words">
            {error ?? t("toolFailed")}
          </p>
        </Section>
      ) : output.kind === "empty" ? null : (
        <Section
          label={failed ? t("errorResult") : t("result")}
          tone={failed ? "error" : undefined}
          copy={shownResult(resultText)}
        >
          {output.kind === "text" ? (
            <LongText text={output.text} />
          ) : (
            <StructuredValue value={output.value} depth={0} />
          )}
        </Section>
      )}
    </div>
  );
}

function Section({
  label,
  tone,
  copy,
  children,
}: {
  label: string;
  tone?: "error";
  copy?: string;
  children: ReactNode;
}) {
  return (
    <section className="group/section min-w-0">
      <div className="mb-1 flex min-h-7 items-center justify-between gap-2">
        <h4
          className={cn(
            "text-xs font-medium",
            tone === "error" ? "text-destructive" : "text-muted-foreground",
          )}
        >
          {label}
        </h4>
        {copy !== undefined && (
          <CopyButton
            text={copy}
            className="touch:opacity-100 opacity-0 group-focus-within/section:opacity-100 group-hover/section:opacity-100"
          />
        )}
      </div>
      {children}
    </section>
  );
}

function StructuredValue({ value, depth }: { value: unknown; depth: number }) {
  if (Array.isArray(value)) return <ListValue items={value} depth={depth} />;
  if (isRecord(value)) return <FieldList fields={value} depth={depth} />;
  return <ScalarValue value={value} />;
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="text-muted-foreground">{children}</span>;
}

function ScalarValue({ value, inCell = false }: { value: unknown; inCell?: boolean }) {
  const locale = useLocale();
  if (value === null || value === undefined || value === "") return <Muted>—</Muted>;
  if (typeof value === "number") return <span className="tabular-nums">{value}</span>;
  if (typeof value === "boolean") {
    return <span className="text-foreground/80 font-mono text-xs">{String(value)}</span>;
  }
  if (typeof value !== "string") return <Muted>{JSON.stringify(value)}</Muted>;
  const url = webUrl(value);
  if (url !== null) return <WebLink url={url} />;
  const date = readableDate(value, locale);
  if (date !== null) {
    return (
      <time dateTime={value} title={value} className="tabular-nums">
        {date}
      </time>
    );
  }
  if (inCell) {
    const short = value.length > CELL_CHARS ? `${value.slice(0, CELL_CHARS).trimEnd()}…` : value;
    return (
      <span className="break-words" title={short === value ? undefined : value}>
        {short}
      </span>
    );
  }
  if (value.includes("\n") || value.length > 200) return <LongText text={value} />;
  return <span className="break-words">{value}</span>;
}

function WebLink({ url }: { url: URL }) {
  const path = url.pathname === "/" ? "" : url.pathname;
  return (
    <a
      href={url.href}
      target="_blank"
      rel="noopener noreferrer"
      title={url.href}
      className="text-foreground hover:text-foreground/70 inline-flex max-w-full min-w-0 items-center gap-0.5 underline decoration-current/30 underline-offset-2"
    >
      <span className="truncate">
        {url.host}
        <span className="text-muted-foreground">{path}</span>
      </span>
      <ArrowUpRight className="size-3 shrink-0" aria-hidden />
    </a>
  );
}

function MoreButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:min-h-11 mt-1 inline-flex min-h-8 items-center rounded-md px-1 text-xs focus-visible:ring-2 focus-visible:outline-none"
    >
      {children}
    </button>
  );
}

/**
 * Prose a tool returned: drawn as Markdown when it is written in it, folded to
 * its first lines when long. Images stay links - the text came from outside.
 */
function LongText({ text }: { text: string }) {
  const t = useTranslations("chat.tools");
  const [open, setOpen] = useState(false);
  const long = text.length > LONG_TEXT_CHARS || text.split("\n").length > LONG_TEXT_LINES;
  const folded = long && !open;
  return (
    <div className="min-w-0">
      <div className={cn("relative min-w-0", folded && "max-h-60 overflow-hidden")}>
        {MARKDOWN.test(text) ? (
          <div className="text-foreground/90 min-w-0 text-[13px] leading-relaxed">
            <MarkdownContent content={text} inertImages />
          </div>
        ) : (
          <p className="text-foreground/90 text-[13px] leading-relaxed break-words whitespace-pre-wrap">
            {text}
          </p>
        )}
        {folded && (
          <div
            aria-hidden
            className="from-background pointer-events-none absolute inset-x-0 bottom-0 h-14 bg-gradient-to-t to-transparent"
          />
        )}
      </div>
      {long && (
        <MoreButton onClick={() => setOpen(!open)}>
          {open ? t("showLess") : t("showMore")}
        </MoreButton>
      )}
    </div>
  );
}

function FieldList({ fields, depth }: { fields: Fields; depth: number }) {
  const t = useTranslations("chat.tools");
  const [all, setAll] = useState(false);
  const entries = Object.entries(fields);
  if (entries.length === 0) return <Muted>—</Muted>;
  const shown = all ? entries : entries.slice(0, ENTRIES_SHOWN);
  return (
    <div className="min-w-0">
      <dl className="grid min-w-0 grid-cols-1 gap-x-4 gap-y-1 @md:grid-cols-[minmax(6rem,max-content)_minmax(0,1fr)] @md:gap-y-1.5">
        {shown.map(([key, value]) => (
          <Field key={key} name={key} value={value} depth={depth} />
        ))}
      </dl>
      {entries.length > shown.length && (
        <MoreButton onClick={() => setAll(true)}>
          {t("showMoreCount", { count: entries.length - shown.length })}
        </MoreButton>
      )}
    </div>
  );
}

function Field({ name, value, depth }: { name: string; value: unknown; depth: number }) {
  const t = useTranslations("chat.tools");
  // The first level under a result opens by itself; anything deeper waits to be asked.
  const [open, setOpen] = useState(depth === 0);
  const tags = Array.isArray(value) && value.length > 0 && value.every(isTag);
  const nested =
    (Array.isArray(value) && value.length > 0 && !tags) ||
    (isRecord(value) && Object.keys(value).length > 0);

  if (!nested) {
    return (
      <>
        <dt
          className="text-muted-foreground min-w-0 truncate text-xs leading-5 @md:leading-6"
          title={name}
        >
          {fieldLabel(name)}
        </dt>
        <dd className="text-foreground/90 max-@md:mb-1.5 min-w-0 text-[13px] leading-6">
          {tags && Array.isArray(value) ? <Tags items={value} /> : <ScalarValue value={value} />}
        </dd>
      </>
    );
  }
  const count = Array.isArray(value)
    ? value.length
    : isRecord(value)
      ? Object.keys(value).length
      : 0;
  return (
    <div className="col-span-full min-w-0">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="text-muted-foreground hover:text-foreground touch:min-h-11 -ml-1 flex min-h-7 items-center gap-1 rounded-md px-1 text-xs"
      >
        <ChevronRight
          className={cn("size-3 shrink-0 transition-transform", open && "rotate-90")}
          aria-hidden
        />
        <span className="font-medium">{fieldLabel(name)}</span>
        <span>
          · {Array.isArray(value) ? t("itemCount", { count }) : t("fieldCount", { count })}
        </span>
      </button>
      {open && (
        <div className="border-foreground/10 mt-1 mb-1.5 ml-1.5 min-w-0 border-l pl-3">
          <StructuredValue value={value} depth={depth + 1} />
        </div>
      )}
    </div>
  );
}

function Tags({ items }: { items: readonly unknown[] }) {
  return (
    <span className="flex flex-wrap gap-1 py-0.5">
      {items.map((item, index) => (
        <span
          key={index}
          className="bg-muted text-foreground/85 rounded px-1.5 py-px text-xs leading-5"
        >
          {String(item)}
        </span>
      ))}
    </span>
  );
}

function ListValue({ items, depth }: { items: readonly unknown[]; depth: number }) {
  const t = useTranslations("chat.tools");
  const [all, setAll] = useState(false);
  if (items.length === 0) return <Muted>—</Muted>;
  if (items.every(isTag)) return <Tags items={items} />;
  if (items.every(isRecord)) {
    const [only] = items;
    if (items.length === 1 && only !== undefined) return <FieldList fields={only} depth={depth} />;
    if (tableColumns(items).length > 0) return <RecordTable rows={items} />;
  }
  const shown = all ? items : items.slice(0, ITEMS_SHOWN);
  return (
    <div className="min-w-0">
      <ol className="divide-foreground/8 min-w-0 divide-y">
        {shown.map((item, index) => (
          <li key={index} className="min-w-0 py-1.5 first:pt-0 last:pb-0">
            {isScalar(item) ? (
              <span className="text-[13px]">
                <ScalarValue value={item} />
              </span>
            ) : (
              <StructuredValue value={item} depth={depth + 1} />
            )}
          </li>
        ))}
      </ol>
      {items.length > shown.length && (
        <MoreButton onClick={() => setAll(true)}>
          {t("showMoreCount", { count: items.length - shown.length })}
        </MoreButton>
      )}
    </div>
  );
}

/**
 * The columns a list of records reads well in: keys holding a plain value in at
 * least half the rows, in the order they first appear, at most a handful.
 */
export function tableColumns(rows: readonly Fields[]): string[] {
  const counts = new Map<string, number>();
  for (const row of rows) {
    for (const [key, value] of Object.entries(row)) {
      if (isScalar(value)) counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }
  return [...counts.entries()]
    .filter(([, count]) => count * 2 >= rows.length)
    .map(([key]) => key)
    .slice(0, TABLE_COLUMNS);
}

function RecordTable({ rows }: { rows: readonly Fields[] }) {
  const t = useTranslations("chat.tools");
  const [all, setAll] = useState(false);
  const columns = tableColumns(rows);
  const shown = all ? rows : rows.slice(0, ROWS_SHOWN);
  // A narrow result keeps the first few columns; the rest stay a row's details away.
  const more =
    columns.length > NARROW_COLUMNS ||
    rows.some((row) => Object.keys(row).some((key) => !columns.includes(key)));
  return (
    <div className="min-w-0">
      <div className="border-foreground/10 min-w-0 overflow-x-auto rounded-lg border">
        <table className="w-full border-collapse text-left text-[13px]">
          <thead className="bg-foreground/[0.03]">
            <tr>
              {more && (
                <th className="w-8 p-0">
                  <span className="sr-only">{t("rowDetails")}</span>
                </th>
              )}
              {columns.map((column, index) => (
                <th
                  key={column}
                  scope="col"
                  className={cn(
                    "text-muted-foreground px-3 py-1.5 text-xs font-medium whitespace-nowrap",
                    index >= NARROW_COLUMNS && "@max-md:hidden",
                  )}
                >
                  {fieldLabel(column)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, index) => (
              <RecordRow key={index} row={row} columns={columns} more={more} />
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > shown.length && (
        <MoreButton onClick={() => setAll(true)}>
          {t("showMoreCount", { count: rows.length - shown.length })}
        </MoreButton>
      )}
    </div>
  );
}

function RecordRow({
  row,
  columns,
  more,
}: {
  row: Fields;
  columns: readonly string[];
  more: boolean;
}) {
  const t = useTranslations("chat.tools");
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr className="border-foreground/8 border-t align-top">
        {more && (
          <td className="p-0">
            <button
              type="button"
              onClick={() => setOpen(!open)}
              aria-expanded={open}
              aria-label={t("rowDetails")}
              className="text-muted-foreground hover:text-foreground touch:size-11 flex size-8 items-center justify-center"
            >
              <ChevronRight
                className={cn("size-3.5 transition-transform", open && "rotate-90")}
                aria-hidden
              />
            </button>
          </td>
        )}
        {columns.map((column, index) => (
          <td
            key={column}
            className={cn(
              "max-w-[22rem] min-w-[6rem] px-3 py-1.5 leading-5",
              index >= NARROW_COLUMNS && "@max-md:hidden",
            )}
          >
            <ScalarValue value={row[column]} inCell />
          </td>
        ))}
      </tr>
      {open && (
        <tr>
          <td colSpan={columns.length + 1} className="bg-foreground/[0.015] px-3 pt-1 pb-2.5">
            {/* Opened on request, so what it holds opens with it. */}
            <FieldList fields={row} depth={0} />
          </td>
        </tr>
      )}
    </>
  );
}
