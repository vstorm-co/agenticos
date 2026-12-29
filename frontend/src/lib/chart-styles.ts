/** Recharts draws inline SVG/HTML: use semantic colors, never series colors for text. */
export const CHART_TOOLTIP_CONTENT = {
  background: "var(--color-popover)",
  color: "var(--color-popover-foreground)",
  border: "1px solid var(--color-border)",
  borderRadius: 12,
  fontSize: 13,
  lineHeight: 1.5,
  padding: "10px 12px",
  boxShadow: "0 8px 24px rgb(0 0 0 / 0.16)",
} as const;
export const CHART_TOOLTIP_LABEL = {
  color: "var(--color-muted-foreground)",
  marginBottom: 4,
  fontSize: 12,
} as const;
export const CHART_TOOLTIP_ITEM = {
  color: "var(--color-popover-foreground)",
  fontWeight: 500,
  fontVariantNumeric: "tabular-nums",
} as const;

/**
 * How wide a label in `font-mono` is, as a multiple of the font size: 0.6 for each
 * character, and 1 for a Chinese one, which another font draws.
 */
function monoWidth(label: string): number {
  return [...label].reduce((width, character) => width + (character > "\u2e7f" ? 1 : 0.6), 0);
}

/**
 * Margins that keep an axis's first and last labels inside the chart, for labels
 * drawn in `font-mono`.
 *
 * A label is centred on its point, so half of it stands outside the plot. Recharts
 * moves one that does not fit inward, but it measures it in the page's font, which
 * is narrower. `left` and `right` are the room there already is, such as the width
 * of the y-axis.
 */
export function labelMargins(
  labels: readonly string[],
  { fontSize, left, right = 0 }: { fontSize: number; left: number; right?: number },
): { left: number; right: number } {
  const half = (label = "") => Math.ceil((monoWidth(label) * fontSize) / 2);
  return {
    left: Math.max(0, half(labels[0]) - left),
    right: Math.max(16, half(labels.at(-1)) - right),
  };
}
