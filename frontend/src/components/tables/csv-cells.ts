import { delimiterOf, parseCsv } from "@/lib/csv";
import { MAX_RATING, type CellValue, type ColumnDef, type ColumnTypeName } from "@/types/tables";

/** A CSV cell read as a column's value, or the reason it cannot be one. */
export type CsvCell = { value: CellValue } | { problem: CellProblem };

export type CellProblem =
  | "number"
  | "integer"
  | "rating"
  | "boolean"
  | "date"
  | "datetime"
  | "option"
  | "ambiguousOption"
  | "email"
  | "url"
  | "phone"
  | "link"
  | "computed";

const TRUE = new Set(["true", "yes", "y", "1"]);
const FALSE = new Set(["false", "no", "n", "0"]);
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const ISO_DATETIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/;
// The service's own patterns (`virtual_tables/types.py`), so a file the import
// accepts is one the service stores.
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const URL_PATTERN = /^https?:\/\/[^\s/?#]+[^\s]*$/;
const PHONE = /^\+?[0-9 ().\-/]+$/;
const MIN_PHONE_DIGITS = 5;
const RECORD_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** The longest value a `text` column holds; `MAX_TEXT` in the service. */
const MAX_TEXT = 1000;
/**
 * The types a file's column is tried as, narrowest first: a column of `0` and
 * `1` reads as numbers, not yes/no, since a count is the likelier meaning.
 */
const INFERRED: ColumnTypeName[] = [
  "integer",
  "number",
  "boolean",
  "date",
  "datetime",
  "email",
  "url",
];
/** The column `inferType` reads a value into, as each candidate type in turn. */
const INFER_COLUMN: ColumnDef = {
  id: "",
  label: "",
  type: "text",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};

/**
 * One CSV cell as the value its column stores - the reverse of what an export
 * writes, so a file exported and imported again comes back as it was.
 *
 * An empty cell is no value, left for the column's default. A number may use a
 * decimal comma; a yes/no reads `true`/`false`, `yes`/`no` or `1`/`0`; a select
 * names its options by label or id, several separated by `;`. A leading `'` an
 * export added to keep a spreadsheet from reading a formula is taken off.
 */
export function readCell(column: ColumnDef, raw: string): CsvCell {
  const text = raw.startsWith("'") ? raw.slice(1) : raw;
  const trimmed = text.trim();
  if (trimmed === "") return { value: null };
  switch (column.type) {
    case "user":
    case "agent":
    case "text":
    case "long_text":
    case "rich_text":
      return { value: text };
    case "email":
      return EMAIL.test(trimmed) ? { value: trimmed } : { problem: "email" };
    case "url":
      return URL_PATTERN.test(trimmed) ? { value: trimmed } : { problem: "url" };
    case "phone":
      return PHONE.test(trimmed) && (trimmed.match(/\d/g) ?? []).length >= MIN_PHONE_DIGITS
        ? { value: trimmed }
        : { problem: "phone" };
    case "number":
    case "integer":
    case "rating": {
      const number = Number(trimmed.replace(",", "."));
      if (!Number.isFinite(number)) return { problem: "number" };
      if (column.type !== "number" && !Number.isInteger(number)) return { problem: "integer" };
      if (column.type === "rating" && (number < 1 || number > MAX_RATING)) {
        return { problem: "rating" };
      }
      return { value: number };
    }
    case "boolean": {
      const word = trimmed.toLowerCase();
      if (TRUE.has(word)) return { value: true };
      if (FALSE.has(word)) return { value: false };
      return { problem: "boolean" };
    }
    case "date":
      return ISO_DATE.test(trimmed) && !Number.isNaN(Date.parse(trimmed))
        ? { value: trimmed }
        : { problem: "date" };
    case "datetime": {
      // ISO only, as a file over the background threshold is read on the server,
      // which takes nothing else: a cell must not stop importing as its file grows.
      const iso = ISO_DATETIME.test(trimmed) || ISO_DATE.test(trimmed);
      const when = iso ? Date.parse(trimmed) : Number.NaN;
      return Number.isNaN(when) ? { problem: "datetime" } : { value: new Date(when).toISOString() };
    }
    case "single_select": {
      const option = optionFor(column, trimmed);
      return typeof option === "string" ? { value: option } : { problem: option.problem };
    }
    case "multi_select": {
      const ids = trimmed
        .split(";")
        .map((part) => part.trim())
        .filter(Boolean)
        .map((part) => optionFor(column, part));
      const failed = ids.find((id) => typeof id !== "string");
      return failed === undefined
        ? { value: ids as string[] }
        : { problem: (failed as { problem: CellProblem }).problem };
    }
    case "multi_user":
    case "multi_agent":
    case "link": {
      // The linked records by id, as an API client writes them; an export names
      // them by label, which is for reading, not for linking back.
      const ids = trimmed
        .split(";")
        .map((part) => part.trim())
        .filter(Boolean);
      return ids.every((id) => RECORD_ID.test(id)) ? { value: ids } : { problem: "link" };
    }
    case "lookup":
    case "rollup":
    case "formula":
    case "autonumber":
      return { problem: "computed" };
  }
}

/**
 * The option a cell names, as the background importer reads it
 * (`presentation.match_option`): its id, then a live option's exact label, then
 * the one live label equal ignoring case. Several such labels (`US`, `us`) are
 * refused rather than settled by order, so a file's choices do not change with
 * its size (#3959 review).
 */
function optionFor(column: ColumnDef, name: string): string | { problem: CellProblem } {
  const byId = column.options.find((candidate) => candidate.id === name);
  if (byId) return byId.id;
  const wanted = name.trim();
  const live = column.options.filter((candidate) => !candidate.archived);
  const exact = live.find((candidate) => candidate.label === wanted);
  if (exact) return exact.id;
  const folded = wanted.toLocaleLowerCase();
  const loose = live.filter((candidate) => candidate.label.toLocaleLowerCase() === folded);
  if (loose.length > 1) return { problem: "ambiguousOption" };
  return loose[0]?.id ?? { problem: "option" };
}

/**
 * The type a new table's column gets from a file's values: the narrowest one
 * `readCell` reads every non-empty value as, so the import that follows fails no
 * row on its type. Otherwise text, or long text once a value has a line break or
 * is longer than a text column holds. A datetime has to be written as ISO - a
 * date parser takes far too much for anything else to mean one.
 */
export function inferType(values: string[]): ColumnTypeName {
  const present = values.filter((value) => value.trim() !== "");
  if (present.length === 0) return "text";
  const fits = (type: ColumnTypeName) =>
    present.every(
      (value) =>
        (type !== "datetime" || ISO_DATETIME.test(value.trim())) &&
        "value" in readCell({ ...INFER_COLUMN, type }, value),
    );
  const found = INFERRED.find(fits);
  if (found !== undefined) return found;
  return present.some((value) => value.includes("\n") || value.length > MAX_TEXT)
    ? "long_text"
    : "text";
}

/** A file larger than this is imported in the background: only its head is read here. */
export const BACKGROUND_FROM_BYTES = 10 * 1024 * 1024;
/** How much of a file imported in the background is read first to show and map its columns. */
const HEAD_BYTES = 256 * 1024;
/**
 * The most of its head read for that: a first row of long cells can outrun the
 * first read, which then grows to here before the file is called empty.
 */
const MAX_HEAD_BYTES = 16 * 1024 * 1024;

/** A file read for an import: its header, rows to show, and how its cells are separated. */
export interface CsvRead {
  headers: string[];
  /** Every row that holds anything, or with `whole` false the first ones only. */
  rows: string[][];
  delimiter: "," | ";";
  /** The whole file was read; otherwise it is large and goes to the server to import. */
  whole: boolean;
}

/**
 * A file's header and the rows under it that hold anything; null when none do.
 * A large file is read only as far as its first rows, the last of which may be
 * cut short and is dropped, so a file of gigabytes never has to fit in the tab.
 * The read grows while it holds no whole row yet, up to `MAX_HEAD_BYTES`.
 */
export async function readCsvFile(file: File): Promise<CsvRead | null> {
  const whole = file.size <= BACKGROUND_FROM_BYTES;
  for (let bytes = HEAD_BYTES; ; bytes *= 4) {
    const end = whole ? file.size : Math.min(file.size, bytes);
    const text = await file.slice(0, end).text();
    const [headers, ...rest] = parseCsv(text);
    const toEnd = end >= file.size;
    const rows = (toEnd ? rest : rest.slice(0, -1)).filter((row) =>
      row.some((cell) => cell.trim() !== ""),
    );
    if (headers !== undefined && rows.length > 0)
      return { headers, rows, delimiter: delimiterOf(text.replace(/^\uFEFF/, "")), whole };
    if (toEnd || bytes >= MAX_HEAD_BYTES) return null;
  }
}
