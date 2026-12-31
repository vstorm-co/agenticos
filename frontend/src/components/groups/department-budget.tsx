"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { useState } from "react";
import Link from "next/link";
import { Download } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { HeadroomBar } from "@/components/dashboard/widgets/budget-headroom";

import { ErrorState } from "@/components/states";
import { Button, Figure, ListCard, Skeleton } from "@/components/ui";
import { useGroupSpend } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { saveBlob } from "@/lib/file-access";
import { downloadGroupSpend } from "@/lib/groups-api";
import type { Group } from "@/types/groups";

/**
 * A department's month on its own page: what its members' runs cost against its
 * cap, and the month as CSV, a row per member and agent (#2072).
 *
 * Mounted only for a reader holding `runs:view`, who is who the endpoint answers.
 */
export function DepartmentBudget({ orgId, group }: { orgId: string; group: Group }) {
  const t = useTranslations("groups");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const tErrors = useTranslations("errors");
  const tStates = useTranslations("states");
  const { spend, error } = useGroupSpend(orgId);
  const [saving, setSaving] = useState(false);
  const row = spend?.items.find((item) => item.group_id === group.id);
  const used = Number(row?.spent_usd ?? 0);
  const cap = group.monthly_budget_usd === null ? null : Number(group.monthly_budget_usd);

  const download = async () => {
    setSaving(true);
    try {
      saveBlob(await downloadGroupSpend(orgId, group.id), `${group.name}-spend.csv`);
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    } finally {
      setSaving(false);
    }
  };

  return (
    <ListCard
      title={t("thisMonth")}
      counted={!spend || error ? null : t("runCount", { count: row?.run_count ?? 0 })}
      controls={
        <Button variant="outline" size="sm" disabled={saving} onClick={() => void download()}>
          <Download className="size-3.5" aria-hidden />
          {t("exportCsv")}
        </Button>
      }
    >
      {error ? (
        <ErrorState description={getErrorMessage(error, tErrors)} />
      ) : !spend ? (
        <div className="space-y-3" role="status" aria-label={tStates("loading")}>
          <div>
            <Skeleton className="mt-1 h-8 w-24" />
            <Skeleton className="mt-1 h-4 w-60" />
          </div>
          {cap !== null && <Skeleton className="h-2 rounded-r-sm" />}
        </div>
      ) : (
        <div className="space-y-3">
          <Figure
            value={formatMoney(used, locale)}
            caption={
              cap === null
                ? t("noCapSpent")
                : t("ofCap", {
                    cap: formatMoney(cap, locale),
                    left: formatMoney(Math.max(cap - used, 0), locale),
                  })
            }
          />
          {cap !== null && <HeadroomBar used={used} cap={cap} />}
          <p className="text-muted-foreground text-xs">
            {t(cap === null ? "spendLeavesOutNoCap" : "spendLeavesOut")}{" "}
            <Link
              href={`${ROUTES.DASHBOARD}?view=group&group=${group.id}&period=tm`}
              className="text-foreground underline underline-offset-4"
            >
              {t("fullSpend")}
            </Link>
          </p>
        </div>
      )}
    </ListCard>
  );
}
