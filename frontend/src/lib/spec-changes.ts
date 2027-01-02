import type { AgentSpec, CapabilityBindingSpec } from "@/types/agents";

/** Which side of a list a change is on. */
type Moved = { added: string[]; removed: string[] };

/** One difference between two versions, as a person would name it. */
export type SpecChange =
  | { kind: "instructions"; added: string[]; removed: string[] }
  | { kind: "model"; after: string | null }
  | { kind: "budget"; before: number | null; after: number | null }
  | { kind: "capability"; id: string; change: "added" | "removed" | "asks" | "acts" | "settings" }
  | { kind: "linked"; field: LinkedField; added: number; removed: number }
  /** The rest, counted: the whole configuration beside it says which. */
  | { kind: "other"; count: number };

/** What an agent is given by id; a list of ids says nothing, how many moved does. */
export const LINKED_FIELDS = [
  "collection_ids",
  "skill_ids",
  "context_ids",
  "table_bindings",
  "mcp_servers",
  "subagents",
] as const;
export type LinkedField = (typeof LINKED_FIELDS)[number];

const NAMED: ReadonlySet<string> = new Set([
  "instructions",
  "model_profile_id",
  "budget",
  "capabilities",
  // Written by the server on save, never by a person.
  "spec_version",
  ...LINKED_FIELDS,
]);

/** Key order is not a difference, and neither is a field left out rather than null. */
function same(a: unknown, b: unknown): boolean {
  return stable(a) === stable(b);
}

function stable(value: unknown): string {
  return JSON.stringify(value ?? null, (_key, entry: unknown) =>
    entry !== null && typeof entry === "object" && !Array.isArray(entry)
      ? Object.fromEntries(
          Object.entries(entry)
            .filter(([, held]) => held !== null && held !== undefined)
            .sort(([one], [other]) => one.localeCompare(other)),
        )
      : entry,
  );
}

function moved(before: readonly string[], after: readonly string[]): Moved {
  return {
    added: after.filter((entry) => !before.includes(entry)),
    removed: before.filter((entry) => !after.includes(entry)),
  };
}

const lines = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");

/** Whether any of a capability's tools waits for a person. */
function asks(binding: CapabilityBindingSpec): boolean {
  return (
    binding.approval === "required" || Object.values(binding.tool_approval).includes("required")
  );
}

function capabilityChanges(
  before: readonly CapabilityBindingSpec[],
  after: readonly CapabilityBindingSpec[],
): SpecChange[] {
  const on = (bindings: readonly CapabilityBindingSpec[]) =>
    new Map(bindings.filter((entry) => entry.enabled !== false).map((entry) => [entry.id, entry]));
  const was = on(before);
  const is = on(after);
  return [...new Set([...is.keys(), ...was.keys()])].flatMap((id): SpecChange[] => {
    const old = was.get(id);
    const now = is.get(id);
    if (now === undefined) return [{ kind: "capability", id, change: "removed" }];
    if (old === undefined) return [{ kind: "capability", id, change: "added" }];
    if (same(old, now)) return [];
    if (asks(old) !== asks(now))
      return [{ kind: "capability", id, change: asks(now) ? "asks" : "acts" }];
    return [{ kind: "capability", id, change: "settings" }];
  });
}

/**
 * What changed between two specs, most telling first.
 *
 * Every difference is in the list: whatever has no sentence of its own is
 * counted under `other`, so an empty list means the two are the same.
 */
export function specChanges(before: AgentSpec, after: AgentSpec): SpecChange[] {
  const out: SpecChange[] = capabilityChanges(before.capabilities, after.capabilities);
  if (before.instructions !== after.instructions)
    out.push({
      kind: "instructions",
      ...moved(lines(before.instructions), lines(after.instructions)),
    });
  if (!same(before.model_profile_id, after.model_profile_id))
    out.push({ kind: "model", after: after.model_profile_id ?? null });
  const limit = (spec: AgentSpec) => spec.budget?.monthly_usd ?? null;
  let other = 0;
  if (limit(before) !== limit(after))
    out.push({ kind: "budget", before: limit(before), after: limit(after) });
  else if (!same(before.budget, after.budget)) other += 1;
  for (const field of LINKED_FIELDS) {
    const ids = (spec: AgentSpec) => (spec[field] ?? []).map(stable);
    const { added, removed } = moved(ids(before), ids(after));
    if (added.length + removed.length > 0)
      out.push({ kind: "linked", field, added: added.length, removed: removed.length });
  }
  const was: Record<string, unknown> = { ...before };
  const is: Record<string, unknown> = { ...after };
  for (const key of new Set([...Object.keys(was), ...Object.keys(is)]))
    if (!NAMED.has(key) && !same(was[key], is[key])) other += 1;
  // A disabled capability edited while it is off changes nothing the agent does.
  if (out.length === 0 && other === 0 && !same(before.capabilities, after.capabilities)) other = 1;
  if (other > 0) out.push({ kind: "other", count: other });
  return out;
}
