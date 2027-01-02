import { toolLookupName } from "@/lib/tool-identity";
import type { ToolCall } from "@/types";

/** What one turn listed on the platform, by id, and how many there were in all. */
export interface Listing {
  names: Map<string, string | null>;
  total: number;
}

const LISTS: Record<string, "agents" | "routines"> = {
  agenticos_list_agents: "agents",
  agenticos_list_routines: "routines",
};

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function answerOf(call: ToolCall): Record<string, unknown> | null {
  if (call.status !== "completed") return null;
  if (typeof call.result !== "string") return record(call.result);
  try {
    return record(JSON.parse(call.result));
  } catch {
    return null;
  }
}

/** The agents and routines a turn's finished listings answered with. */
export function listedInTurn(
  calls: readonly ToolCall[],
): Partial<Record<"agents" | "routines", Listing>> {
  const found: Partial<Record<"agents" | "routines", Listing>> = {};
  for (const call of calls) {
    const kind = LISTS[toolLookupName(call)];
    const answer = kind && answerOf(call);
    if (!kind || !answer || !Array.isArray(answer.items)) continue;
    const listing = (found[kind] ??= { names: new Map(), total: 0 });
    for (const item of answer.items.map(record)) {
      if (typeof item?.id !== "string") continue;
      listing.names.set(item.id, typeof item.name === "string" ? item.name : null);
    }
    listing.total = Math.max(
      listing.total,
      listing.names.size,
      typeof answer.total === "number" ? answer.total : 0,
    );
  }
  return found;
}

/** A word without its ending, so "Kontroli faktur" still names "Kontrola faktur". */
function stem(word: string): string {
  return word.length > 5 ? word.slice(0, -2) : word;
}

/** Where in an answer a name first comes up; a name it never says goes last. */
export function namedAt(answer: string, name: string): number {
  const wanted = words(name).map(stem);
  const said = words(answer);
  const at =
    wanted.length === 0
      ? -1
      : said.findIndex((_, start) =>
          wanted.every((word, offset) => said[start + offset]?.startsWith(word)),
        );
  return at === -1 ? Infinity : at;
}

function words(text: string): string[] {
  return text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
}

/**
 * Whether an answer names something: its words in a row, each allowed another
 * ending. A model lists far more than it talks about, and a card shows only what
 * the answer is about.
 */
export function namedIn(answer: string, name: string): boolean {
  return namedAt(answer, name) !== Infinity;
}

/** How well each text answers a task written in a person's own words; 0 when it does not. */
export function taskScore(task: string, ...texts: (string | null | undefined)[]): number {
  // Short words are the "and" and "for" of every language, not what a task is about.
  const telling = (text: string) =>
    new Set(
      words(text)
        .filter((word) => word.length > 3)
        .map(stem),
    );
  const about = telling(texts.filter(Boolean).join(" "));
  const asked = telling(task);
  let score = 0;
  for (const word of asked) {
    if ([...about].some((other) => other.startsWith(word) || word.startsWith(other))) score += 1;
  }
  return score;
}
