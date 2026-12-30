"use client";

import { ArrowRight, Users } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";

import { useMoney } from "@/components/providers/currency-provider";
import { Button, Card, CardContent } from "@/components/ui";
import { useUsageStats } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { Period } from "@/lib/dashboard/period";
import { heldFigures } from "@/lib/query-freshness";
import type { Group } from "@/types/groups";

/**
 * A group's dashboard, or one plain sentence when its members ran nothing.
 *
 * Every card on the group view narrows to the group, so a quiet group used to
 * be eight cards each saying "nothing ran" in its own words - a page of empty
 * frames that told the reader one thing eight times and nothing about what to
 * do. One card says it once, says how many people the group holds, and leads
 * to where an agent is put in front of them. What the group cost without a run
 * is said there too, because the card that would show it is not drawn.
 *
 * Reads the same group usage the cards below do, so a group with runs costs no
 * request of its own.
 */
export function QuietGroup({
  group,
  period,
  onWiden,
  children,
}: {
  group: Group;
  period: Period;
  /** Opens a longer window, the other reason a group reads as quiet; none when it is already the longest. */
  onWiden?: () => void;
  children: ReactNode;
}) {
  const t = useTranslations("dashboard.quietGroup");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { usage, isStale } = useUsageStats(
    { from: period.from, to: period.to },
    { filter: { groupId: group.id } },
  );
  // A held answer belongs to the last group until the next one's arrives, and
  // this card names its group, so it may only dim an answer about the same one.
  const [answeredFor, setAnsweredFor] = useState<string | null>(null);
  if (usage && !isStale && answeredFor !== group.id) setAnsweredFor(group.id);
  if (usage?.total_runs !== 0 || (isStale && answeredFor !== group.id)) return children;
  const cost = usage.cost?.period_usd;

  return (
    <Card className="mt-6 flex flex-1 flex-col">
      <CardContent className="flex min-h-64 flex-1 flex-col items-center justify-center gap-3 px-6 py-12 text-center">
        <span className="bg-muted grid size-11 place-items-center rounded-full">
          <Users className="text-muted-foreground size-5" aria-hidden />
        </span>
        <div {...heldFigures(isStale, "max-w-md space-y-1")}>
          <h2 className="text-base font-semibold">{t("title", { name: group.name })}</h2>
          <p className="text-muted-foreground text-sm">
            {t("body", { count: group.member_count })}
          </p>
          {Number(cost) > 0 && (
            <p className="text-muted-foreground text-sm">
              {t("cost", { amount: formatMoney(cost, locale) })}
            </p>
          )}
        </div>
        <div className="flex flex-wrap justify-center gap-2 pt-1">
          <Button asChild size="sm">
            <Link href={ROUTES.GROUP_DETAIL(group.id)}>
              {t("openGroup")}
              <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          </Button>
          {onWiden && (
            <Button variant="outline" size="sm" onClick={onWiden}>
              {t("widen")}
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
