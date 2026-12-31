"use client";

import { useMemo, useState } from "react";
import {
  ReactFlow,
  ReactFlowProvider,
  useStore,
  type FitViewOptions,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { useTranslations } from "next-intl";

import { ZoomBar } from "@/components/workflows/canvas/zoom-bar";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useResolvedTheme } from "@/hooks/use-resolved-theme";
import { cn } from "@/lib/utils";
import {
  layoutAreas,
  matchesWikiPage,
  type WikiArea,
  type WikiDot,
  type WikiLine,
} from "@/lib/wiki-areas";
import type { WikiGraph } from "@/lib/wiki-graph";
import "@xyflow/react/dist/style.css";

type AreaNode = Node<{ area: WikiArea }, "area">;
type LinesNode = Node<
  { lines: WikiLine[]; pointed: string | null; shown: ReadonlySet<string> },
  "lines"
>;
type DotNode = Node<
  {
    dot: WikiDot;
    faded: boolean;
    onOpen: (path: string) => void;
    onPoint: (path: string | null) => void;
  },
  "dot"
>;

const NODE_TYPES = { area: Area, lines: Lines, dot: Dot };
/** Clear of the zoom bar at the bottom. */
const FIT: FitViewOptions = {
  padding: { top: "12px", left: "12px", right: "12px", bottom: "72px" },
  maxZoom: 1.25,
};
/** The button around a dot: big enough for a finger. */
const HIT = 44;
/** Under this zoom the files' names would be too small to read. */
const NAMES_FROM = 0.6;

/** The project's folders as areas, its files as dots inside, and what links them. */
export function WikiAreas({
  graph,
  search,
  onOpen,
}: {
  graph: WikiGraph;
  search: string;
  onOpen: (path: string) => void;
}) {
  const t = useTranslations("wikiGraph");
  const theme = useResolvedTheme();
  const phone = usePhoneLayout();
  const [pointed, onPoint] = useState<string | null>(null);
  const layout = useMemo(() => layoutAreas(graph, phone ? 0.75 : 1.8), [graph, phone]);
  const nodes = useMemo(() => {
    const shown = new Set(
      graph.pages.filter((page) => matchesWikiPage(page, search)).map((page) => page.path),
    );
    return [
      ...layout.areas.map((area): AreaNode => ({
        id: `area:${area.folder}`,
        type: "area",
        position: { x: area.x - area.radius, y: area.y - area.radius },
        width: area.radius * 2,
        height: area.radius * 2,
        zIndex: 0,
        data: { area },
      })),
      {
        id: "lines",
        type: "lines",
        position: { x: 0, y: 0 },
        width: 1,
        height: 1,
        zIndex: 1,
        data: { lines: layout.lines, pointed, shown },
      } satisfies LinesNode,
      ...layout.dots.map((dot): DotNode => ({
        id: dot.page.path,
        type: "dot",
        position: { x: dot.x - HIT / 2, y: dot.y - HIT / 2 },
        width: HIT,
        height: HIT,
        zIndex: 2,
        data: { dot, faded: !shown.has(dot.page.path), onOpen, onPoint },
      })),
    ];
  }, [graph, layout, search, pointed, onOpen]);

  return (
    <div className="relative min-h-88 flex-1 sm:min-h-112">
      <ReactFlowProvider>
        <ReactFlow
          key={phone ? "phone" : "wide"}
          nodes={nodes}
          nodeTypes={NODE_TYPES}
          nodesDraggable={false}
          nodesConnectable={false}
          nodesFocusable={false}
          elementsSelectable={false}
          minZoom={0.15}
          maxZoom={2}
          fitView
          // A phone opens on the largest folder: all of them at once are too small to read.
          fitViewOptions={
            phone && layout.areas[0]
              ? { ...FIT, nodes: [{ id: `area:${layout.areas[0].folder}` }] }
              : FIT
          }
          colorMode={theme}
          proOptions={{ hideAttribution: true }}
          aria-label={t("title")}
          className="!bg-transparent"
        >
          <ZoomBar fitOptions={FIT} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}

function Area({ data: { area } }: NodeProps<AreaNode>) {
  const t = useTranslations("wikiGraph");
  // The name keeps its size on a small picture, where the areas shrink.
  const scale = useStore((state) => Math.max(1, Math.round(10 / state.transform[2]) / 10));
  return (
    <div
      className="size-full rounded-full"
      // i18n-exempt: a CSS colour, never user-facing text.
      style={{ background: `color-mix(in srgb, ${area.tint} 9%, transparent)` }}
    >
      <p
        title={area.folder || undefined}
        className="text-muted-foreground absolute inset-x-0 -top-7 origin-bottom truncate text-center text-sm"
        style={{ transform: `scale(${scale})` }}
      >
        {area.folder.split("/").at(-1) || t("rootFolder")}
      </p>
    </div>
  );
}

function Lines({ data: { lines, pointed, shown } }: NodeProps<LinesNode>) {
  return (
    <svg aria-hidden className="pointer-events-none overflow-visible" width={1} height={1}>
      {lines.map(({ source, target, path }) => {
        const near = pointed === source || pointed === target;
        return (
          <path
            key={JSON.stringify([source, target])}
            d={path}
            fill="none"
            className={cn(
              "transition-opacity duration-200 motion-reduce:transition-none",
              near ? "stroke-foreground opacity-80" : "stroke-muted-foreground opacity-45",
              (pointed !== null && !near) || !shown.has(source) || !shown.has(target)
                ? "opacity-15"
                : undefined,
            )}
            strokeWidth={1.25}
          />
        );
      })}
    </svg>
  );
}

function Dot({ data: { dot, faded, onOpen, onPoint } }: NodeProps<DotNode>) {
  const named = useStore((state) => state.transform[2] >= NAMES_FROM);
  return (
    <button
      type="button"
      title={dot.page.path}
      aria-label={dot.page.title}
      onClick={() => onOpen(dot.page.path)}
      onPointerEnter={() => onPoint(dot.page.path)}
      onPointerLeave={() => onPoint(null)}
      onFocus={() => onPoint(dot.page.path)}
      onBlur={() => onPoint(null)}
      className={cn(
        "nopan group pointer-events-auto relative grid size-full cursor-pointer place-items-center rounded-full transition-opacity duration-200 motion-reduce:transition-none",
        faded && "opacity-25",
      )}
    >
      <span
        className="ring-foreground/15 rounded-full ring-1 transition-transform duration-200 group-hover:scale-125 motion-reduce:transition-none"
        style={{ width: dot.radius * 2, height: dot.radius * 2, background: dot.tint }}
      />
      {named && (
        <span
          className="text-foreground pointer-events-none absolute left-1/2 line-clamp-2 w-30 -translate-x-1/2 text-center text-xs leading-4 break-words"
          style={{ top: HIT / 2 + dot.radius + 6 }}
        >
          {dot.page.title}
        </span>
      )}
    </button>
  );
}
