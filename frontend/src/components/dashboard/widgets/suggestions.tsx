"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";

import { useOrganizations, usePermissions } from "@/hooks";
import { useSuggestions } from "@/hooks/use-suggestions";
import { ROUTES } from "@/lib/constants";
import type { Organization } from "@/types/organization";
import { Perm } from "@/types/permissions";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { Button } from "@/components/ui";
import { WaitingRows } from "../waiting-rows";
import type { DashboardWidgetProps } from "./types";

/** Whether anything in the organization proposes things to its people. */
export function briefingOn(
  org: Pick<Organization, "proactive_enabled" | "proactive_watches_enabled"> | null | undefined,
): boolean {
  return org?.proactive_enabled === true || org?.proactive_watches_enabled === true;
}

/** How many the card shows; the rest are a link away, in the inbox. */
const SHOWN = 4;

/**
 * The person's briefing (#2301): what their watches found and what the nightly
 * look proposed, what cannot wait first - the inbox's own rows, tighter, with
 * the same answers. Empty, it says why.
 */
export function SuggestionsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.suggestions");
  const { suggestions, isLoading, error, refetch } = useSuggestions();
  const { activeOrg } = useOrganizations();
  const on = briefingOn(activeOrg);
  const { can } = usePermissions();

  return (
    <WidgetFrame
      title={title}
      suffix={suggestions.length > SHOWN ? suggestions.length : null}
      seeAll={seeAll}
      seeAllLabel={t("seeAll")}
      options={options}
    >
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : suggestions.length === 0 ? (
        <WidgetEmpty
          widget="suggestions"
          action={
            !on && activeOrg && can(Perm.budgetsManage) ? (
              <Button asChild size="sm" variant="secondary">
                <Link href={`${ROUTES.ORG_MEMBERS(activeOrg.id)}?tab=proactivity`}>
                  {t("turnOn")}
                </Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <WaitingRows
          limit={SHOWN}
          inbox={{ questions: [], workflowQuestions: [], steps: [], tools: [], suggestions }}
        />
      )}
    </WidgetFrame>
  );
}
