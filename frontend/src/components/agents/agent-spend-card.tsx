"use client";

import { useState, type ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { CapMeter } from "@/components/runs/cap-meter";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Skeleton,
  StepBars,
} from "@/components/ui";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { usePermissions } from "@/hooks/use-permissions";
import { useUsageStats } from "@/hooks/use-usage-stats";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";
import { Perm } from "@/types/permissions";

/** The calendar month a cap is a cap on, in UTC days as the server counts it. */
function thisMonth(): { from: string; to: string } {
  const to = new Date().toISOString().slice(0, 10);
  return { from: `${to.slice(0, 8)}01`, to };
}

/**
 * What a month costs if the rest of it goes like the days so far, today included.
 * `to` is the server's UTC day, so the reader's own clock plays no part.
 */
function atThisPace(spent: number, to: string): number {
  const today = new Date(`${to}T00:00:00Z`);
  const days = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0)).getUTCDate();
  return (spent / today.getUTCDate()) * days;
}

/**
 * What an agent has spent this month against the limit it may spend, a bar a day.
 * The limit is changed now and then and read every time, so its field (`children`)
 * waits behind a button. Someone who may not read runs sees the limit alone.
 */
export function AgentSpendCard({
  agentId,
  cap,
  canEdit,
  children,
}: {
  agentId: string;
  cap: number | null;
  canEdit: boolean;
  children: ReactNode;
}) {
  const t = useTranslations("pages.agents");
  const locale = useLocale();
  const { format } = useMoney();
  const { can } = usePermissions();
  const mayRead = can(Perm.runsView);
  const [month] = useState(thisMonth);
  const [editing, setEditing] = useState(false);
  const { usage, isLoading, error } = useUsageStats(month, {
    enabled: mayRead,
    filter: { agentId },
  });
  const spent = usage?.cost?.period_usd ?? null;
  const label = bucketLabeller(usage, locale);
  const against =
    cap === null
      ? t("spentThisMonth")
      : t("spentOfThisMonth", { cap: format(String(cap), locale) });
  const limit = cap === null ? t("noLimit") : format(String(cap), locale);
  const facts =
    spent === null
      ? []
      : [
          cap !== null && {
            label: t("spendLeft"),
            value: format(String(Math.max(0, cap - Number(spent))), locale),
          },
          {
            label: t("spendPace"),
            value: format(String(atThisPace(Number(spent), month.to)), locale),
          },
          usage?.total_runs != null && {
            label: t("spendRuns"),
            value: new Intl.NumberFormat(locale).format(usage.total_runs),
          },
          !!usage?.total_runs && {
            label: t("spendPerRun"),
            value: format(String(Number(spent) / usage.total_runs), locale),
          },
        ].filter((fact) => fact !== false);
  return (
    <section
      aria-label={t("monthlySpend")}
      data-tour="agent-limits"
      className="bg-card rounded-2xl border p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        {!mayRead ? (
          <div>
            <p className="text-3xl font-semibold tracking-tight tabular-nums">{limit}</p>
            <p className="text-muted-foreground mt-1 text-sm">{t("monthlyLimit")}</p>
          </div>
        ) : (
          <div>
            <p className="text-3xl font-semibold tracking-tight tabular-nums">
              {isLoading ? (
                <Skeleton className="h-9 w-24" />
              ) : error || spent === null ? (
                "—"
              ) : (
                format(spent, locale)
              )}
            </p>
            <p className="text-muted-foreground mt-1 text-sm">{against}</p>
          </div>
        )}
        {canEdit && (
          <Button variant="outline" onClick={() => setEditing(true)}>
            <SlidersHorizontal aria-hidden />
            {t(cap === null ? "setLimit" : "changeLimit")}
          </Button>
        )}
      </div>
      {spent !== null && cap !== null && (
        <div className="mt-4">
          <CapMeter spent={Number(spent)} cap={cap} label={`${format(spent, locale)} ${against}`} />
        </div>
      )}
      {facts.length > 0 && (
        <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 sm:flex sm:gap-x-12">
          {facts.map((fact) => (
            <div key={fact.label} className="min-w-0">
              <dt className="text-muted-foreground text-xs">{fact.label}</dt>
              <dd className="mt-1 text-base font-medium tabular-nums">{fact.value}</dd>
            </div>
          ))}
        </dl>
      )}
      <StepBars
        className="mt-5"
        label={t("spendByDay")}
        bars={timelineOf(usage).map((bucket) => ({
          key: bucket.start,
          value: Number(bucket.cost_usd),
          said: `${label(bucket)}: ${format(bucket.cost_usd, locale)}`,
        }))}
      />
      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent data-blur-behind className={DIALOG_CONFIRM}>
          <DialogHeader>
            <DialogTitle>{t("monthlyLimit")}</DialogTitle>
            <DialogDescription>{t("monthlyUsdHint")}</DialogDescription>
          </DialogHeader>
          <form
            id="monthly-limit"
            onSubmit={(event) => {
              event.preventDefault();
              setEditing(false);
            }}
          >
            {children}
          </form>
          <DialogFooter>
            <Button type="submit" form="monthly-limit">
              {t("limitDone")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
