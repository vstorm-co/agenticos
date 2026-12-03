import { ownsAScope } from "@/components/workflows/palette";
import { ERROR_PORT, routesErrors } from "@/lib/workflows/ports";
import type { Binding, NodeDefinition, NodeInstance, WorkflowGraph } from "@/lib/workflows/types";

import { waitsBand } from "./waits-band";

/** The footprint a step's card takes on the canvas by default, for placement only. */
export const NODE_WIDTH = 300;
export const NODE_HEIGHT = 108;
/** What a person may resize a step to. The height's floor is the card's own natural height. */
export const MIN_NODE_WIDTH = 240;
export const MAX_NODE_WIDTH = 560;
export const MAX_NODE_HEIGHT = 400;

/** A step's width and height as the canvas draws it. */
export interface Footprint {
  width: number;
  height: number;
}

/**
 * Where a card's single input and single output sit, from its top: level with
 * the step's name (the 38 px frame above the row - the shell's border, its 36 px
 * header and the body's border - then the row's 12 px padding and half its 20 px
 * line). At the card's middle instead, a card with a summary line and one without
 * had their ports at different heights, and a wire between two steps in a row
 * stepped up or down on its way across.
 */
export const PORT_Y = 60;

/** What one extra line of text costs a card, in pixels: the name's line, the summary's. */
const NAME_LINE = 20;
const SUMMARY_LINE = 18;

/**
 * Whether a step's card closes with an "Add step" row: its one output is unlabelled
 * and nothing leaves it yet, so the next step is the natural move. A step with
 * labelled outputs keeps a "+" beside each of them instead.
 */
export function endsTheFlow(
  instance: NodeInstance,
  definition: NodeDefinition | null,
  edges: WorkflowGraph["edges"],
): boolean {
  const outputs = definition?.ports.filter((port) => port.kind === "output") ?? [];
  return (
    outputs.length === 1 &&
    outputs[0]?.id !== ERROR_PORT &&
    !edges.some((edge) => edge.source_node_id === instance.id)
  );
}

/**
 * How tall a step's card is before anyone resizes it, worked out from its classes.
 * The frame is 46 px: the shell's borders, its 36 px header, the body's borders
 * and the 6 px inset under it. The body's first row is its 24 px of padding around
 * the name, or the name and a summary or resource line (20 + 18) where there is
 * one. Each further row brings a 1 px rule: a waits row (32), the policy badges
 * (24 px, wrapping once there are three), the labelled output rows (16 px each), a
 * loop's "enter" row (36) and an "Add step" row (36), where the step has them.
 * `hasTextLine` is whether the card draws that line; placement does not know and
 * leaves it on, a little over rather than under.
 */
export function cardHeight(
  instance: NodeInstance,
  definition: NodeDefinition | null,
  bindings: readonly Binding[],
  hasTextLine = true,
  addsStep = false,
): number {
  let height = 46 + 24 + (hasTextLine ? 38 : 20);
  if (waitsBand(instance, bindings) !== null) height += 33;
  const outputs = definition?.ports.filter((port) => port.kind === "output") ?? [];
  if (outputs.length > 1 || outputs.some((port) => port.id === ERROR_PORT)) {
    height += 13 + outputs.length * 16 + (outputs.length - 1) * 2;
  }
  const policy = instance.policy;
  const badges =
    (policy?.timeout_seconds ? 1 : 0) +
    ((policy?.retry?.max_attempts ?? 1) > 1 ? 1 : 0) +
    (routesErrors(instance) ? 1 : 0);
  // A rule, 16 px of padding and 24 px badges; a wrapped row is a 6 px gap and another.
  if (badges > 0) height += 41 + (badges >= 3 ? 30 : 0);
  if (definition !== null && ownsAScope(definition)) height += 37;
  if (addsStep) height += 37;
  return height;
}

/** A step's footprint on the canvas: the size it was given, else the default and its natural height. */
export function stepFootprint(
  instance: NodeInstance,
  definition: NodeDefinition | null,
  graph: Pick<WorkflowGraph, "bindings" | "edges">,
): Footprint {
  return {
    width: instance.layout.width ?? NODE_WIDTH,
    height:
      instance.layout.height ??
      cardHeight(
        instance,
        definition,
        graph.bindings,
        true,
        endsTheFlow(instance, definition, graph.edges),
      ),
  };
}

/**
 * How many lines of text a card of `height` gives its name and its summary. The
 * extra height over `natural` goes to the name first - up to three lines - and
 * then to the summary, up to two; an unsized card has none and keeps one each.
 */
export function textLines(
  height: number | null | undefined,
  natural: number,
): { name: 1 | 2 | 3; summary: 1 | 2 } {
  const extra = height == null ? 0 : Math.max(0, height - natural);
  const name = Math.min(3, 1 + Math.floor(extra / NAME_LINE)) as 1 | 2 | 3;
  // The summary gets only what is left once the name has its three lines.
  const left = Math.max(0, extra - 2 * NAME_LINE);
  const summary = Math.min(2, 1 + Math.floor(left / SUMMARY_LINE)) as 1 | 2;
  return { name, summary };
}
