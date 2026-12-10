"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { usePermissions } from "@/hooks";
import { useTenantId } from "@/hooks/use-organizations";

import { FindingBadge } from "@/components/housekeeping";
import { useMoney } from "@/components/providers/currency-provider";
import { HousekeepingHistoryList } from "@/components/teams/housekeeping-history";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ROUTES } from "@/lib/constants";
import { DIALOG_BROAD, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { Perm } from "@/types/permissions";
import { byPriority, resourceHref } from "./housekeeping-links";
import { HousekeepingRowActions } from "./housekeeping-row-actions";

/**
 * Every suggestion the caller may act on, one row each, with its own Review, and beside
 * it what the caller decided and did about housekeeping.
 */
export function ReviewAllDialog({
  open,
  onOpenChange,
  findings,
  moneyVisible,
  tab = "suggestions",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  findings: HousekeepingFinding[];
  moneyVisible: boolean;
  /** The tab it opens on. */
  tab?: "suggestions" | "history";
}) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const orgId = useTenantId();
  const { can } = usePermissions();
  const locale = useLocale();
  const money = useMoney();
  const day = new Intl.DateTimeFormat(locale, { dateStyle: "medium" });
  const columns: Column<HousekeepingFinding>[] = [
    {
      key: "resource",
      header: t("table.resource"),
      cell: (finding) => (
        <Link href={resourceHref(finding, orgId)} className="font-medium hover:underline">
          {finding.resource_name || t("unnamed")}
        </Link>
      ),
    },
    {
      key: "type",
      header: t("table.type"),
      hideBelow: "md",
      cell: (finding) => t(`typeNames.${finding.resource_type}`),
    },
    {
      key: "suggestion",
      header: t("table.suggestion"),
      cell: (finding) => <FindingBadge finding={finding} />,
    },
    ...(moneyVisible
      ? [
          {
            key: "saving",
            header: t("table.saving"),
            align: "right" as const,
            cell: (finding: HousekeepingFinding) =>
              finding.estimated_monthly_usd === null
                ? "—"
                : money.format(finding.estimated_monthly_usd, locale),
          },
        ]
      : []),
    {
      key: "since",
      header: t("table.since"),
      hideBelow: "sm",
      cell: (finding) => day.format(new Date(finding.first_seen_at)),
    },
    {
      key: "review",
      header: <span className="sr-only">{t("table.review")}</span>,
      align: "right",
      cell: (finding) => (
        <HousekeepingRowActions
          finding={finding}
          open={{ key: "open", label: t("open"), href: resourceHref(finding, orgId) }}
        />
      ),
    },
  ];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={cn(DIALOG_BROAD, DIALOG_SCROLL)}>
        <DialogHeader>
          <DialogTitle>{t("reviewAll.title")}</DialogTitle>
          <DialogDescription>{t("reviewAll.description")}</DialogDescription>
        </DialogHeader>
        <Tabs defaultValue={tab}>
          <TabsList>
            <TabsTrigger value="suggestions">{t("reviewAll.tabs.suggestions")}</TabsTrigger>
            <TabsTrigger value="history">{t("reviewAll.tabs.history")}</TabsTrigger>
          </TabsList>
          <TabsContent value="suggestions" className="pt-2">
            <DataTable
              columns={columns}
              rows={byPriority(findings)}
              getRowKey={(finding) => finding.id}
            />
          </TabsContent>
          <TabsContent value="history" className="space-y-3 pt-2">
            {orgId && can(Perm.orgSettings) && (
              <Link
                href={`${ROUTES.ORG_MEMBERS(orgId)}?tab=governance`}
                className="text-primary text-sm underline"
              >
                {t("reviewAll.seeAll")}
              </Link>
            )}
            <HousekeepingHistoryList own />
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  );
}
