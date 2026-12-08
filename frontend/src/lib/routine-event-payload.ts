import { bindingFieldPath } from "@/lib/workflows/types";

export const MAX_EVENT_PAYLOAD_FIELDS = 20;
const MAX_EVENT_PAYLOAD_PATH_LENGTH = 256;

type JsonScalar = string | number | boolean | null;

export interface EventPayloadSampleField {
  path: string;
  sampleValue?: JsonScalar;
}

/** The body is the pointer root. Objects and arrays contribute only their scalar leaves. */
export function eventPayloadSampleFields(body: Record<string, unknown>): EventPayloadSampleField[] {
  const fields: EventPayloadSampleField[] = [];
  function walk(value: unknown, path: string) {
    if (Array.from(path).length > MAX_EVENT_PAYLOAD_PATH_LENGTH) return;
    if (
      value === null ||
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    ) {
      fields.push({ path, sampleValue: value });
    } else if (typeof value === "object") {
      for (const [name, child] of Object.entries(value as Record<string, unknown>)) {
        if (!name.includes("\x00")) walk(child, `${path}/${bindingFieldPath([name])}`);
      }
    }
  }
  walk(body, "");
  return fields;
}
