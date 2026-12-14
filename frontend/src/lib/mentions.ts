/**
 * The `@` in the composer: where a mention is being typed, and what matches it (#2189).
 *
 * Pure, so the composer's behaviour is tested without a textarea.
 */

import type { MentionKind, Mentionable } from "@/types/mention";

/** The server refuses messages above this limit (agent_chat.MAX_MENTIONS). */
export const MAX_MENTIONS = 10;

/**
 * The order the menu groups them in: people and agents first, as who a message
 * is for; then what the agent reads and works in; and last its capabilities and
 * skills, the longest lists and the least often named.
 */
export const MENTION_KIND_ORDER: readonly MentionKind[] = [
  "member",
  "participant",
  "agent",
  "mcp",
  "collection",
  "context",
  "conversation",
  "project",
  "capability",
  "skill",
];

/** Kinds shown a few at a time until something is typed: there are dozens of each. */
const SHORTLISTED: ReadonlySet<MentionKind> = new Set(["capability", "skill"]);
const SHORTLIST_SIZE = 3;

/** A mention being typed: where its `@` is, and what follows it. */
export interface MentionQuery {
  start: number;
  query: string;
}

/**
 * The mention being typed at the caret, if any.
 *
 * An `@` opening the text or following whitespace, then up to 40 characters with
 * no whitespace or second `@` - so an address like `ann@example.com` is never one.
 */
export function mentionAt(text: string, caret: number): MentionQuery | null {
  const before = text.slice(0, caret);
  if (!/(^|\s)@[^\s@]{0,40}$/.test(before)) return null;
  const start = before.lastIndexOf("@");
  return { start, query: before.slice(start + 1) };
}

/** A name as typed against: case, spaces, `_` and `-` do not count, so `websearc` finds `web_search`. */
function folded(text: string): string {
  return text.toLowerCase().replace(/[\s_-]+/g, "");
}

/**
 * Everything that matches - the menu scrolls - grouped by kind and ranked by how
 * the name starts. What is already picked stays offered: naming it twice is the
 * person's choice, and a menu that loses a row on use reads as broken.
 */
export function matching(items: readonly Mentionable[], query: string): Mentionable[] {
  const needle = folded(query);
  const rank = (item: Mentionable) => {
    const name = folded(item.name);
    if (name.startsWith(needle)) return 0;
    return name.includes(needle) ? 1 : 2;
  };
  return items
    .filter((item) => rank(item) < 2)
    .sort(
      (left, right) =>
        MENTION_KIND_ORDER.indexOf(left.kind) - MENTION_KIND_ORDER.indexOf(right.kind) ||
        rank(left) - rank(right),
    );
}

/**
 * What the menu shows for `query`: every match once something is typed, and
 * before that only the first few capabilities and skills, with how many more
 * of each typing would find.
 */
export function shortlisted(
  items: readonly Mentionable[],
  query: string,
): { items: Mentionable[]; more: Partial<Record<MentionKind, number>> } {
  const matched = matching(items, query);
  if (query.trim()) return { items: matched, more: {} };
  const shown = new Map<MentionKind, number>();
  const more: Partial<Record<MentionKind, number>> = {};
  const kept = matched.filter((item) => {
    if (!SHORTLISTED.has(item.kind)) return true;
    const count = (shown.get(item.kind) ?? 0) + 1;
    shown.set(item.kind, count);
    if (count <= SHORTLIST_SIZE) return true;
    more[item.kind] = (more[item.kind] ?? 0) + 1;
    return false;
  });
  return { items: kept, more };
}

/** What the composer writes for a picked mention, and what it looks for to keep it. */
export function mentionToken(item: Mentionable): string {
  return `@${item.name}`;
}

/**
 * The typed `@query` replaced by the mention's token and one space, and where the
 * caret goes: after that space, so the next word is not read as more of the name.
 */
export function insertMention(
  text: string,
  at: MentionQuery,
  item: Mentionable,
): { text: string; caret: number } {
  const token = `${mentionToken(item)} `;
  const rest = text.slice(at.start + 1 + at.query.length).replace(/^ /, "");
  return { text: text.slice(0, at.start) + token + rest, caret: at.start + token.length };
}

/** One run of a message: plain text, or a picked mention's token. */
export interface MentionSegment {
  text: string;
  item?: Mentionable;
}

function escaped(name: string): string {
  return name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** `@name` where an `@` opens the text or follows whitespace, ending at a non-word. */
function tokenPattern(names: readonly string[]): RegExp {
  return new RegExp(`(^|\\s)@(${names.map(escaped).join("|")})(?=$|[^\\p{L}\\p{N}_])`, "gu");
}

/** Whether `text` still names `name` as a whole token: `@Anna` does not name `Ann`. */
export function hasMentionToken(text: string, name: string): boolean {
  return tokenPattern([name]).test(text);
}

/**
 * The text cut at each picked mention's token - `@Notion` where an `@` opens the
 * text or follows whitespace, and nothing but punctuation or space comes after.
 * Longer names first, so `@Notion Work` is not read as `@Notion` and a stray word.
 */
export function mentionSegments(text: string, picked: readonly Mentionable[]): MentionSegment[] {
  if (picked.length === 0) return text ? [{ text }] : [];
  const byName = new Map(picked.map((item) => [item.name, item]));
  const names = [...byName.keys()].sort((left, right) => right.length - left.length);
  const pattern = tokenPattern(names);
  const segments: MentionSegment[] = [];
  let cursor = 0;
  for (const match of text.matchAll(pattern)) {
    const start = match.index + match[1]!.length;
    if (start > cursor) segments.push({ text: text.slice(cursor, start) });
    const name = match[2]!;
    segments.push({ text: `@${name}`, item: byName.get(name) });
    cursor = start + 1 + name.length;
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor) });
  return segments;
}

/** The picked mentions whose token is still in the text: deleting `@Notion` unpicks it. */
export function stillMentioned(text: string, picked: readonly Mentionable[]): Mentionable[] {
  const present = new Set(
    mentionSegments(text, picked).flatMap((segment) => (segment.item ? [segment.item] : [])),
  );
  return picked.filter((item) => present.has(item));
}
