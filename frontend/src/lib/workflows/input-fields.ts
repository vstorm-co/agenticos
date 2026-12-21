import type { JsonSchema, Port } from "./types";

/**
 * The typed fields a "Manual or API" trigger may declare - the client mirror of
 * `app/workflows/nodes/core_input/_handler.py`.
 *
 * Declared fields are the run's contract: a run is refused at the start when its
 * input does not fit them, the Run dialog asks for each one by name, and a later
 * step binds `payload.<field>` knowing its type. A trigger with none takes any
 * JSON object, as it always has.
 */

export const INPUT_FIELD_TYPES = [
  "text",
  "string_list",
  "number",
  "integer",
  "boolean",
  "date",
  "choice",
  "file",
  "files",
] as const;

export type InputFieldType = (typeof INPUT_FIELD_TYPES)[number];

/**
 * The types whose value is a file (#3712): an App task supplies one, and the Start a
 * run dialog uploads one with the run. A public form has nowhere to keep one.
 */
export const FILE_FIELD_TYPES: readonly InputFieldType[] = ["file", "files"];

/** The most files one `files` field takes - `MAX_FIELD_FILES`. */
export const MAX_FIELD_FILES = 20;

export function isFileField(field: Pick<InputField, "type">): boolean {
  return FILE_FIELD_TYPES.includes(field.type);
}

/**
 * Whether a form's public page fills the field from its own address - the query
 * parameter of the field's name: `prefill` into the box, `hidden` without one.
 */
export const FROM_LINK = ["never", "prefill", "hidden"] as const;

export type FromLink = (typeof FROM_LINK)[number];

export interface InputField {
  name: string;
  label: string | null;
  type: InputFieldType;
  required: boolean;
  description: string | null;
  options: string[];
  from_link: FromLink;
}

/** What a field's name must look like: a path segment a binding can name. */
export const FIELD_NAME = /^[a-z][a-z0-9_]{0,63}$/;

/** The most fields one trigger declares - `MAX_FIELDS`. */
export const MAX_FIELDS = 50;

/** The most options one choice offers - `MAX_OPTIONS`. */
export const MAX_OPTIONS = 50;

function isInputFieldType(value: unknown): value is InputFieldType {
  return typeof value === "string" && (INPUT_FIELD_TYPES as readonly string[]).includes(value);
}

function fromLinkOf(value: unknown): FromLink {
  return FROM_LINK.find((mode) => mode === value) ?? "never";
}

