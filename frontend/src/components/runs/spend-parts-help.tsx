"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { ContextHelp } from "@/components/ui/context-help";
import { usePermissions } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import type { Period } from "@/lib/dashboard/period";
import { runsHref } from "@/lib/runs/filter-params";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

/**
 * What each part of the spend is, what starts it, and the page that lists or limits
 * it. The dashboard's Spend card and Activity's Spend tab open this same text, so a
 * part is never described in two ways. A page the reader may not open is named
 * without a link.
 */
export function SpendPartsHelp({ period, groupId }: { period: Period; groupId?: string }) {
  const t = useTranslations("pages.runs.spendParts");
  const tActivity = useTranslations("pages.runs");
  const tOrgs = useTranslations("pages.orgs");
  const { can } = usePermissions();
  const orgId = useOrgStore((state) => state.activeOrgId);
  // Whoever has the tab. The link takes anybody else to Members.
  const opensServices = orgId && (can(Perm.budgetsManage) || can(Perm.orgSettings));
  const filters = { groupId };
  const to = (href: string | null) =>
    function Place(words: ReactNode) {
      if (href === null) return words;
      return (
        <Link href={href} className="hover:text-foreground underline underline-offset-2">
          {words}
        </Link>
      );
    };
  const parts = {
    agents: to(runsHref({ tab: "spend", period, filters })),
    evals: to(runsHref({ period, filters: { ...filters, source: "evaluation" } })),
    improvements: to(runsHref({ period, filters: { ...filters, source: "system" } })),
    platform: to(runsHref({ tab: "spend", by: "platform", period, filters })),
    // Indexing belongs to no person, so a group's spend has none.
    ...(groupId === undefined && {
      indexing: to(runsHref({ period, filters: { type: "embedding" } })),
    }),
  };
  return (
    <ContextHelp mark={t("mark")} label={t("label")}>
      <ul className="space-y-3">
        {Object.entries(parts).map(([part, link]) => (
          <li key={part}>
            {part === "platform" && `${tActivity("platformWorkHint")} `}
            {t.rich(part, {
              b: (words) => <strong className="text-foreground font-medium">{words}</strong>,
              link,
              services: to(opensServices ? `${ROUTES.ORG_MEMBERS(orgId)}?tab=assistant` : null),
              tab: tOrgs("tabAssistant"),
            })}
          </li>
        ))}
      </ul>
    </ContextHelp>
  );
}
