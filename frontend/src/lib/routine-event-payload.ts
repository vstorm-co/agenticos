type JsonScalar = string | number | boolean | null;

const MAX_EVENT_REFERENCE_LENGTH = 256;

export interface EventPayloadSampleField {
  reference: string;
  sampleValue: JsonScalar;
}

/** Object keys use dot or quoted bracket notation. Only arrays contribute numeric indexes. */
export function eventPayloadSampleFields(body: Record<string, unknown>): EventPayloadSampleField[] {
  const fields: EventPayloadSampleField[] = [];
  function walk(value: unknown, reference: string) {
    if (Array.from(reference).length > MAX_EVENT_REFERENCE_LENGTH) return;
    if (
      value === null ||
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    ) {
      fields.push({ reference, sampleValue: value });
    } else if (Array.isArray(value)) {
      value.forEach((child, index) => walk(child, `${reference}[${index}]`));
    } else if (typeof value === "object") {
      for (const [name, child] of Object.entries(value as Record<string, unknown>)) {
        if (name.includes("\x00")) continue;
        const part = /^[A-Za-z_][A-Za-z0-9_]*$/.test(name)
          ? `${reference ? "." : ""}${name}`
          : `[${JSON.stringify(name)}]`;
        walk(child, reference + part);
      }
    }
  }
  walk(body, "");
  return fields;
}
