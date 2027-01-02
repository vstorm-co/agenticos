"use client";

import { ChevronDown } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import type { MouseHandlerDataParam } from "recharts";

import { DisclosureContent } from "@/components/ui/disclosure-content";
import { cn } from "@/lib/utils";
import type { ChartSpec } from "@/types";
import type { ChartSource } from "@/types/chat";

interface Point {
  label: string;
  values: { series: string; value: number; source: ChartSource }[];
}

/** Axis clicks identify the row. Each scatter series instead indexes its own points. */
function sourcePoints(spec: ChartSpec) {
  const points = new Map<string, Point>();
  const series = spec.chart_type === "pie" ? spec.series.slice(0, 1) : spec.series;
  series.forEach(({ key, label, sources }, seriesIndex) => {
    if (!sources?.some(Boolean)) return;
    const rows =
      spec.chart_type === "scatter" ? spec.data.filter((row) => row[key] != null) : spec.data;
    if (sources.length !== 1 && sources.length !== rows.length) return;
    rows.forEach((row, index) => {
      const source = sources.length === 1 ? sources[0] : sources[index];
      const x = row[spec.x_key];
      const value = row[key];
      if (!source || (typeof x !== "number" && typeof x !== "string") || typeof value !== "number")
        return;
      const name = label ?? key;
      const scatter = spec.chart_type === "scatter";
      const id = scatter ? `${seriesIndex}:${index}` : String(index);
      const point: Point = points.get(id) ?? {
        label: scatter ? `${name} · ${x}` : String(x),
        values: [],
      };
      point.values.push({ series: name, value, source });
      points.set(id, point);
    });
  });
  return points;
}

/** Each source once, with the points it gave. */
function bySource(points: Map<string, Point>) {
  const groups = new Map<string, { source: ChartSource; labels: string[] }>();
  for (const { label, values } of points.values())
    for (const { source } of values) {
      const id = `${source.name}\n${source.retrieved_at ?? ""}`;
      const group = groups.get(id) ?? { source, labels: [] };
      if (!group.labels.includes(label)) group.labels.push(label);
      groups.set(id, group);
    }
  return [...groups];
}

export function useChartSources(spec: ChartSpec) {
  const t = useTranslations("chatChoices");
  const format = useFormatter();
  const triggerId = useId();
  const [open, setOpen] = useState(false);
  const [id, select] = useState("");
  const points = useMemo(() => sourcePoints(spec), [spec]);
  const groups = useMemo(() => bySource(points), [points]);
  const selected = points.get(id);
  if (!points.size) return {};
  const retrieved = (source: ChartSource) =>
    source.retrieved_at && (
      <time className="text-muted-foreground text-xs" dateTime={source.retrieved_at}>
        {t("retrieved", {
          time: format.dateTime(new Date(source.retrieved_at), {
            dateStyle: "medium",
            timeStyle: "short",
          }),
        })}
      </time>
    );
  return {
    onAxisClick: ({ activeIndex }: MouseHandlerDataParam) =>
      select(activeIndex == null ? "" : String(activeIndex)),
    onSliceClick: (_: unknown, index: number) => select(String(index)),
    onScatterClick: (series: number) => (_: unknown, index: number) => select(`${series}:${index}`),
    panel: (
      <div className="mt-2 text-sm">
        {/* The point last clicked in the chart, and where its number came from. */}
        <div aria-live="polite" className="space-y-2 wrap-anywhere">
          {selected?.values.map(({ series, value, source }, i) => (
            <div key={i} className="pb-2">
              <p className="font-medium">
                {selected.label} · {series} · {format.number(value)}
              </p>
              <p className="text-muted-foreground">{source.name}</p>
              {retrieved(source)}
            </div>
          ))}
        </div>
        <button
          type="button"
          id={triggerId}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:min-h-10 -ml-1 inline-flex min-h-7 items-center gap-1 rounded-md px-1 text-xs transition-colors outline-none focus-visible:ring-2"
        >
          {t("sources")} · {groups.length}
          <ChevronDown
            aria-hidden
            className={cn("size-3.5 transition-transform", open && "rotate-180")}
          />
        </button>
        <DisclosureContent open={open} triggerId={triggerId}>
          <ul className="space-y-2 pt-1 wrap-anywhere">
            {groups.map(([key, { source, labels }]) => (
              <li key={key}>
                <p>{source.name}</p>
                <p className="text-muted-foreground line-clamp-2 text-xs">{labels.join(", ")}</p>
                {retrieved(source)}
              </li>
            ))}
          </ul>
        </DisclosureContent>
      </div>
    ),
  };
}
