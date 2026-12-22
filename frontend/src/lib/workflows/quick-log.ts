/**
 * A quick log's message template: its references, which of them are refused, and
 * how a line renders. Mirrors `backend/app/workflows/graph/quick_log.py`, so the
 * editor's preview reads the way the written line will.
 */

/** A reference as the server reads it: `{{name}}` or `{{a.b}}`. */
const REFERENCE = /\{\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)\s*\}\}/g;

/** What of a failed step's error a message may read. */
const ERROR_FIELDS = ["code", "message"];

/** Names a message reads from the platform, not from the step's output fields. */
export const QUICK_LOG_RESERVED = ["step", "outcome", "output", "input", "error"] as const;

/** Every reference in `message` as its path, in order. */
export function quickLogReferences(message: string): string[][] {
  return [...message.matchAll(REFERENCE)].map((match) => (match[1] as string).split("."));
}

/** Whether a message may not read `path`: anything of `error` but itself, its code and message. */
export function refusedQuickLogReference(path: readonly string[]): boolean {
  return (
    path[0] === "error" &&
    !(path.length === 1 || (path.length === 2 && ERROR_FIELDS.includes(path[1] as string)))
  );
}

/**
 * The first reference of `message` that names nothing, as it is written, or null.
 * An error reference the server refuses always counts. `output.<path>` and a bare path
 * count when `fields` - the step's known output paths - lacks it and anything it reads
 * into; `input.<path>` is checked the same way against `inputFields`. With a list null
 * the step's fields are not known, so none of that kind is flagged.
 */
export function firstUnknownReference(
  message: string,
  fields: readonly string[] | null,
  inputFields: readonly string[] | null = null,
): string | null {
  const unknown = (path: readonly string[], known: readonly string[] | null) => {
    if (known === null) return false;
    const dotted = path.join(".");
    return !known.some((field) => dotted === field || dotted.startsWith(`${field}.`));
  };
  for (const match of message.matchAll(REFERENCE)) {
    const path = (match[1] as string).split(".");
    if (refusedQuickLogReference(path)) return match[0];
    const root = path[0] as string;
    if (root === "output" || root === "input") {
      if (path.length > 1 && unknown(path.slice(1), root === "output" ? fields : inputFields)) {
        return match[0];
      }
      continue;
    }
    if ((QUICK_LOG_RESERVED as readonly string[]).includes(root)) continue;
    if (unknown(path, fields)) return match[0];
  }
  return null;
}

/** A value as text: a string as it is, nothing as empty, anything else as compact JSON. */
