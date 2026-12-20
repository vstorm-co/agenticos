import { clientId } from "@/lib/ids";
import {
  numericPoint,
  slideDeck,
  type SlideDeck,
  type SlideItem,
  type SlidePage,
} from "@/types/artifact-slides";

import { deckStart, deckEnd, mediaDeckEnd } from "./slide-player";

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
    color: "#202638",
  };
  return { id: clientId(), background, items: title ? [header] : [] };
}

export function createDeck(title?: string): string {
  return serializeDeck({ slides: [makeSlide(title)] });
}

/** One source of truth. No markup provided by a file or agent enters the editor DOM. */
export function serializeDeck(deck: SlideDeck): string {
  const json = JSON.stringify(slideDeck.parse(deck)).replaceAll("<", "\\u003c");
  return deckStart + json + (hasFiles(deck) ? mediaDeckEnd : deckEnd);
}

function hasFiles(deck: SlideDeck) {
  return deck.slides.some((page) => page.items.some((item) => item.kind === "file"));
}

/** Only own this exact player. A hand-modified shell stays in the source editor. */
export function parseDeck(input: string): SlideDeck | null {
  const end = input.endsWith(mediaDeckEnd) ? mediaDeckEnd : deckEnd;
  if (!input.startsWith(deckStart) || !input.endsWith(end)) return null;
  try {
    const source: unknown = JSON.parse(input.slice(deckStart.length, -end.length));
    const deck = slideDeck.safeParse(source).data;
    return deck && hasFiles(deck) === (end === mediaDeckEnd) ? deck : null;
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }
}

export function isDeck(input: string): boolean {
  return parseDeck(input) !== null;
}

export function resolveSlide(item: SlideItem, lookup: (text: string) => string): SlideItem {
  if (item.kind === "file") return item;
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
