"use client";

import { BookOpen } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import type { MouseHandlerDataParam } from "recharts";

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

export function useChartSources(spec: ChartSpec) {
  const t = useTranslations("chatChoices");
  const format = useFormatter();
  const [id, select] = useState("");
  const points = useMemo(() => sourcePoints(spec), [spec]);
  const selected = points.get(id);
  if (!points.size) return {};
  return {
    onAxisClick: ({ activeIndex }: MouseHandlerDataParam) =>
      select(activeIndex == null ? "" : String(activeIndex)),
    onSliceClick: (_: unknown, index: number) => select(String(index)),
    onScatterClick: (series: number) => (_: unknown, index: number) => select(`${series}:${index}`),
    panel: (
      <div className="mt-3 border-t pt-2 text-sm">
        <label className="text-muted-foreground flex min-h-9 items-center gap-2 text-xs">
          <BookOpen className="size-4 shrink-0" aria-hidden />
          <select
            aria-label={t("sources")}
            value={selected ? id : ""}
            className="bg-card focus-visible:ring-ring min-h-9 min-w-0 cursor-pointer rounded-lg py-1 pe-1 focus-visible:ring-2"
            onChange={(event) => select(event.currentTarget.value)}
          >
            <option value="">{t("sources")}</option>
            {Array.from(points, ([key, point]) => (
              <option key={key} value={key}>
                {point.label}
              </option>
            ))}
          </select>
        </label>
        <div aria-live="polite" className="space-y-2 break-words">
          {selected?.values.map(({ series, value, source }, i) => (
            <div key={i}>
              <div className="font-medium">
                {series} · {format.number(value)}
              </div>
              <div>{source.name}</div>
              {source.retrieved_at && (
                <time className="text-muted-foreground text-xs" dateTime={source.retrieved_at}>
                  {t("retrieved", {
                    time: format.dateTime(new Date(source.retrieved_at), {
                      dateStyle: "medium",
                      timeStyle: "short",
                    }),
                  })}
                </time>
              )}
            </div>
          ))}
        </div>
      </div>
    ),
  };
}
