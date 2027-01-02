"use client";

import { BaseEdge, type EdgeProps, getSmoothStepPath, Position } from "@xyflow/react";
import { Plus, X } from "lucide-react";
import { useTranslations } from "next-intl";
import type { KeyboardEvent, MouseEvent } from "react";

import { cn } from "@/lib/utils";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

import { type ConditionOp, parseCondition } from "@/lib/workflows/conditions";

import { conditionSummary } from "./workflow-node";
import type { EdgeVariant, WorkflowFlowEdge } from "./graph-adapter";
import { type WireRunState, useNodeRunSummary, useWireRunState, useRunMotion } from "./run-overlay";

/**
 * The stroke each edge variant draws with: a thin muted line, red from an error
 * port. A branch reads as one by the label on its wire, not by a heavier ink.
 */
const VARIANT_CLASS: Record<EdgeVariant, string> = {
  data: "!stroke-muted-foreground/60 ![stroke-width:1.25]",
  error: "!stroke-destructive-ink/80 ![stroke-width:1.25]",
  branch: "!stroke-muted-foreground/60 ![stroke-width:1.25]",
};
const VARIANT_ARROW: Record<EdgeVariant, string> = {
  data: "fill-muted-foreground/60",
  error: "fill-destructive/80",
  branch: "fill-muted-foreground/60",
};

/** A selected edge, in the selection's ink and a little heavier. */
const SELECTED_CLASS = "!stroke-primary ![stroke-width:2]";
const SELECTED_ARROW = "fill-primary";

/**
 * A wire on a run's canvas, by the step it leads into: faint and dashed while
 * that step waits, green dashes moving into the one running, solid green on the
 * path taken, dark into a failure, faded down a branch the run never took.
 *
 * Widths are important like the strokes: xyflow's stylesheet is unlayered, so its
 * stroke-width beats any utility in a layer.
 */
const RUN_WIRE: Record<WireRunState, string> = {
  pending: "!stroke-muted-foreground/45 [stroke-dasharray:4_5] ![stroke-width:1.5]",
  running: "!stroke-success/35 ![stroke-width:2]",
  done: "!stroke-success ![stroke-width:2]",
  failed: "!stroke-destructive-ink ![stroke-width:2.5]",
  // Still a visible connection - only the steps it leads to are faded.
  faded: "!stroke-muted-foreground opacity-70 [stroke-dasharray:4_5] ![stroke-width:1.5]",
};
const RUN_ARROW: Record<WireRunState, string> = {
  pending: "fill-muted-foreground/45",
  running: "fill-success/35",
  done: "fill-success",
  failed: "fill-destructive",
  faded: "fill-muted-foreground opacity-70",
};

/** What a letter of a wire's label takes, in px, and the fewest a label is cut to. */
const LETTER = 6;
const MIN_LETTERS = 12;

/** The comparisons a wire words as a person would: "over 5000" rather than "> 5000". */
const SAID_AS: Partial<Record<ConditionOp, string>> = {
  gt: "wireOver",
  gte: "wireAtLeast",
  lt: "wireUnder",
  lte: "wireAtMost",
};

/**
 * When a run takes the wire that leaves an If: the condition itself on the one
 * side and "otherwise" on the other, so neither needs the step opened. Null for
 * any other wire, and where the condition is an expression no builder wrote.
 */
function useBranchWords(source: string, port: string | null): string | null {
  const t = useTranslations("workflows");
  const condition = useWorkflowEditorStore((state) => {
    const step = state.graph?.nodes.find((node) => node.id === source);
    return step?.definition_id === "logic.if" ? step.config.condition : null;
  });
  if (typeof condition !== "string") return null;
  const parsed = parseCondition(condition, "value");
  if (parsed === null) return null;
  if (port === "false") return t("wireOtherwise");
  const only = parsed.rows.length === 1 ? parsed.rows[0] : undefined;
  const key = only && SAID_AS[only.op];
  return key ? t(key, { value: only.value }) : conditionSummary(condition, "value", t);
}

/** How far the corners of a wire are rounded, in px. */
const CORNER_RADIUS = 8;

/** Which way the arrowhead points, by the side of the step the wire enters. */
const ARROW_TURN: Record<Position, number> = {
  [Position.Left]: 0,
  [Position.Top]: 90,
  [Position.Right]: 180,
  [Position.Bottom]: 270,
};

/**
 * A typed workflow edge: a right-angled path with rounded corners and a small
 * arrowhead at the step it leads into, styled by its variant, with a control
 * node's branch labelled on the wire - and, on a run's canvas, how many items
 * went along it when the step before handed on a list.
 *
 * The variant and label are computed once during projection (`edgeVariant`) and
 * ride in `data`; the label is drawn by `<BaseEdge>` itself (an SVG text node,
 * no portal), so the component is testable without a mounted `<ReactFlow>`.
 *
 * A selected edge is drawn heavier and carries a delete button on the wire, so the
 * reader can tell it is selected and has a way to remove it besides knowing the
 * Backspace shortcut. The button removes the edge through the store, the same path
 * xyflow's delete key takes, so history and autosave see one ordinary edit. An
 * edge is only ever selected on an editable canvas, so the button never shows on a
 * published version.
 */
