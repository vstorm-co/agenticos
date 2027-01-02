"use client";

import {
  CHART_TOOLTIP_CONTENT as TOOLTIP_CONTENT,
  CHART_TOOLTIP_LABEL as TOOLTIP_LABEL,
  CHART_TOOLTIP_ITEM as TOOLTIP_ITEM,
} from "@/lib/chart-styles";

import { memo, useId, useMemo, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ChartNoAxesColumn, Hash, Table2, type LucideIcon } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ReferenceDot,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { IconButton } from "@/components/ui/icon-button";
import { cn } from "@/lib/utils";
import type { ChartSpec } from "@/types";
import { ChartFigure, ChartTable, keyPoint } from "./chart-readings";
import { useChartSources } from "./chart-sources";

// One series is drawn in the page's own ink; several need telling apart. The agent
// can override per-series colors or the whole palette via spec.style.palette.
const DEFAULT_PALETTE = [
  "var(--color-foreground)",
  // Written out: Tailwind leaves a theme colour out of the page unless it reads its name.
  "var(--color-series-1)",
  "var(--color-series-2)",
  "var(--color-series-3)",
  "var(--color-series-4)",
  "var(--color-series-5)",
  "var(--color-series-6)",
  "var(--color-series-7)",
  "var(--color-series-8)",
];

// Recharts renders raw SVG, so it can't use Tailwind classes - it must read
// the app's CSS theme variables inline. These resolve to the right values in
// both light and dark mode automatically.
const AXIS_TICK = { fill: "var(--color-muted-foreground)", fontSize: 12 } as const;
const AXIS_LINE = { stroke: "var(--color-border)" } as const;
const GRID_STROKE = "var(--color-border)";

const LEGEND_STYLE = { fontSize: 12, paddingTop: 6 } as const;

const LINE_CURSOR = {
  stroke: "var(--color-muted-foreground)",
  strokeOpacity: 0.4,
  strokeDasharray: "3 3",
} as const;
const BAR_CURSOR = { fill: "var(--color-muted)", fillOpacity: 0.5 } as const;

/** Compact axis numbers: 60000 → 60k, 1_500_000 → 1.5M. Tooltip keeps the
 *  exact value; only the axis ticks are abbreviated to stop them colliding. */
function compact(value: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return String(value);
  const abs = Math.abs(value);
  if (abs >= 1e9) return `${(value / 1e9).toFixed(1).replace(/\.0$/, "")}B`;
  if (abs >= 1e6) return `${(value / 1e6).toFixed(1).replace(/\.0$/, "")}M`;
  if (abs >= 1e3) return `${(value / 1e3).toFixed(1).replace(/\.0$/, "")}k`;
  return String(value);
}

type Reading = "chart" | "table" | "figure";
/**
 * The rows with numbers along the bottom, where every one is a number and they only
 * grow - years, mostly. Spaced as words, 1970 to 2019 took the room of 2019 to 2020
 * and the line told another story.
 */
export function numbered(spec: ChartSpec): Record<string, unknown>[] | null {
  if (spec.chart_type !== "line" && spec.chart_type !== "area") return null;
  const at = spec.data.map((row) => {
    const x = row[spec.x_key];
    return typeof x === "number" || (typeof x === "string" && /^-?\d+(\.\d+)?$/.test(x.trim()))
      ? Number(x)
      : NaN;
  });
  if (at.length < 2 || !at.every((x, i) => Number.isFinite(x) && (i === 0 || x > at[i - 1]!)))
    return null;
  return spec.data.map((row, i) => ({ ...row, [spec.x_key]: at[i] }));
}

const READINGS: [Reading, LucideIcon][] = [
  ["chart", ChartNoAxesColumn],
  ["table", Table2],
  ["figure", Hash],
];

/**
 * Memoized so it only re-renders when the chart `spec` actually changes. During
 * streaming, MessageItem re-renders on every text/thinking delta - without
 * memoization, Recharts' ResponsiveContainer + ResizeObserver fire on each one
 * and can momentarily report container size as -1 mid-layout. That triggers a
 * `setState` inside Recharts' internal `RenderedTicksReporter` which feeds
 * back into the store-subscribed re-render chain → infinite update loop.
 */
export const ChartMessage = memo(ChartMessageInner);

