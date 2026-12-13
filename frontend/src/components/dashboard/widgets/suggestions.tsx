"use client";

import Link from "next/link";
import { Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";

import { urgentFirst } from "@/components/chat/suggestion-actions";
import { SuggestionRows } from "@/components/inbox/suggestion-rows";
import { useOrganizations, usePermissions } from "@/hooks";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useYourDay } from "@/hooks/use-your-day";
import { ROUTES } from "@/lib/constants";
import type { Organization } from "@/types/organization";
import { Perm } from "@/types/permissions";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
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
export function SuggestionsWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.suggestions");
  const tDay = useTranslations("inbox.day");
  const { suggestions, isLoading, error, refetch } = useSuggestions();
  const day = useYourDay();
  const { activeOrg } = useOrganizations();
  const first = urgentFirst(suggestions).slice(0, SHOWN);
  const on = briefingOn(activeOrg);
  const { can } = usePermissions();

  return (
    <WidgetFrame
      title={title}
      hint={hint}
      seeAll={seeAll}
      seeAllLabel={t("seeAll")}
      options={options}
    >
      {day.entry && (
        <Link
          href={`${ROUTES.INBOX}#your-day`}
          className="hover:bg-muted/50 block space-y-1 rounded-lg border p-3 text-sm"
        >
          <span className="font-medium">{tDay("title")}</span>
          <span className="text-muted-foreground line-clamp-2">
            {day.entry.summary ?? tDay("all", { count: day.entry.items.length })}
          </span>
        </Link>
      )}
      {(day.error || error) && (
        <WidgetErrorBody
          onRetry={() => {
            if (day.error) void day.refetch();
            if (error) void refetch();
          }}
        />
      )}
      {!day.entry &&
        !error &&
        !day.error &&
        first.length === 0 &&
        (isLoading || day.isLoading ? (
          <WidgetSkeleton />
        ) : (
          <WidgetEmptyBody
            icon={Sparkles}
            title={t("empty.title")}
            description={on ? t("empty.description") : t("empty.descriptionOff")}
            action={
              !on && activeOrg && can(Perm.budgetsManage) ? (
                <Link
                  href={`${ROUTES.ORG_MEMBERS(activeOrg.id)}?tab=proactivity`}
                  className="text-foreground text-xs font-medium underline-offset-2 hover:underline"
                >
                  {t("turnOn")}
                </Link>
              ) : undefined
            }
          />
        ))}
      {first.length > 0 && (
        <div className="space-y-2">
          <SuggestionRows
            items={first}
            dense
            showDetails={false}
            className="divide-border divide-y [&>li]:py-3 [&>li:first-child]:pt-0 [&>li:last-child]:pb-0"
          />
          {suggestions.length > SHOWN && (
            <Link
              href={ROUTES.INBOX}
              className="text-muted-foreground hover:text-foreground block border-t pt-2.5 text-center text-xs"
            >
              {t("more", { count: suggestions.length - SHOWN })}
            </Link>
          )}
        </div>
      )}
    </WidgetFrame>
  );
}
