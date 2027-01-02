import type { FitViewOptions } from "@xyflow/react";

import { NODE_WIDTH } from "./node-size";

/** Frame the whole graph, but no smaller than a node's text stays legible at. */
const FIT_VIEW = { padding: 0.2, minZoom: 0.55, maxZoom: 1 };
/** A read-only graph is looked at whole - a run, a past version - so it may shrink further. */
const FIT_VIEW_READ_ONLY = { padding: 0.15, minZoom: 0.5, maxZoom: 1 };
/**
 * A phone holds a few hundred pixels: at the legibility floor a flow of three steps
 * already runs off both edges, so there "Fit to view" goes as far out as it takes.
 */
// The graph determines its overview scale; a fixed floor clips longer flows.
const NARROW_MIN_ZOOM = 0;
/** How far the builder may zoom out by hand. */
const MIN_ZOOM = 0.3;

/** How the canvas frames its graph on entry. */
export function fitViewOptions(readOnly: boolean, narrow: boolean): FitViewOptions {
  const base = readOnly ? FIT_VIEW_READ_ONLY : FIT_VIEW;
  return narrow ? { ...base, minZoom: NARROW_MIN_ZOOM } : base;
}

/** The furthest out the canvas lets anyone zoom - never past what its own framing used. */
export function minZoomFor(narrow: boolean): number {
  return narrow ? NARROW_MIN_ZOOM : MIN_ZOOM;
}

/**
 * How close the canvas opens on a wide screen: the cards are drawn to be read
 * at about this size, so it never opens further out than this to fit a flow.
 */
const ENTRY_MIN_ZOOM = 0.8;
/** On a phone, the legibility floor. */
const NARROW_ENTRY_MIN_ZOOM = FIT_VIEW.minZoom;
/** A lone first step on a phone stops here, so the edge of the next one shows. */
const NARROW_ENTRY_MAX_ZOOM = 0.7;

/** A step where the canvas has it: its left edge and, once measured, its width. */
interface Placed {
  id: string;
  position: { x: number };
  measured?: { width?: number };
  width?: number;
}

function widthOf(node: Placed): number {
  // The first framing can run before the cards are measured: counted as nothing,
  // a step that did not fit was framed, and both cards were cut at the edges.
  return node.measured?.width ?? node.width ?? NODE_WIDTH;
}

/**
 * How the canvas frames a flow when it opens. The whole flow
 * when it fits at a readable size; a longer one opens on its start - the
 * trigger and the steps after it that fit - rather than shrunk until no card
 * can be read, and the rest is a pan away. A phone does the same a little further
 * out: shrunk whole, four steps were specks. "Fit to view" still frames everything.
 */
export function entryFitOptions(
  nodes: readonly Placed[],
  viewWidth: number,
  whole: FitViewOptions,
  narrow: boolean,
): FitViewOptions {
  if (viewWidth <= 0 || nodes.length === 0) return whole;
  const floor = narrow ? NARROW_ENTRY_MIN_ZOOM : ENTRY_MIN_ZOOM;
  const entry = { ...whole, minZoom: Math.max(whole.minZoom ?? 0, floor) };
  const padding = typeof whole.padding === "number" ? whole.padding : 0;
  // The width of flow, in its own units, the view holds at the entry zoom.
  const room = viewWidth / ((1 + padding) * floor);
  const sorted = [...nodes].sort((a, b) => a.position.x - b.position.x);
  const left = sorted[0]!.position.x;
  const fitting = sorted.filter((node) => node.position.x + widthOf(node) - left <= room);
  if (fitting.length === nodes.length) return entry;
  return {
    ...entry,
    ...(narrow && { maxZoom: NARROW_ENTRY_MAX_ZOOM }),
    nodes: (fitting.length > 0 ? fitting : sorted.slice(0, 1)).map(({ id }) => ({ id })),
  };
}
