"use client";

import Link from "next/link";
import {
  Activity,
  Boxes,
  CalendarClock,
  Cpu,
  Database,
  MapPinned,
  Zap,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { useSystemHealth } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { CheckStatus } from "@/types/admin";
import { CardRows } from "../primitives/card-rows";
import { StatusWord, Tile, type StatusTone } from "../primitives/status-list";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** An icon per service this card knows; a check of any other name takes the last resort. */
const ICON: Record<string, LucideIcon> = {
  database: Database,
  redis: Zap,
  vector_store: Boxes,
  model_access: Cpu,
  scheduler: CalendarClock,
  map_tiles: MapPinned,
};
const NAMED = new Set(Object.keys(ICON));

const TONE: Record<CheckStatus, StatusTone> = {
  healthy: "ok",
  unhealthy: "err",
  unconfigured: "warn",
  not_checked: "neutral",
};
/** What needs somebody first. */
const ORDER: Record<CheckStatus, number> = {
  unhealthy: 0,
  unconfigured: 1,
  not_checked: 2,
  healthy: 3,
};

/** Whether the services the deployment stands on answer, whatever is wrong on top. */
export function HealthWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.health");
  const { health, isLoading, error, refetch } = useSystemHealth();
  // Map tiles are optional: a deployment without them is not missing anything.
  const checks = (
    health?.checks.filter(
      (check) => check.key !== "map_tiles" || check.status !== "unconfigured",
    ) ?? []
  ).toSorted((a, b) => ORDER[a.status] - ORDER[b.status]);

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : checks.length === 0 ? (
        <WidgetEmpty widget="health" />
      ) : (
        <CardRows
          rows={checks.map((check) => {
            const Icon = ICON[check.key] ?? Activity;
            const word = t(`status.${check.status}`);
            return {
              id: check.key,
              mark: (
                <Tile>
                  <Icon aria-hidden />
                </Tile>
              ),
              title: NAMED.has(check.key)
                ? t(`services.${check.key}`)
                : check.key.replace(/_/g, " "),
              sub: check.status === "healthy" ? undefined : check.detail,
              ...(check.key === "model_access" && check.status !== "healthy"
                ? {
                    action: (
                      <Button asChild size="sm">
                        <Link href={ROUTES.VAULT}>{t("setUpModels")}</Link>
                      </Button>
                    ),
                  }
                : { end: <StatusWord tone={TONE[check.status]}>{word}</StatusWord> }),
            };
          })}
        />
      )}
    </WidgetFrame>
  );
}
