import { parseDocument } from "yaml";

export interface WikiPage {
  path: string;
  title: string;
  aliases: string[];
  tags: string[];
  /** `quote` is the line the link stands in, `""` when it says nothing more than the link. */
  links: { target: string; relative: boolean; quote: string }[];
  /** How the file opens, for its picture; `""` for a file that is only linked to. */
  excerpt: string;
  invalidFrontmatter: boolean;
  linksTruncated: boolean;
  metadataTruncated: boolean;
}

export interface WikiGraph {
  pages: WikiPage[];
  relationshipsTruncated: boolean;
  metadataTruncated: boolean;
  edges: { source: string; target: string; quote: string }[];
  unresolved: { source: string; target: string; reason: "missing" | "ambiguous" }[];
}

/** Enough for a card's first lines. */
const EXCERPT = 500;
/** Around a link: the words that say why it is there. */
const QUOTE = { before: 80, after: 120 } as const;

export const WIKI_RELATION_LIMITS = { page: 256, graph: 2048 } as const;

export const WIKI_METADATA_LIMITS = { page: 128, graph: 4096 } as const;

function* strings(value: unknown): Generator<string, void, unknown> {
  if (typeof value === "string") yield value;
  else if (Array.isArray(value)) {
    for (const item of value) if (typeof item === "string") yield item;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Canonical, workspace-relative names only; never resolves a URL or leaves the root. */
export function wikiPath(path: string): string | null {
  const parts: string[] = [];
  for (const part of path.replaceAll("\\", "/").split("/")) {
    if (part === "..") {
      if (parts.length === 0) return null;
      parts.pop();
    } else if (part !== "." && part !== "") parts.push(part);
  }
  return parts.join("/");
}

function targetName(value: string): string | null {
  let name = value
    .trim()
    .replace(/^\[\[|\]\]$/g, "")
    .split("|")[0]
    ?.split("#")[0]
    ?.trim();
  if (!name || /^[a-z][a-z\d+.-]*:/i.test(name) || name.startsWith("//")) return null;
  try {
    name = decodeURIComponent(name);
  } catch {
    return null;
  }
  // Encoded schemes and separators are untrusted too. No file read uses a link target.
  return /^[a-z][a-z\d+.-]*:/i.test(name) || name.startsWith("//") ? null : name;
}

/** Strip examples in bounded passes; backreference regexes can retry at every backtick. */
function relationshipProse(body: string): string {
  let fence: { marker: string; length: number } | null = null;
  const lines: string[] = [];
  for (const line of body.split("\n")) {
    const delimiter = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (fence) {
      if (
        delimiter &&
        delimiter[1]?.[0] === fence.marker &&
        delimiter[1].length >= fence.length &&
        !delimiter[2]?.trim()
      )
        fence = null;
      lines.push("");
    } else if (delimiter && !(delimiter[1]?.[0] === "`" && delimiter[2]?.includes("`"))) {
      fence = { marker: delimiter[1]?.[0] ?? "", length: delimiter[1]?.length ?? 0 };
      lines.push("");
    } else lines.push(line);
  }
  const text = lines.join("\n");
  const nextRun = new Map<number, number>();
  const lastByLength = new Map<number, number>();
  const runs = [...text.matchAll(/`+/g)];
  for (const run of runs.reverse()) {
    const next = lastByLength.get(run[0].length);
    if (next !== undefined) nextRun.set(run.index, next + run[0].length);
    lastByLength.set(run[0].length, run.index);
  }
  const parts: string[] = [];
  let kept = 0;
  for (let i = 0; i < text.length;) {
    let end: number | undefined;
    if (text.startsWith("<!--", i)) {
      const close = text.indexOf("-->", i + 4);
      end = close < 0 ? text.length : close + 3;
    } else if (text[i] === "`") {
      end = nextRun.get(i);
      if (end === undefined) {
        do {
          i++;
        } while (text[i] === "`");
        continue;
      }
    } else if (text[i] === "\\") {
      i += 2;
      continue;
    }
    if (end !== undefined) {
      parts.push(text.slice(kept, i), "\n");
      kept = end;
      i = end;
    } else i++;
  }
  parts.push(text.slice(kept));
  return parts.join("");
}

function isEscaped(text: string, index: number): boolean {
  let slashes = 0;
  for (let i = index - 1; text[i] === "\\"; i--) slashes++;
  return slashes % 2 === 1;
}

/** Consume each attempted destination once, including malformed nested parentheses. */
function markdownDestination(text: string, start: number): { next: number; target?: string } {
  let cursor = start + 1;
  while (/\s/.test(text[cursor] ?? "") && cursor < text.length) cursor++;
  const angle = text[cursor] === "<";
  if (angle) cursor++;
  const begin = cursor;
  let depth = 0;
  for (; cursor < text.length; cursor++) {
    const char = text[cursor];
    if (char === "\\") {
      cursor++;
      continue;
    }
    if (angle) {
      if (char === ">") break;
      if (char === "\n" || char === "<") return { next: cursor + 1 };
    } else {
      if (/\s/.test(char ?? "")) break;
      if (char === "(") {
        if (++depth > 32) return { next: cursor + 1 };
      } else if (char === ")") {
        if (depth === 0) break;
        depth--;
      }
    }
  }
  const target = text.slice(begin, cursor);
  if (!target || cursor >= text.length || depth !== 0) return { next: cursor };
  if (angle) cursor++;
  while (/\s/.test(text[cursor] ?? "") && cursor < text.length) cursor++;
  const quote = text[cursor];
  if (quote === '"' || quote === "'" || quote === "(") {
    const close = quote === "(" ? ")" : quote;
    cursor++;
    for (; cursor < text.length && text[cursor] !== close; cursor++) {
      if (text[cursor] === "\\") cursor++;
    }
    if (cursor >= text.length) return { next: cursor };
    cursor++;
    while (/\s/.test(text[cursor] ?? "") && cursor < text.length) cursor++;
  }
  return text[cursor] === ")" ? { next: cursor + 1, target } : { next: cursor };
}

/** The line around a link as plain words; empty when the link is all it holds. */
function quoteAround(prose: string, start: number, end: number): string {
  const before =
    prose
      .slice(Math.max(0, start - QUOTE.before), start)
      .split("\n")
      .at(-1) ?? "";
  const after = prose.slice(end, end + QUOTE.after).split("\n")[0] ?? "";
  // A row of links explains none of them.
  const words = (before + after).replace(/\[\[[^\]\n]*\]\]|\[[^\]\n]*\]\([^)\n]*\)/g, "");
  if (!/\p{L}/u.test(words)) return "";
  const cut = before.length === QUOTE.before ? "…" : "";
  const text = before + prose.slice(start, Math.min(end, start + 200)) + after;
  return (
    cut +
    text
      .replace(/!?\[\[(?:[^\]|\n]*\|)?([^\]\n]*)\]\]/g, "$1")
      .replace(/!?\[([^\]\n]*)\]\([^)\n]*\)/g, "$1")
      .replace(/^\s*(?:#{1,6}|[-*+>]|\d+[.)])\s+/, "")
      .replace(/[*`]|\[\[|\]\]/g, "")
      .replace(/\s*\|\s*/g, " ")
      .trim()
  );
}

export function parseWikiPage(
  path: string,
  content: string,
  linkBudget: number = WIKI_RELATION_LIMITS.page,
  metadataBudget: number = WIKI_METADATA_LIMITS.page,
): WikiPage {
  let body = content.replace(/^\uFEFF/, "").replaceAll("\r\n", "\n");
  let metadata: Record<string, unknown> = {};
  let invalidFrontmatter = false;
  const header = /^---\n([\s\S]*?)\n(?:---|\.\.\.)(?:\n|$)/.exec(body);
  if (header) {
    body = body.slice(header[0].length);
    try {
      const document = parseDocument(header[1] ?? "", { uniqueKeys: true });
      if (document.errors.length) invalidFrontmatter = true;
      else {
        const value: unknown = document.toJS({ maxAliasCount: 0 });
        if (isRecord(value)) metadata = value;
      }
    } catch {
      invalidFrontmatter = true;
    }
  }
  const prose = relationshipProse(body);
  const links: WikiPage["links"] = [];
  const limit = Math.min(WIKI_RELATION_LIMITS.page, Math.max(0, linkBudget));
  let linksTruncated = false;
  const add = (value: string | undefined, relative: boolean, quote = ""): boolean => {
    const target = targetName(value ?? "");
    if (target) {
      if (links.length === limit) {
        linksTruncated = true;
        return false;
      }
      links.push({ target, relative, quote });
    }
    return true;
  };
  for (const match of prose.matchAll(/!?\[\[([^\]\n]*)/g)) {
    const end = match.index + match[0].length;
    if (
      !isEscaped(prose, match.index) &&
      prose.startsWith("]]", end) &&
      !add(match[1], false, quoteAround(prose, match.index, end + 2))
    )
      break;
  }
  const labels = /(!?)\[([^\]\n]*)/g;
  if (!linksTruncated) {
    for (let match = labels.exec(prose); match !== null; match = labels.exec(prose)) {
      const end = match.index + match[0].length;
      if (match[1] || isEscaped(prose, match.index) || !prose.startsWith("](", end)) continue;
      const parsed = markdownDestination(prose, end + 1);
      labels.lastIndex = Math.max(labels.lastIndex, parsed.next);
      if (
        parsed.target &&
        !add(
          parsed.target.replace(/\\([!-/:-@[-`{-~])/g, "$1"),
          true,
          quoteAround(prose, match.index, parsed.next),
        )
      )
        break;
    }
  }
  if (!linksTruncated)
    outer: for (const field of ["links", "related", "sources"]) {
      for (const value of strings(metadata[field])) {
        if (!add(value, false)) break outer;
      }
    }
  let remainingMetadata = Math.max(0, Math.min(WIKI_METADATA_LIMITS.page, metadataBudget));
  let metadataTruncated = false;
  const aliases: string[] = [];
  const tags: string[] = [];
  for (const alias of strings(metadata.aliases)) {
    if (remainingMetadata === 0) {
      metadataTruncated = true;
      break;
    }
    aliases.push(alias);
    remainingMetadata--;
  }
  outer: for (const value of strings(metadata.tags)) {
    for (const tag of value.matchAll(/\S+/g)) {
      if (remainingMetadata === 0) {
        metadataTruncated = true;
        break outer;
      }
      tags.push(tag[0].replace(/^#/, ""));
      remainingMetadata--;
    }
  }
  return {
    path,
    title:
      strings(metadata.title).next().value ||
      /^#\s+(.+)$/m.exec(prose)?.[1]?.trim() ||
      path.split("/").at(-1)?.replace(/\.md$/i, "") ||
      path,
    aliases,
    tags,
    links,
    excerpt: body.trimStart().slice(0, EXCERPT),
    invalidFrontmatter,
    linksTruncated,
    metadataTruncated,
  };
}

/** A file nothing was read from: it is on the graph because a page links to it. */
function linkedFile(path: string): WikiPage {
  return {
    path,
    title: path.split("/").at(-1) ?? path,
    aliases: [],
    tags: [],
    links: [],
    excerpt: "",
    invalidFrontmatter: false,
    linksTruncated: false,
    metadataTruncated: false,
  };
}

/**
 * Resolve exact paths first, then unambiguous wiki names. Duplicate names stay unresolved.
 *
 * @param files Every file in the same place; the ones a page links to join the graph.
 */
export function buildWikiGraph(pages: WikiPage[], files: readonly string[] = []): WikiGraph {
  const paths = new Map<string, string>();
  const names = new Map<string, Set<string>>();
  const key = (name: string) => name.normalize("NFC").toLowerCase().replace(/\.md$/i, "");
  let remainingMetadata: number = WIKI_METADATA_LIMITS.graph;
  let metadataTruncated = pages.some((page) => page.metadataTruncated);
  const known = new Set(pages.map((page) => page.path));
  const others = files.filter((path) => !known.has(path)).map(linkedFile);
  for (const page of [...pages, ...others]) {
    const path = wikiPath(page.path);
    if (path === null) continue;
    paths.set(path, page.path);
    const aliases = page.aliases.slice(0, remainingMetadata);
    remainingMetadata -= aliases.length;
    if (aliases.length < page.aliases.length) metadataTruncated = true;
    for (const name of [path.replace(/^.*\//, ""), page.title, ...aliases]) {
      const matches = names.get(key(name)) ?? new Set<string>();
      matches.add(page.path);
      names.set(key(name), matches);
    }
  }
  const exact = (path: string | null) =>
    path === null ? undefined : (paths.get(path) ?? paths.get(`${path}.md`));
  const edges = new Map<string, WikiGraph["edges"][number]>();
  const unresolved = new Map<string, WikiGraph["unresolved"][number]>();
  let remaining = WIKI_RELATION_LIMITS.graph as number;
  let relationshipsTruncated = pages.some((page) => page.linksTruncated);
  for (const page of pages) {
    const parent = wikiPath(page.path)?.split("/").slice(0, -1).join("/") ?? "";
    for (const link of page.links) {
      if (remaining === 0) {
        relationshipsTruncated = true;
        break;
      }
      remaining--;
      const root = wikiPath(link.target);
      const local = wikiPath(`${parent}/${link.target}`);
      // Markdown is relative to its document; wiki links prefer vault-root paths.
      let target = link.target.startsWith("/")
        ? exact(root)
        : link.relative
          ? exact(local)
          : (exact(root) ?? exact(local));
      const candidates =
        !link.relative && !link.target.includes("/") ? names.get(key(link.target)) : undefined;
      if (!target && candidates?.size === 1) target = candidates.values().next().value;
      if (target) {
        const id = JSON.stringify([page.path, target]);
        // Linked twice: the first line that explains the link is the one kept.
        if (target !== page.path && !edges.get(id)?.quote)
          edges.set(id, { source: page.path, target, quote: link.quote });
      } else {
        unresolved.set(JSON.stringify([page.path, link.target]), {
          source: page.path,
          target: link.target,
          reason: candidates && candidates.size > 1 ? "ambiguous" : "missing",
        });
      }
    }
  }
  const linked = new Set([...edges.values()].map((edge) => edge.target));
  return {
    pages: [...pages, ...others.filter((file) => linked.has(file.path))],
    relationshipsTruncated,
    metadataTruncated,
    edges: [...edges.values()],
    unresolved: [...unresolved.values()],
  };
}
