"use client";

import dynamic from "next/dynamic";
import { z } from "zod";

import type { ChartSpec } from "@/types";
import { ChartSkeleton } from "./chart-skeleton";

const chartPayload = z.object({
  kind: z.literal("chart"),
  chart_type: z.enum(["line", "bar", "pie", "area", "scatter"]),
  title: z.string(),
  data: z.array(z.record(z.string(), z.unknown())).min(1),
  x_key: z.string().default("x"),
  series: z
    .array(
      z.object({
        key: z.string(),
        label: z.string().nullish(),
        color: z.string().nullish(),
        sources: z
          .array(
            z
              .object({
                name: z.string().trim().min(1).max(160),
                retrieved_at: z.iso.datetime({ offset: true }).nullish(),
              })
              .nullable(),
          )
          .min(1)
          .max(500)
          .nullish(),
      }),
    )
    .default([]),
  style: z
    .object({
      palette: z.array(z.string()).nullish(),
      grid: z.boolean().optional(),
      legend: z.boolean().optional(),
      x_label: z.string().nullish(),
      y_label: z.string().nullish(),
      stacked: z.boolean().optional(),
    })
    .default({}),
});

/** Validate saved and streamed payloads before handing them to the chart renderer. */
export function parseChartResult(result: unknown): ChartSpec | null {
  let payload: unknown = result;
  if (typeof result === "string") {
    try {
      payload = JSON.parse(result);
    } catch {
      return null;
    }
  }
  const parsed = chartPayload.safeParse(payload);
  return parsed.success ? parsed.data : null;
}

/**
 * Recharts is a large dependency. It's only needed when an assistant message
 * actually contains a `create_chart` tool result, so the chart renderer lives in
 * `chart-message.impl.tsx` and is loaded on demand via `next/dynamic`. This keeps
 * recharts out of the initial chat bundle. `parseChartResult` stays a static,
 * synchronous export so callers can decide whether to render a chart without
 * pulling in recharts.
 *
 * `ssr: false` because Recharts' ResponsiveContainer measures the DOM. The
 * placeholder matches the chart card's height to avoid layout shift.
 */
const load = () => import("./chart-message.impl");

/** Fetch the renderer ahead of the chart: an agent drawing one will need it in a moment. */
export function warmChart(): void {
  // Offline, the chart asks again when it is drawn and says so itself.
  void load().catch(() => undefined);
}

export const ChartMessage = dynamic(() => load().then((m) => m.ChartMessage), {
  ssr: false,
  loading: () => <ChartSkeleton />,
});