function textOrNull(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** The portable JSON Schema contract a trigger declares; simple fields stay separate. */
export function inputSchemaOf(config: Record<string, unknown>): JsonSchema | null {
  const schema = config["input_schema"];
  return typeof schema === "object" && schema !== null && !Array.isArray(schema)
    ? (schema as JsonSchema)
    : null;
}

/** The fields a trigger's config declares, in order - entries of no known shape skipped. */
export function inputFieldsOf(config: Record<string, unknown>): InputField[] {
  const fields = config["fields"];
  if (!Array.isArray(fields)) return [];
  return fields.flatMap((entry: unknown): InputField[] => {
    if (typeof entry !== "object" || entry === null) return [];
    const field = entry as Record<string, unknown>;
    const name = field["name"];
    const type = field["type"];
    if (typeof name !== "string" || !isInputFieldType(type)) return [];
    const options = Array.isArray(field["options"])
      ? field["options"].filter((option): option is string => typeof option === "string")
      : [];
    return [
      {
        name,
        label: textOrNull(field["label"]),
        type,
        required: field["required"] !== false,
        description: textOrNull(field["description"]),
        options,
        from_link: fromLinkOf(field["from_link"]),
      },
    ];
  });
}

/** The words a field is shown under: its label, or its name. */
export function fieldCaption(field: Pick<InputField, "name" | "label">): string {
  return field.label ?? field.name;
}

const JSON_TYPE: Record<InputFieldType, string> = {
  text: "string",
  string_list: "array",
  number: "number",
  integer: "integer",
  boolean: "boolean",
  date: "string",
  choice: "string",
  file: "object",
  files: "array",
};

/** A file reference, as an App task puts one in a run's input. */
const FILE_REF: JsonSchema = {
  type: "object",
  properties: {
    kind: { const: "file" },
    file_id: { type: "string", format: "uuid" },
    content_type: { type: "string" },
    byte_size: { type: "integer" },
  },
  required: ["kind", "file_id", "content_type", "byte_size"],
};

/**
 * The JSON Schema of one field as the backend's generated model emits it: the
 * value's own type, or that or `null` when the field may be left out.
 */
function fieldSchema(field: InputField): JsonSchema {
  const own: JsonSchema = field.type === "file" ? { ...FILE_REF } : { type: JSON_TYPE[field.type] };
  if (field.type === "string_list") own["items"] = { type: "string" };
  if (field.type === "files") own["items"] = FILE_REF;
  const title = fieldCaption(field);
  return field.required
    ? { ...own, title }
    : { anyOf: [own, { type: "null" }], default: null, title };
}

/** The shape `payload` has when a trigger declares `fields`. */
export function payloadSchema(fields: readonly InputField[]): JsonSchema {
  return {
    type: "object",
    title: "Payload",
    additionalProperties: false,
    properties: Object.fromEntries(fields.map((field) => [field.name, fieldSchema(field)])),
    required: fields.filter((field) => field.required).map((field) => field.name),
  };
}

/**
 * The trigger's `out` port with `payload` typed by its declared fields, or the
 * port unchanged when it declares none - its payload is then any object.
 */
export function typedPayloadPort(port: Port, fields: readonly InputField[]): Port {
  const schema = port.schema;
  if (fields.length === 0 || schema === null || port.kind !== "output") return port;
  const properties = (schema["properties"] ?? {}) as Record<string, JsonSchema>;
  return {
    ...port,
    schema: { ...schema, properties: { ...properties, payload: payloadSchema(fields) } },
  };
}

/** A value the Run form holds for one field: typed text, or a switch's state. */
export type FormValue = string | boolean;

/** Each field's starting value in the Run form: off for a switch, empty otherwise. */
export function initialValues(fields: readonly InputField[]): Record<string, FormValue> {
  return Object.fromEntries(
    fields.map((field) => [field.name, field.type === "boolean" ? false : ""]),
  );
}

/**
 * The Run form's values for an input a run had before: the inverse of
 * `runInputFrom`. A file field is never filled - a reference names one run's
 * file - and a value of the wrong type for its field is left out rather than
 * shown as something it is not. So is a list the form's lines cannot give back
 * as it was: an item that is empty, spans lines or has spaces around it.
 */
export function formValuesFrom(
  fields: readonly InputField[],
  input: Readonly<Record<string, unknown>>,
): Record<string, FormValue> {
  const values: Record<string, FormValue> = {};
  for (const field of fields) {
    const value = input[field.name];
    if (isFileField(field)) continue;
    switch (field.type) {
      case "boolean":
        if (typeof value === "boolean") values[field.name] = value;
        break;
      case "number":
      case "integer":
        if (typeof value === "number" && Number.isFinite(value)) values[field.name] = String(value);
        break;
      case "string_list":
        if (
          Array.isArray(value) &&
          value.every(
            (item) =>
              typeof item === "string" &&
              item !== "" &&
              item === item.trim() &&
              !item.includes("\n"),
          )
        )
          values[field.name] = value.join("\n");
        break;
      default:
        if (typeof value === "string") values[field.name] = value;
    }
  }
  return values;
}

/** A page address's query, as Next.js hands a page its `searchParams`. */
export type LinkQuery = Readonly<Record<string, string | string[] | undefined>>;

const LINK_TRUE = new Set(["true", "1", "yes", "on"]);

/**
 * The values a form's link fills in: for each field that takes one, the query
 * parameter of its name. A list takes the parameter repeated, one item each. A
 * hidden value that would not fit its field is left out rather than sent: the
 * visitor has no box to correct it in, and the field is optional by rule.
 */
export function linkedValues(
  fields: readonly InputField[],
  query: LinkQuery,
): Record<string, FormValue> {
  const values: Record<string, FormValue> = {};
  for (const field of fields) {
    if (
      isFileField(field) ||
      fromLinkOf(field.from_link) === "never" ||
      !Object.hasOwn(query, field.name)
    )
      continue;
    const raw = query[field.name];
    if (raw === undefined) continue;
    const all = typeof raw === "string" ? [raw] : raw;
    const first = all[0];
    if (first === undefined) continue;
    const value: FormValue =
      field.type === "boolean"
        ? LINK_TRUE.has(first.trim().toLowerCase())
        : field.type === "string_list"
          ? all.join("\n")
          : first;
    if (field.from_link === "hidden") {
      const fits = fieldValue(field, value, undefined);
      if (fits !== null && "problem" in fits) continue;
    }
    values[field.name] = value;
  }
  return values;
}

/** Why a field's value cannot start the run. */
export type FieldProblem =
  "required" | "number" | "integer" | "date" | "choice" | "invalid" | "file" | "chooseFile";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function isIsoDate(text: string): boolean {
  if (!ISO_DATE.test(text)) return false;
  const parsed = new Date(`${text}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(text);
}

/** One field's value as the run's input holds it, or why it cannot be. */
function fieldValue(
  field: InputField,
  value: FormValue,
  files: Readonly<Record<string, readonly File[]>> | undefined,
): { value: unknown } | { problem: FieldProblem } | null {
  if (typeof value === "boolean") return { value };
  // A file goes with the run as an upload, never in its input; without uploads only
  // an App task can stage one.
  if (isFileField(field)) {
    if ((files?.[field.name]?.length ?? 0) > 0 || !field.required) return null;
    return { problem: files === undefined ? "file" : "chooseFile" };
  }
  const text = value.trim();
  if (text === "") return field.required ? { problem: "required" } : null;
  switch (field.type) {
    case "string_list":
      return {
        value: text
          .split("\n")
          .map((line) => line.trim())
          .filter((line) => line !== ""),
      };
    case "number": {
      const number = Number(text);
      return Number.isFinite(number) ? { value: number } : { problem: "number" };
    }
    case "integer": {
      const number = Number(text);
      return Number.isSafeInteger(number) ? { value: number } : { problem: "integer" };
    }
    case "date":
      return isIsoDate(text) ? { value: text } : { problem: "date" };
    case "choice":
      return field.options.includes(text) ? { value: text } : { problem: "choice" };
    default:
      return { value: text };
  }
}

/**
 * The run's input from the Run form, typed the way the trigger declares it, or
 * what is wrong with each field that cannot start the run. An optional field
 * left empty is left out. `files` are the files chosen for file fields where the
 * form uploads them; a required file field needs one.
 */
export function runInputFrom(
  fields: readonly InputField[],
  values: Readonly<Record<string, FormValue>>,
  files?: Readonly<Record<string, readonly File[]>>,
): { input: Record<string, unknown> } | { problems: Record<string, FieldProblem> } {
  const input: Record<string, unknown> = {};
  const problems: Record<string, FieldProblem> = {};
  for (const field of fields) {
    const result = fieldValue(
      field,
      values[field.name] ?? (field.type === "boolean" ? false : ""),
      files,
    );
    if (result === null) continue;
    if ("problem" in result) problems[field.name] = result.problem;
    else input[field.name] = result.value;
  }
  return Object.keys(problems).length > 0 ? { problems } : { input };
}

/** The server's refusal kind for one answer, as the field problem it names. */
function problemOfType(type: string, field: InputField): FieldProblem {
  if (type === "file_not_supplied") return "file";
  if (type === "missing") return isFileField(field) ? "file" : "required";
  if (type.startsWith("int_")) return "integer";
  if (type.startsWith("float_") || type.startsWith("decimal_")) return "number";
  if (type.startsWith("date_")) return "date";
  if (type === "literal_error" || type === "enum") return "choice";
  if (type === "value_error") {
    // A date and a choice are checked by validators that raise a plain ValueError.
    if (field.type === "date") return "date";
    if (field.type === "choice") return "choice";
  }
  return "invalid";
}

/**
 * What the server refused in a form submission, per field, from its
 * `details.problems`: `{field, message, type}` entries, `type` being the validator's
 * own error type. `changed` is set when it refused an answer this form does not ask
 * for - the form was edited since the visitor opened it. Entries of no readable shape
 * are skipped; the submitted value is never in them.
 */
export function serverFieldProblems(
  problems: unknown,
  fields: readonly InputField[],
): { problems: Record<string, FieldProblem>; changed: boolean } {
  const marked: Record<string, FieldProblem> = {};
  let changed = false;
  if (!Array.isArray(problems)) return { problems: marked, changed };
  for (const entry of problems) {
    if (typeof entry !== "object" || entry === null) continue;
    const { field: path, type } = entry as { field?: unknown; type?: unknown };
    if (typeof path !== "string") continue;
    const declared = fields.find((candidate) => candidate.name === path.split(".")[0]);
    // An answer the form does not ask for is a form edited since it was opened; any other
    // refusal naming no field of it (the whole payload not storable) is not.
    if (declared === undefined) {
      changed ||= type === "extra_forbidden" || type === "missing";
      continue;
    }
    marked[declared.name] = typeof type === "string" ? problemOfType(type, declared) : "invalid";
  }
  return { problems: marked, changed };
}