export function WorkflowEdge({
  id,
  source,
  target,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  sourceHandleId,
  markerEnd,
  selected,
  data,
}: EdgeProps<WorkflowFlowEdge>) {
  const t = useTranslations("workflows");
  const applyEdgeChanges = useWorkflowEditorStore((state) => state.applyEdgeChanges);
  const beginSplit = useWorkflowEditorStore((state) => state.beginSplit);
  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
    borderRadius: CORNER_RADIUS,
  });
  const variant = data?.variant ?? "data";
  const wire = useWireRunState(source, target);
  const motion = useRunMotion();
  const moving = motion === "live" && wire === "running";
  const completed = motion !== null && wire === "done";
  // On a run's canvas, how many items the step before handed along this wire.
  const items = useNodeRunSummary(source)?.items ?? null;
  const counted = items === null ? null : t("edgeItems", { count: items });
  const branch = useBranchWords(source, sourceHandleId ?? null) ?? data?.label;
  // As many letters as the gap between the two cards holds; the whole sentence on hover.
  const room = Math.max(MIN_LETTERS, Math.floor((Math.abs(targetX - sourceX) - 32) / LETTER));
  const words = branch && branch.length > room ? `${branch.slice(0, room - 1).trimEnd()}…` : branch;
  const label = [words, counted].filter(Boolean).join(" · ") || undefined;

  // Removing the edge removes the button that holds focus, so hand focus back to the
  // canvas region the shortcuts listen on, or Cmd+Z right after deleting does nothing.
  const remove = (button: Element) => {
    const region = button.closest<HTMLElement>('[data-workflow-region="canvas"]');
    applyEdgeChanges([{ id, type: "remove" }]);
    region?.focus();
  };
  // The click would otherwise reach the edge underneath and select it again.
  const onClick = (event: MouseEvent) => {
    event.stopPropagation();
    remove(event.currentTarget);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    remove(event.currentTarget);
  };
  // A branch label sits on the wire's midpoint; the button goes just below it.
  const buttonY = label ? labelY + 18 : labelY;

  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        className={
          wire !== null ? RUN_WIRE[wire] : selected ? SELECTED_CLASS : VARIANT_CLASS[variant]
        }
        label={label ?? undefined}
        labelX={labelX}
        labelY={labelY}
        labelBgPadding={[8, 4]}
        labelBgBorderRadius={10}
      />
      {words !== branch && <title>{branch}</title>}
      {/* Drawn rather than a marker, so it takes the wire's own colour in every state. */}
      <path
        data-edge-arrow
        aria-hidden="true"
        d="M -7 -3.5 L 0 0 L -7 3.5 Z"
        transform={`translate(${targetX}, ${targetY}) rotate(${ARROW_TURN[targetPosition]})`}
        className={cn(
          "pointer-events-none",
          wire !== null ? RUN_ARROW[wire] : selected ? SELECTED_ARROW : VARIANT_ARROW[variant],
        )}
      />
      {(moving || completed) && (
        <path
          data-run-packet
          aria-hidden="true"
          d={path}
          pathLength={1}
          fill="none"
          stroke="var(--color-success)"
          strokeWidth={3}
          strokeLinecap="round"
          strokeDasharray="0.09 0.91"
          className={
            completed ? "run-packet-finished pointer-events-none" : "run-packet pointer-events-none"
          }
        />
      )}
      {selected && (
        <g
          role="button"
          tabIndex={0}
          aria-label={t("deleteConnection")}
          transform={`translate(${labelX}, ${buttonY})`}
          // xyflow gives every edge `pointer-events: visibleStroke`, which the button
          // inherits: only its outline would take a click, and the disc would let one
          // fall through to the edge underneath.
          className="pointer-events-auto cursor-pointer"
          onClick={onClick}
          onKeyDown={onKeyDown}
        >
          <circle r={11} className="fill-background stroke-border" strokeWidth={1.5} />
          <X x={-5} y={-5} width={10} height={10} className="stroke-foreground" />
        </g>
      )}
      {(selected || data?.editable) && (
        <g
          role="button"
          // On every wire, but in the tab order only on the one selected.
          tabIndex={selected ? 0 : -1}
          aria-hidden={!selected}
          aria-label={t("insertOnConnection")}
          transform={`translate(${selected ? labelX - 28 : labelX}, ${buttonY})`}
          className={cn(
            "pointer-events-auto cursor-pointer transition-opacity",
            !selected && "opacity-0 group-hover/wire:opacity-100",
          )}
          onClick={(event) => {
            event.stopPropagation();
            beginSplit(id);
          }}
          onKeyDown={(event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            event.stopPropagation();
            beginSplit(id);
          }}
        >
          <circle r={11} className="fill-background stroke-border" strokeWidth={1.5} />
          <Plus x={-5} y={-5} width={10} height={10} className="stroke-foreground" />
        </g>
      )}
    </>
  );
}

/** The one custom edge type the canvas registers. */
export const edgeTypes = {
  workflow: WorkflowEdge,
};
