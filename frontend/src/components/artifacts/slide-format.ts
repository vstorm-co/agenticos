import { clientId } from "@/lib/ids";
import {
  numericPoint,
  slideDeck,
  type SlideDeck,
  type SlideItem,
  type SlidePage,
} from "@/types/artifact-slides";

import { deckStart, deckEnd, mediaDeckEnd, styledDeckEnd } from "./slide-player";

export function textColor(background: string): string {
  const channel = (offset: number) => {
    const value = Number.parseInt(background.slice(offset, offset + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  const lightness = channel(1) * 0.2126 + channel(3) * 0.7152 + channel(5) * 0.0722;
  return lightness > 0.26 ? "#202638" : lightness > 0.179 ? "#000000" : "#FFFFFF";
}

export function textPosition(page: SlidePage) {
  const w = 710,
    h = 92;
  const x = 72;
  const rows = page.items
    .filter((item) => item.x < x + w && item.x + item.w > x)
    .sort((a, b) => a.y - b.y);
  const y = [72, ...rows.map((item) => item.y + item.h + 12), 12].find(
    (y) => y + h <= 540 && rows.every((item) => item.y >= y + h || item.y + item.h <= y),
  );
  if (y !== undefined) return { x, y, w, h };
  // A full slide still needs an exposed handle for the previous object.
  const shift = (page.items.length % 7) * 24;
  return { x: x + shift, y: 72 + shift, w, h };
}

export function makeSlide(title = "", background = "#F5F5FA"): SlidePage {
  const header: SlideItem = {
    kind: "text",
    id: clientId(),
    x: 72,
    y: 182,
    w: 816,
    h: 220,
    text: title,
    size: 64,
    bold: true,
    color: textColor(background),
  };
  return { id: clientId(), background, items: title ? [header] : [] };
}

export function createDeck(title?: string): string {
  return serializeDeck({ slides: [makeSlide(title)] });
}

/** One source of truth. No markup provided by a file or agent enters the editor DOM. */
export function serializeDeck(deck: SlideDeck): string {
  const json = JSON.stringify(slideDeck.parse(deck)).replaceAll("<", "\\u003c");
  return deckStart + json + playerFor(deck);
}

function playerFor(deck: SlideDeck): string {
  let media = false;
  for (const { items } of deck.slides) {
    for (const item of items) {
      if (item.kind === "file") media = true;
      if (
        item.kind === "shape" ||
        (item.kind === "chart" && item.plot) ||
        (item.kind === "text" &&
          (item.font || item.align || item.italic !== undefined || item.underline !== undefined))
      )
        return styledDeckEnd;
    }
  }
  return media ? mediaDeckEnd : deckEnd;
}

/** Only own this exact player. A hand-modified shell stays in the source editor. */
export function parseDeck(input: string): SlideDeck | null {
  const end = input.endsWith(styledDeckEnd)
    ? styledDeckEnd
    : input.endsWith(mediaDeckEnd)
      ? mediaDeckEnd
      : deckEnd;
  if (!input.startsWith(deckStart) || !input.endsWith(end)) return null;
  try {
    const source: unknown = JSON.parse(input.slice(deckStart.length, -end.length));
    const deck = slideDeck.safeParse(source).data;
    return deck && playerFor(deck) === end ? deck : null;
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}

export function isDeck(input: string): boolean {
  return parseDeck(input) !== null;
}

export function resolveSlide(item: SlideItem, lookup: (text: string) => string): SlideItem {
  if (item.kind === "file" || item.kind === "shape") return item;
  if (item.kind === "text") return { ...item, text: lookup(item.text) };
  if (item.kind === "image") return { ...item, alt: lookup(item.alt) };
  return {
    ...item,
    points: item.points.map(({ label, value }) => ({
      label: lookup(label),
      value: typeof value === "string" ? (numericPoint(lookup(value)) ?? value) : value,
    })),
  };
}

export function resolveSlides(deck: SlideDeck, lookup: (text: string) => string): SlideDeck {
  return {
    slides: deck.slides.map((page) => ({
      ...page,
      items: page.items.map((item) => resolveSlide(item, lookup)),
    })),
  };
}

export function resolveDeck(
  input: string,
  lookup: (text: string) => string,
  deck = parseDeck(input),
): string {
  return deck ? serializeDeck(resolveSlides(deck, lookup)) : input;
}

/** Reorder by stable id so selection and associated discussions stay with a slide. */
export function reorder(slides: SlidePage[], from: string, to: string): SlidePage[] {
  const source = slides.findIndex((page) => page.id === from);
  const target = slides.findIndex((page) => page.id === to);
  if (source === target || source < 0 || target < 0) return slides;
  const next = slides.slice();
  const [moved] = next.splice(source, 1);
  if (moved) next.splice(target, 0, moved);
  return next;
}
