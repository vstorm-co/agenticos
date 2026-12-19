import { isNumeric } from "./column-type-icon";
import { systemCellValue } from "@/lib/table-system-columns";
import type { CellValue, ColumnDef, RecordRead } from "@/types/tables";

/** What a grid's footer can work out for one column. */
export const AGGREGATE_KINDS = [
  "count",
  "empty",
  "filled",
  "checked",
  "unchecked",
  "sum",
  "average",
  "min",
  "max",
] as const;
export type AggregateKind = (typeof AGGREGATE_KINDS)[number];

const EVERY_COLUMN: readonly AggregateKind[] = ["count", "empty", "filled"];
const YES_NO: readonly AggregateKind[] = [...EVERY_COLUMN, "checked", "unchecked"];
const NUMBERS: readonly AggregateKind[] = [...EVERY_COLUMN, "sum", "average", "min", "max"];

/** The aggregates a column offers: arithmetic only where its cells hold numbers. */
export function aggregatesFor(column: ColumnDef): readonly AggregateKind[] {
  if (column.system) return EVERY_COLUMN;
  if (column.type === "boolean") return YES_NO;
  return isNumeric(column.type) ? NUMBERS : EVERY_COLUMN;
}

/**
 * What an aggregate works out to. A tally is a count of rows whatever the
 * column holds; a number is in the column's own terms and reads like its cells.
 * `null` is a number aggregate with no numbers to work over - an average of
 * nothing is not 0.
 */
export type AggregateResult = { tally: number } | { number: number | null };

function cellOf(column: ColumnDef, record: RecordRead): CellValue {
  return column.system
    ? systemCellValue(column.system, record)
    : (record.values[column.id] ?? null);
}

function isEmpty(value: CellValue): boolean {
  if (value === null) return true;
  if (typeof value === "string") return value.trim() === "";
  return Array.isArray(value) && value.length === 0;
}

/** How many fraction digits `value`'s shortest form needs: `1.5e-7` needs 8. */
function fractionDigits(value: number): number {
  const [mantissa = "", exponent] = String(Math.abs(value)).split("e");
  const decimals = mantissa.split(".")[1]?.length ?? 0;
  return Math.max(0, decimals - Number(exponent ?? 0));
}

/** The most digits `toFixed` takes. */
const MAX_PLACES = 100;

/**
 * Rounded to `places` digits, so binary floating point never shows through: the
 * sum of 0.1 and 0.2 is 0.3, as the cells it was worked out from read.
 */
function rounded(value: number, places: number): number {
  return Number(value.toFixed(Math.min(places, MAX_PLACES)));
}

/** An average keeps at least this many digits, so 10 / 3 reads 3.33 rather than 3. */
const AVERAGE_PLACES = 2;

/**
 * One column's aggregate over `records` - the rows the grid holds, which is
 * what the caller has to say when that is not every matching record.
 *
 * Empty is what reads as a blank cell: no value, only whitespace, or a list
 * with nothing in it. Unchecked is every row that is not ticked, blank ones
 * included, since a blank yes/no draws the same empty box. Arithmetic reads
 * only the numbers a column holds - a rollup that works out a date has none -
 * and skips blank cells, the way a spreadsheet's AVERAGE does.
 */
export function aggregate(
  column: ColumnDef,
  records: readonly RecordRead[],
  kind: AggregateKind,
): AggregateResult {
  const values = records.map((record) => cellOf(column, record));
  switch (kind) {
    case "count":
      return { tally: values.length };
    case "empty":
      return { tally: values.filter(isEmpty).length };
    case "filled":
      return { tally: values.filter((value) => !isEmpty(value)).length };
    case "checked":
      return { tally: values.filter((value) => value === true).length };
    case "unchecked":
      return { tally: values.filter((value) => value !== true).length };
  }
  const numbers = values.filter((value): value is number => typeof value === "number");
  if (numbers.length === 0) return { number: kind === "sum" ? 0 : null };
  const places = Math.max(...numbers.map(fractionDigits));
  const sum = numbers.reduce((total, value) => total + value, 0);
  switch (kind) {
    case "sum":
      return { number: rounded(sum, places) };
    case "average":
      return { number: rounded(sum / numbers.length, Math.max(places, AVERAGE_PLACES)) };
    case "min":
      return { number: Math.min(...numbers) };
    case "max":
      return { number: Math.max(...numbers) };
  }
}
