/** What a run started from the console records as having started it - `WorkflowRunTrigger.API`. */
const CONSOLE_TRIGGER = "api";

/**
 * The output a "Manual or API" trigger gives for `input` in a run the console
 * starts: pinned on the trigger, it stands in for that run's input.
 */
export function triggerPin(input: Record<string, unknown>): Record<string, unknown> {
  return { payload: input, triggered_by: CONSOLE_TRIGGER };
}

/** The input a trigger's pinned output stands for, or null when it is not a `{payload}` object. */
export function keptInput(
  pin: Record<string, unknown> | null | undefined,
): Record<string, unknown> | null {
  const payload = pin?.["payload"];
  return typeof payload === "object" && payload !== null && !Array.isArray(payload)
    ? (payload as Record<string, unknown>)
    : null;
}

/** Whether a file reference - one run's file - is anywhere in `value`. */
export function holdsFileRef(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(holdsFileRef);
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  if (record["kind"] === "file" && typeof record["file_id"] === "string") return true;
  return Object.values(record).some(holdsFileRef);
}
