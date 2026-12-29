"use client";

import type { ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useUsageStats } from "@/hooks";
import { useLocalClock } from "@/hooks/use-local-clock";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useWaitingOnMe, waitingOn } from "@/hooks/use-waiting-on-me";
import { useAuthStore } from "@/stores";
import type { Period } from "@/lib/dashboard/period";
import { PageHeader } from "./page-header";

/** What a greeting calls a person: the first word of their name, else their address's local part. */
export function firstName(
  fullName: string | null | undefined,
  email: string | undefined,
): string | null {
  const given = fullName?.trim().split(/\s+/)[0];
  if (given) return given;
  return email?.split("@")[0] || null;
}

/** Which greeting the hour asks for. */
export function partOfDay(hour: number): "night" | "morning" | "afternoon" | "evening" {
  if (hour < 6) return "night";
  if (hour < 12) return "morning";
  return hour < 18 ? "afternoon" : "evening";
}

/** One stable greeting and action layout for every dashboard scope. */
export function DashboardHeader({
  description,
  actions,
}: {
  description: ReactNode;
  actions?: ReactNode;
}) {
  const t = useTranslations("dashboard.greeting");
  const locale = useLocale();
  const user = useAuthStore((state) => state.user);
  const now = useLocalClock();
  const greeting = now === null ? "night" : partOfDay(now.getHours());
  const name = firstName(user?.full_name, user?.email);
  const salutation = name === null ? t(greeting) : t(`${greeting}Named`, { name });
  return (
    <PageHeader
      // On a phone the action sits beside the greeting rather than on a row of
      // its own under the summary, which keeps the room of its longest version so
      // the views below it stay put as one is swapped for another.
      className="mb-4 max-md:[&_.page-actions]:order-none max-md:[&_p.line-clamp-1]:line-clamp-2 max-md:[&_p.line-clamp-1]:min-h-10"
      compactTitle={salutation}
      descriptionMode="summary"
      help={t("help")}
      title={
        <span className="flex flex-col">
          <span className="text-muted-foreground text-sm font-normal">
            {now &&
              new Intl.DateTimeFormat(locale, {
                weekday: "long",
                day: "numeric",
                month: "long",
              }).format(now)}
          </span>
          <span>{salutation}</span>
        </span>
      }
      description={description}
      actions={actions}
    />
  );
}

/**
 * The reader's own period in one sentence. Only their view mounts it, so the
 * others make no personal queries; the header around it stays the same one, which
 * keeps the view switcher in it - and its sliding marker - in place.
 */
export function MeSummary({ period, canRun }: { period: Period; canRun: boolean }) {
  const t = useTranslations("dashboard.greeting");
  const tPage = useTranslations("dashboard");
  const locale = useLocale();
  const { usage } = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own", enabled: canRun },
  );
  const runs = usage?.total_runs ?? 0;
  const others = useWaitingOnMe();
  // The same queue the list under this sentence shows, not only the reader's own runs.
  const approvals = usePendingApprovals();
  const waiting = waitingOn(approvals.count, others).map(([kind, count]) =>
    t(`waiting.${kind}`, { count }),
  );
  const bold = (chunks: ReactNode) => <span className="text-foreground font-medium">{chunks}</span>;
  if (!usage) return tPage("views.me.description");
  return (
    <>
      {t.rich("ran", { runs, b: bold })}{" "}
      {waiting.length > 0
        ? t.rich("waitingOn", {
            items: new Intl.ListFormat(locale, { type: "conjunction" }).format(waiting),
            b: bold,
          })
        : others.settled && !approvals.isLoading && !approvals.error && t("nothingWaiting")}
    </>
  );
}
