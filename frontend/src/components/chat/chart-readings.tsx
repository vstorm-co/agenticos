"use client";

import { useLocale } from "next-intl";

import type { ChartSpec } from "@/types";

function numberAt(row: Record<string, unknown> | undefined, key: string): number | null {
  const value = row?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** The point worth naming in the first series: its highest, or its latest. */
export function keyPoint(
  spec: ChartSpec,
  which: "peak" | "latest",
): { x: string | number; value: number } | null {
  const key = spec.series[0]?.key;
  if (key === undefined) return null;
  const points = spec.data.flatMap((row) => {
    const value = numberAt(row, key);
    const x = row[spec.x_key];
    return value !== null && (typeof x === "string" || typeof x === "number") ? [{ x, value }] : [];
  });
  const latest = points.at(-1);
  if (latest === undefined || which === "latest") return latest ?? null;
  return points.reduce((top, point) => (point.value > top.value ? point : top));
}

/** The chart's own numbers, exact, in rows. */
export function ChartTable({ spec }: { spec: ChartSpec }) {
  const locale = useLocale();
  const shown = (value: unknown) =>
    typeof value === "number"
      ? new Intl.NumberFormat(locale).format(value)
      : value === null || value === undefined
        ? ""
        : String(value);
  return (
    <div className="h-full scrollbar-thin overflow-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-muted-foreground border-b text-xs">
            <th className="py-2 pr-3 text-start font-medium">
              {spec.style?.x_label ?? spec.x_key}
            </th>
            {spec.series.map((series) => (
              <th key={series.key} className="py-2 pl-3 text-end font-medium">
                {series.label ?? series.key}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {spec.data.map((row, index) => (
            <tr key={index} className="border-border/60 border-b last:border-0">
              <td className="py-2 pr-3">{shown(row[spec.x_key])}</td>
              {spec.series.map((series) => (
                <td key={series.key} className="py-2 pl-3 text-end tabular-nums">
                  {shown(row[series.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One number for the whole chart: where a line stands now, or the tallest bar. */
export function ChartFigure({ spec }: { spec: ChartSpec }) {
  const locale = useLocale();
  const runs = spec.chart_type === "line" || spec.chart_type === "area";
  const point = keyPoint(spec, runs ? "latest" : "peak");
  return (
    <div className="grid h-full place-content-center gap-1 text-center">
      <p className="text-6xl font-semibold tracking-tight tabular-nums">
        {point ? new Intl.NumberFormat(locale).format(point.value) : "–"}
      </p>
      {point && (
        <p className="text-muted-foreground text-sm">
          {spec.series[0]?.label ? `${spec.series[0].label} · ${point.x}` : point.x}
        </p>
      )}
    </div>
  );
}
