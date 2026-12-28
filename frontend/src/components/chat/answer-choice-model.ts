import { z } from "zod";

const label = z.string().trim().min(1).max(64);
const unit = z.string().trim().min(1).max(16);
const total = z.int().positive().max(1_000_000);
const value = z.int().nonnegative().max(1_000_000);

const pair = z
  .strictObject({
    type: z.literal("allocation"),
    label,
    remainder: label,
    total,
    value,
    unit,
  })
  .refine((s) => s.value <= s.total)
  .transform((s) => ({
    type: s.type,
    title: `${s.label} · ${s.remainder}`,
    total: s.total,
    unit: s.unit,
    items: [
      { label: s.label, value: s.value },
      { label: s.remainder, value: s.total - s.value },
    ],
  }));

function distinct(items: { label: string }[]): boolean {
  return new Set(items.map((item) => item.label)).size === items.length;
}

const split = z
  .strictObject({
    type: z.literal("allocation"),
    title: label,
    total,
    unit,
    items: z.array(z.strictObject({ label, value })).min(3).max(8).refine(distinct),
  })
  .refine((s) => s.items.reduce((sum, item) => sum + item.value, 0) === s.total);

const offers = z.strictObject({
  type: z.literal("offers"),
  title: label,
  options: z
    .array(
      z.strictObject({
        label,
        price: z.string().trim().min(1).max(48).optional(),
        detail: z.string().trim().min(1).max(200).optional(),
      }),
    )
    .min(2)
    .max(6)
    .refine(distinct),
});

export const choice = z.union([pair, split, offers]);
export type ChoiceSpec = z.infer<typeof choice>;

export function initialValues(spec: ChoiceSpec, stored: string | null): number[] {
  if (stored && stored.length < 100) {
    try {
      const parsed = z.array(value).max(8).safeParse(JSON.parse(stored));
      if (parsed.success) {
        const values = parsed.data;
        if (spec.type === "offers") {
          if (values.length === 1 && values[0] !== undefined && values[0] < spec.options.length)
            return values;
        } else if (
          values.length === spec.items.length &&
          values.reduce((a, b) => a + b, 0) === spec.total
        )
          return values;
      }
    } catch (error) {
      // Invalid preferences only affect this one preview.
      if (!(error instanceof SyntaxError)) throw error;
    }
  }
  return spec.type === "allocation" ? spec.items.map((item) => item.value) : [];
}

/**
 * Leave the chosen amount exact. Divide the balance in proportion to the
 * original weights, or evenly if all other shares were zero. Round cumulative
 * amounts to keep every last unit, even for seven shares of a single unit.
 */
export function redistribute(weights: number[], target: number, amount: number): number[] {
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  const original = weights[target];
  if (original === undefined || amount < 0 || amount > total || !Number.isSafeInteger(amount)) {
    // i18n-exempt: programmer error if a slider violates its numeric bounds.
    throw new RangeError("Invalid allocation");
  }
  const rest = total - original;
  let cumulative = 0;
  let assigned = 0;
  return weights.map((weight, index) => {
    if (index === target) return amount;
    cumulative += rest ? weight : 1;
    const through = Math.round(((total - amount) * cumulative) / (rest || weights.length - 1));
    const share = through - assigned;
    assigned = through;
    return share;
  });
}

// Render model-supplied labels as plain text in the editable Markdown draft.
// In particular a label must not become a linked image on publication.
function plain(text: string) {
  return text.replace(/\s+/gu, " ").replace(/[\\`*_{}[\]()#+.!|<>~&]/g, "\\$&");
}

export function choiceDraft(spec: ChoiceSpec, amounts: number[]) {
  const body: string[] = [];
  if (spec.type === "allocation") {
    const unit = plain(spec.unit);
    body.push(
      `**${spec.total} ${unit}**`,
      "",
      ...spec.items.map((row, i) => `- ${plain(row.label)} · **${amounts[i]} ${unit}**`),
    );
  } else {
    const chosen = spec.options[amounts[0] ?? -1];
    if (!chosen) return null;
    body.push(`## ${plain(chosen.label)}`);
    if (chosen.price) body.push("", `**${plain(chosen.price)}**`);
    if (chosen.detail) body.push("", plain(chosen.detail));
  }
  return {
    title: spec.title,
    media_type: "text/markdown" as const,
    content: [`# ${plain(spec.title)}`, "", ...body].join("\n"),
  };
}
