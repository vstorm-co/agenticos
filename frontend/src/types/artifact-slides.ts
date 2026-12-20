import { appFile } from "./app-file";
import { z } from "zod";
import { tableReferenceSource } from "@/lib/app-table-reference";

export const WIDTH = 960;
export const HEIGHT = 540;
export const MAX_POINTS = 24;
export const MAX_PAGES = 50;
export const MAX_ITEMS = 50;
export const MAX_IMAGE_BYTES = 2_999_950;
const id = z.string().regex(/^[A-Za-z0-9_-]{1,64}$/);
const color = z.string().regex(/^#[0-9a-f]{6}$/i);
const box = {
  id,
  x: z.int().min(0).lt(WIDTH),
  y: z.int().min(0).lt(HEIGHT),
  w: z.int().min(1).max(WIDTH),
  h: z.int().min(1).max(HEIGHT),
};
const chartValue = z.union([
  z.number().min(-1e12).max(1e12),
  z.string().regex(new RegExp("^" + tableReferenceSource + "$")),
]);
const point = z.strictObject({
  label: z
    .string()
    .min(1)
    .max(128)
    .regex(/^[^\p{Cc}]+$/u),
  value: chartValue,
});

export const slideFont = z.enum([
  "Arial",
  "Georgia",
  "Verdana",
  "Trebuchet MS", // i18n-exempt: exact CSS and PowerPoint font family
  "Times New Roman", // i18n-exempt: exact CSS and PowerPoint font family
  "Courier New", // i18n-exempt: exact CSS and PowerPoint font family
]);
export const slideShape = z.enum(["rectangle", "ellipse", "line", "arrow"]);
export const slidePlot = z.enum(["column", "bar", "line", "area"]);
const item = z
  .discriminatedUnion("kind", [
    z.strictObject({ ...box, kind: z.literal("file"), file: appFile }),
    z.strictObject({
      ...box,
      kind: z.literal("text"),
      text: z.string().max(8192),
      size: z.int().min(6).max(160),
      bold: z.boolean(),
      font: slideFont.optional(),
      italic: z.boolean().optional(),
      underline: z.boolean().optional(),
      align: z.enum(["left", "center", "right"]).optional(),
      color,
    }),
    z.strictObject({
      ...box,
      kind: z.literal("image"),
      alt: z.string().max(256),
      src: z
        .string()
        .max(4_000_000)
        .regex(/^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/]+={0,2}$/),
    }),
    z.strictObject({
      ...box,
      kind: z.literal("shape"),
      shape: slideShape,
      color,
    }),
    z.strictObject({
      ...box,
      kind: z.literal("chart"),
      plot: slidePlot.optional(),
      points: z.array(point).min(1).max(MAX_POINTS),
      color,
    }),
  ])
  .refine((shape) => shape.x + shape.w <= WIDTH && shape.y + shape.h <= HEIGHT);

function distinctIds(rows: readonly { id: string }[]): boolean {
  return new Set(rows.map((row) => row.id)).size === rows.length;
}

const slide = z.strictObject({
  id,
  background: color,
  items: z.array(item).max(MAX_ITEMS).refine(distinctIds),
});

// App listings must not resolve private file references in the slide editor.
export const slideCover = slide.refine((page) => page.items.every((item) => item.kind !== "file"));

export const slideDeck = z
  .strictObject({
    slides: z.array(slide).min(1).max(MAX_PAGES).refine(distinctIds),
  })
  .refine(({ slides }) => slides.reduce((n, page) => n + page.items.length, 0) <= 300);

export const importedSlides = z.object({ deck: slideDeck, skipped: z.int().nonnegative() });

export type SlideItem = z.infer<typeof item>;
export type SlidePage = z.infer<typeof slide>;
export type SlideDeck = z.infer<typeof slideDeck>;
export type SlidePoint = z.infer<typeof point>;

export function numericPoint(raw: string): number | null {
  const numeric = Number(raw);
  if (!raw.trim() || !Number.isFinite(numeric) || Math.abs(numeric) > 1e12) return null;
  return numeric;
}

export function parseValue(raw: string): number | string | null {
  return chartValue.safeParse(numericPoint(raw) ?? raw).data ?? null;
}
