import { z } from "zod";

/**
 * Answer blocks: structured pieces an agent writes inside its answer.
 *
 * A block is a fenced code block whose language is `block` and whose body is
 * one JSON object with a `type`. It sits in the text where the agent put it, so
 * it streams with the answer and costs no tool call, and anything that cannot
 * draw it still shows readable data. The console draws it in its own style;
 * the backend turns it into text for channels that cannot
 * (`app/agents/capabilities/rich_answers/_blocks.py` holds the same format).
 */

export const BLOCK_LANGUAGE = "block";

const tone = z.enum(["neutral", "positive", "negative", "warning"]).catch("neutral");
const text = z.string().trim().min(1).max(2000);
const short = z.string().trim().min(1).max(200);

const callout = z.object({
  type: z.literal("callout"),
  tone: z.enum(["info", "warning", "success", "danger"]).catch("info"),
  title: short.optional(),
  text,
});

const metrics = z.object({
  type: z.literal("metrics"),
  items: z
    .array(
      z.object({
        label: short,
        value: short,
        delta: short.optional(),
        note: short.optional(),
        tone: tone.optional(),
      }),
    )
    .min(1)
    .max(6),
});

const comparison = z.object({
  type: z.literal("comparison"),
  title: short.optional(),
  options: z
    .array(z.object({ name: short, recommended: z.boolean().optional() }))
    .min(2)
    .max(5),
  rows: z
    .array(z.object({ label: short, values: z.array(z.string().max(300)) }))
    .min(1)
    .max(12),
});

const steps = z.object({
  type: z.literal("steps"),
  title: short.optional(),
  items: z
    .array(
      z.object({
        title: short,
        detail: z.string().max(500).optional(),
        status: z.enum(["done", "current", "todo"]).optional(),
      }),
    )
    .min(1)
    .max(10),
});

const timeline = z.object({
  type: z.literal("timeline"),
  title: short.optional(),
  items: z
    .array(z.object({ date: short, label: short, tone: tone.optional() }))
    .min(2)
    .max(8),
});

const choice = z.object({
  type: z.literal("choice"),
  question: short,
  options: z
    .array(z.object({ label: short, detail: z.string().max(300).optional() }))
    .min(2)
    .max(6),
  multiple: z.boolean().optional(),
});

const link = z.object({
  type: z.literal("link"),
  url: z.url({ protocol: /^https?$/ }),
  title: short,
  description: z.string().max(500).optional(),
  facts: z
    .array(z.object({ label: short, value: short }))
    .max(6)
    .optional(),
});

export const answerBlockSchema = z.discriminatedUnion("type", [
  callout,
  metrics,
  comparison,
  steps,
  timeline,
  choice,
  link,
]);

export type AnswerBlock = z.infer<typeof answerBlockSchema>;
export type BlockTone = z.infer<typeof tone>;

/**
 * A fenced block's body as a block, or null.
 *
 * Null is the normal case while the answer streams - the JSON is not closed
 * yet - and for a block the agent got wrong, which then shows as the code it
 * wrote rather than as nothing.
 */
export function parseBlock(source: string): AnswerBlock | null {
  let raw: unknown;
  try {
    raw = JSON.parse(source);
  } catch {
    return null;
  }
  const parsed = answerBlockSchema.safeParse(raw);
  return parsed.success ? parsed.data : null;
}

/**
 * A block as plain Markdown: what Copy takes, and the same text a channel that
 * cannot draw it receives (`_blocks.py` writes it on the backend).
 */
export function blockText(block: AnswerBlock): string {
  switch (block.type) {
    case "callout":
      return block.title ? `**${block.title}** ${block.text}` : block.text;
    case "metrics":
      return block.items
        .map(
          (item) =>
            `- ${item.label}: ${item.value}${item.delta ? ` (${item.delta})` : ""}${item.note ? `, ${item.note}` : ""}`,
        )
        .join("\n");
    case "comparison": {
      const head = `| | ${block.options.map((option) => option.name).join(" | ")} |`;
      const rule = `|---|${block.options.map(() => "---").join("|")}|`;
      const rows = block.rows.map((row) => `| ${row.label} | ${row.values.join(" | ")} |`);
      return [block.title ? `**${block.title}**` : null, head, rule, ...rows]
        .filter((line) => line !== null)
        .join("\n");
    }
    case "steps":
      return block.items
        .map(
          (item, index) => `${index + 1}. ${item.title}${item.detail ? ` - ${item.detail}` : ""}`,
        )
        .join("\n");
    case "timeline":
      return block.items.map((item) => `- ${item.date}: ${item.label}`).join("\n");
    case "choice":
      return [
        `**${block.question}**`,
        ...block.options.map((option, index) => `${index + 1}. ${option.label}`),
      ].join("\n");
    case "link":
      return `[${block.title}](${block.url})${block.description ? ` - ${block.description}` : ""}`;
  }
}

/** One stretch of an answer: prose, a block, or a fenced block of another kind. */
export type AnswerSegment =
  | { kind: "text"; markdown: string }
  | { kind: "block"; block: AnswerBlock; markdown: string }
  | { kind: "fence"; language: string; markdown: string };

const FENCE = /^(```+|~~~+)[ \t]*([^\s`]*)[^\n]*\n([\s\S]*?)\n\1[ \t]*$/gm;

/**
 * The answer cut at its fenced blocks, in order.
 *
 * For a layout that moves pieces of an answer around - the brief puts the
 * numbers on top and the detail in tabs - rather than drawing it top to
 * bottom. An unclosed fence stays in the text it is part of.
 */
export function segmentAnswer(markdown: string): AnswerSegment[] {
  const segments: AnswerSegment[] = [];
  let last = 0;
  for (const match of markdown.matchAll(FENCE)) {
    const start = match.index;
    if (start > last) pushText(segments, markdown.slice(last, start));
    const language = (match[2] ?? "").toLowerCase();
    const body = match[3] ?? "";
    const block = language === BLOCK_LANGUAGE ? parseBlock(body) : null;
    segments.push(
      block
        ? { kind: "block", block, markdown: match[0] }
        : { kind: "fence", language, markdown: match[0] },
    );
    last = start + match[0].length;
  }
  if (last < markdown.length) pushText(segments, markdown.slice(last));
  return segments;
}

function pushText(segments: AnswerSegment[], markdown: string) {
  if (markdown.trim() === "") return;
  segments.push({ kind: "text", markdown: markdown.trim() });
}

/** The answer's first paragraph and the rest, for a layout that leads with it. */
export function leadParagraph(markdown: string): { lead: string; rest: string } {
  const trimmed = markdown.trim();
  const end = trimmed.search(/\n\s*\n/);
  if (end === -1) return { lead: trimmed, rest: "" };
  return { lead: trimmed.slice(0, end).trim(), rest: trimmed.slice(end).trim() };
}

/** Whether an answer carries anything this module draws. */
export function hasBlocks(markdown: string): boolean {
  return segmentAnswer(markdown).some((segment) => segment.kind === "block");
}