function ChartMessageInner({ spec }: { spec: ChartSpec }) {
  const t = useTranslations("chat.tools.chartReading");
  const locale = useLocale();
  const [reading, setReading] = useState<Reading>("chart");
  const sources = useChartSources(spec);
  // Two area charts in one answer each need their own fill.
  const fillId = useId();
  const number = new Intl.NumberFormat(locale);
  // Two lines have two highest points, and a label on each is a chart nobody can read.
  const key = spec.series.length === 1 ? keyPoint(spec, "peak") : null;
  const byNumber = useMemo(() => numbered(spec), [spec]);
  const data = byNumber ?? spec.data;
  const peak = key && (
    <ReferenceDot
      x={byNumber ? Number(key.x) : key.x}
      y={key.value}
      r={spec.chart_type === "bar" ? 0 : 4}
      fill="var(--color-foreground)"
      stroke="var(--color-card)"
      strokeWidth={2}
      label={{
        value: number.format(key.value),
        position: "top",
        fill: "var(--color-foreground)",
        fontSize: 12,
        fontWeight: 600,
      }}
    />
  );
  const palette = useMemo(
    () =>
      spec.style?.palette && spec.style.palette.length > 0 ? spec.style.palette : DEFAULT_PALETTE,
    [spec.style],
  );

  const colorFor = (index: number, override?: string | null) =>
    override || palette[index % palette.length];

  const showGrid = spec.style?.grid !== false;
  // The line under the title already names a lone series; a pie's legend names its slices.
  const showLegend =
    spec.style?.legend !== false && (spec.series.length > 1 || spec.chart_type === "pie");
  // What a slice is of the whole, beside its name: an angle is hard to read off.
  const sliceKey = spec.series[0]?.key ?? "value";
  const sliceOf = (row: unknown) => Number((row as Record<string, unknown>)[sliceKey]);
  const parts = spec.chart_type === "pie" ? spec.data.map(sliceOf) : [];
  const whole = parts.every((part) => part >= 0) ? parts.reduce((sum, part) => sum + part, 0) : 0;
  const percent = new Intl.NumberFormat(locale, { style: "percent" });
  const stacked = spec.style?.stacked === true;
  const scatter = spec.chart_type === "scatter";
  // What is measured, in words under the title rather than turned on its side by the
  // axis. A scatter chart measures two things, so there each axis keeps its name.
  const xLabel = scatter ? (spec.style?.x_label ?? undefined) : undefined;
  const yLabel = scatter ? (spec.style?.y_label ?? undefined) : undefined;
  const only = spec.series.length === 1 ? spec.series[0] : undefined;
  const measured = scatter
    ? null
    : [spec.style?.y_label ?? only?.label ?? only?.key, spec.style?.x_label]
        .filter(Boolean)
        .join(" · ");

  const margin = { top: 20, right: 18, bottom: 6, left: yLabel ? 12 : 0 };

  // The axis reserves the room for its own title, rather than the title being
  // nudged into the margin below it.
  //
  // It used to be drawn at `insideBottom` with `offset: -10`, which puts it ten
  // pixels *past* the bottom of the axis band - and the legend sits at
  // `bottom: margin.bottom` (`recharts/lib/component/Legend.js`), measured from the
  // foot of the container with its own height subtracted from the plot above it. So
  // the title landed inside the legend's row and "Miesiąc" was drawn over
  // "Sprzedaż". No margin can separate them, because one is positioned from the top
  // of the legend band and the other from the bottom of the container.
  //
  // Giving `XAxis` a taller `height` fixes it at the source: Recharts subtracts that
  // from the plot area, so the ticks and the title share a band the legend is laid
  // out beneath. `offset: 0` then keeps the title inside it.
  const xAxisHeight = xLabel ? 48 : undefined;
  const xAxisLabel = xLabel
    ? {
        value: xLabel,
        position: "insideBottom" as const,
        offset: 0,
        fill: "var(--color-muted-foreground)",
        fontSize: 12,
      }
    : undefined;

  const xAxis = (
    <XAxis
      dataKey={spec.x_key}
      {...(byNumber && {
        type: "number" as const,
        domain: ["dataMin", "dataMax"],
        ticks: byNumber.map((row) => row[spec.x_key] as number),
        interval: "preserveStartEnd" as const,
        minTickGap: 16,
      })}
      tick={AXIS_TICK}
      tickLine={false}
      axisLine={AXIS_LINE}
      tickMargin={8}
      height={xAxisHeight}
      label={xAxisLabel}
    />
  );

  const yAxis = (
    <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} tickFormatter={compact} width={44} />
  );

  const grid = showGrid ? <CartesianGrid stroke={GRID_STROKE} vertical={false} /> : null;

  const tooltip = (cursor: object) => (
    <Tooltip
      contentStyle={TOOLTIP_CONTENT}
      labelStyle={TOOLTIP_LABEL}
      itemStyle={TOOLTIP_ITEM}
      cursor={cursor}
      formatter={(value) => (typeof value === "number" ? number.format(value) : value)}
    />
  );

  const legend = showLegend ? (
    <Legend
      wrapperStyle={LEGEND_STYLE}
      iconType="circle"
      iconSize={9}
      // In the order the agent gave them, not by name.
      itemSorter={null}
      formatter={(value: string, entry) => (
        <span className="text-foreground">
          {value}
          {whole > 0 && (
            <span className="text-muted-foreground tabular-nums">
              {" "}
              {percent.format(sliceOf(entry.payload) / whole)}
            </span>
          )}
        </span>
      )}
    />
  ) : null;

  const renderChart = () => {
    switch (spec.chart_type) {
      case "bar":
        return (
          <BarChart data={data} margin={margin} onClick={sources.onAxisClick}>
            {grid}
            {xAxis}
            {yAxis}
            {tooltip(BAR_CURSOR)}
            {legend}
            {spec.series.map((s, i) => (
              <Bar
                key={s.key}
                dataKey={s.key}
                name={s.label ?? s.key}
                fill={colorFor(i, s.color)}
                stackId={stacked ? "stack" : undefined}
                // Only the end of a stack is its end; its parts are told apart by a gap.
                radius={!stacked || i === spec.series.length - 1 ? [4, 4, 0, 0] : 0}
                stroke={stacked ? "var(--color-card)" : undefined}
                strokeWidth={stacked ? 2 : 0}
                maxBarSize={40}
              />
            ))}
            {peak}
          </BarChart>
        );
      case "area":
        return (
          <AreaChart data={data} margin={margin} onClick={sources.onAxisClick}>
            <defs>
              {spec.series.map((s, i) => (
                <linearGradient key={s.key} id={`${fillId}-${i}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={colorFor(i, s.color)} stopOpacity={0.18} />
                  <stop offset="95%" stopColor={colorFor(i, s.color)} stopOpacity={0.02} />
                </linearGradient>
              ))}
            </defs>
            {grid}
            {xAxis}
            {yAxis}
            {tooltip(LINE_CURSOR)}
            {legend}
            {spec.series.map((s, i) => (
              <Area
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label ?? s.key}
                stroke={colorFor(i, s.color)}
                strokeWidth={2}
                fill={`url(#${fillId}-${i})`}
                stackId={stacked ? "stack" : undefined}
              />
            ))}
            {peak}
          </AreaChart>
        );
      case "pie": {
        return (
          <PieChart>
            {tooltip({})}
            {legend}
            <Pie
              onClick={sources.onSliceClick}
              data={spec.data}
              dataKey={sliceKey}
              nameKey={spec.x_key}
              cx="50%"
              cy="50%"
              innerRadius="56%"
              outerRadius="82%"
              paddingAngle={2}
              stroke="var(--color-background)"
              strokeWidth={2}
            >
              {spec.data.map((_, i) => (
                <Cell key={i} fill={colorFor(i)} />
              ))}
            </Pie>
          </PieChart>
        );
      }
      case "scatter": {
        // Recharts ScatterChart needs type="number" on both axes and determines
        // coordinates from axis dataKeys - not from Scatter's own dataKey.
        const yKey = spec.series[0]?.key ?? "y";

        const scatterXAxis = (
          <XAxis
            type="number"
            dataKey={spec.x_key}
            tick={AXIS_TICK}
            tickLine={false}
            axisLine={AXIS_LINE}
            tickMargin={8}
            domain={["dataMin - 0.5", "dataMax + 0.5"]}
            height={xAxisHeight}
            label={xAxisLabel}
          />
        );

        const scatterYAxis = (
          <YAxis
            type="number"
            dataKey={yKey}
            tick={AXIS_TICK}
            tickLine={false}
            axisLine={AXIS_LINE}
            width={48}
            domain={["dataMin - 0.5", "dataMax + 0.5"]}
            label={
              yLabel
                ? {
                    value: yLabel,
                    angle: -90,
                    position: "insideLeft",
                    offset: 4,
                    style: {
                      textAnchor: "middle",
                      fill: "var(--color-muted-foreground)",
                      fontSize: 12,
                    },
                  }
                : undefined
            }
          />
        );

        // Detect how the agent structured the data:
        // A) series keys ARE y-field names in each row → filter rows per series
        // B) series keys ARE category values in a string column → group by that column
        const seriesAreYFields =
          spec.series.length > 0 &&
          spec.series.every((s) =>
            spec.data.some((row) => s.key in row && typeof row[s.key] === "number"),
          );

        if (seriesAreYFields) {
          return (
            <ScatterChart margin={margin}>
              {showGrid && <CartesianGrid stroke={GRID_STROKE} />}
              {scatterXAxis}
              {scatterYAxis}
              {tooltip(LINE_CURSOR)}
              {legend}
              {spec.series.map((s, i) => {
                const pts = spec.data
                  .filter((row) => row[s.key] !== undefined && row[s.key] !== null)
                  .map((row) => ({ ...row, [yKey]: row[s.key] }));
                return (
                  <Scatter
                    key={s.key}
                    data={pts}
                    onClick={sources.onScatterClick?.(i)}
                    name={s.label ?? s.key}
                    fill={colorFor(i, s.color)}
                  />
                );
              })}
            </ScatterChart>
          );
        }

        // Category grouping: find a string column whose unique values match series keys
        const firstRow = spec.data[0] ?? {};
        const categoryField = Object.keys(firstRow).find(
          (k) =>
            k !== spec.x_key &&
            typeof firstRow[k] === "string" &&
            spec.series.some((s) => spec.data.some((row) => row[k] === s.key)),
        );

        if (categoryField && spec.series.length > 1) {
          return (
            <ScatterChart margin={margin}>
              {showGrid && <CartesianGrid stroke={GRID_STROKE} />}
              {scatterXAxis}
              {scatterYAxis}
              {tooltip(LINE_CURSOR)}
              {legend}
              {spec.series.map((s, i) => (
                <Scatter
                  key={s.key}
                  data={spec.data.filter((row) => row[categoryField] === s.key)}
                  name={s.label ?? s.key}
                  fill={colorFor(i, s.color)}
                />
              ))}
            </ScatterChart>
          );
        }

        // Fallback: single scatter with all points
        return (
          <ScatterChart margin={margin}>
            {showGrid && <CartesianGrid stroke={GRID_STROKE} />}
            {scatterXAxis}
            {scatterYAxis}
            {tooltip(LINE_CURSOR)}
            {legend}
            <Scatter
              data={spec.data}
              name={spec.series[0]?.label ?? "Data"}
              fill={colorFor(0, spec.series[0]?.color)}
            />
          </ScatterChart>
        );
      }
      case "line":
      default:
        return (
          <LineChart data={data} margin={margin} onClick={sources.onAxisClick}>
            {grid}
            {xAxis}
            {yAxis}
            {tooltip(LINE_CURSOR)}
            {legend}
            {spec.series.map((s, i) => (
              <Line
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label ?? s.key}
                stroke={colorFor(i, s.color)}
                dot={false}
                activeDot={{ r: 4 }}
                strokeWidth={2}
              />
            ))}
            {peak}
          </LineChart>
        );
    }
  };

  return (
    <div className="bg-card step-card-in overflow-hidden rounded-2xl border p-4 sm:p-5">
      <div className="mb-4 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-foreground text-base font-medium">{spec.title}</p>
          {measured && <p className="text-muted-foreground text-sm">{measured}</p>}
        </div>
        <div role="group" className="flex shrink-0 gap-0.5 rounded-lg border p-0.5">
          {READINGS.map(([name, Icon]) => (
            <IconButton
              key={name}
              aria-label={t(name)}
              title={t(name)}
              aria-pressed={reading === name}
              onClick={() => setReading(name)}
              className={cn("touch:size-9 size-7", reading === name && "bg-accent text-foreground")}
            >
              <Icon className="size-4" aria-hidden />
            </IconButton>
          ))}
        </div>
      </div>
      {/* One height for all three, so choosing another never moves the answer. */}
      <div
        key={reading}
        data-chart
        className="h-[300px] w-full"
        style={{ minWidth: 1, minHeight: 1 }}
      >
        {reading === "chart" ? (
          <ResponsiveContainer width="100%" height="100%" minWidth={1} minHeight={1}>
            {renderChart()}
          </ResponsiveContainer>
        ) : reading === "table" ? (
          <ChartTable spec={spec} />
        ) : (
          <ChartFigure spec={spec} />
        )}
      </div>
      {sources.panel}
    </div>
  );
}
