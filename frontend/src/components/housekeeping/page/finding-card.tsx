"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { resourceHref } from "@/components/dashboard/widgets/housekeeping-links";
import { HousekeepingRowActions } from "@/components/dashboard/widgets/housekeeping-row-actions";
import { useMoney } from "@/components/providers/currency-provider";
import { badgeVariants } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useTenantId } from "@/hooks/use-organizations";
import type { HousekeepingOwner, HousekeepingPlanned } from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { FindingEvidence, useReasonLabel } from "../finding-badge";
import { ReviewScope } from "../housekeeping-notice";
import { PlannedActionBadge } from "../planned-pause";
import { OwnerLine, RuleIcon } from "./marks";
import { type IdentifiedResource, useResourceIdentity } from "./resource-identity";
import type { ResourceRow } from "./sections";

/** How soon a planned action has to fall for its card to be framed in amber. */
const URGENT_MS = 72 * 60 * 60 * 1000;

/** Whether a planned pause or revocation falls within the next three days. */
export function isUrgent(planned: HousekeepingPlanned | null, now: number = Date.now()): boolean {
  return planned !== null && new Date(planned.due_at).getTime() - now <= URGENT_MS;
}

/** How a card opens the detail panel, and whether it is the one open. */
export interface CardOpening {
  onOpen: () => void;
  selected: boolean;
}

/**
 * Whether a click landed on one of the card's own links or buttons. The footer's
 * action, with every menu and dialog it opens, stops its events in `ReviewScope`, so
 * those never reach the card.
 */
function ownControl(event: React.MouseEvent): boolean {
  return (event.target as Element).closest("a, button, input") !== null;
}

/** What a card names a resource by: enough to draw it and say whose it is. */
export interface CardResource extends IdentifiedResource {
  owner?: HousekeepingOwner | null;
}

/**
 * The frame every card on the Housekeeping page shares, as the console's galleries
 * draw theirs: the resource as itself, its name linking where it lives and a caption
 * of its type, what sits top right, why it is here, and a footer bar with whose it is
 * on the left and its one action on the right.
 */
export function ResourceCard({
  resource,
  href,
  aside,
  reason,
  showOwner,
  badge,
  action,
  urgent = false,
  showType = true,
  opening,
  tour,
}: {
  resource: CardResource;
  href: string;
  aside: ReactNode;
  reason: { icon: ReactNode; title: ReactNode; detail?: ReactNode };
  /** False when every card on the page has the same one owner, who need not be named. */
  showOwner: boolean;
  badge?: ReactNode;
  action: ReactNode;
  urgent?: boolean;
  /** False where the list is filtered to one type, which then need not be named. */
  showType?: boolean;
  /** Where a click on the card's body opens it in the detail panel. */
  opening?: CardOpening;
  /** The onboarding walkthrough's anchor, on the one card it points at. */
  tour?: string;
}) {
  const tTypes = useTranslations("teams.housekeeping.history.types");
  const t = useTranslations("housekeeping.page.review");
  const { mark, tag } = useResourceIdentity(resource, { size: "lg" });
  return (
    <Card
      data-testid="housekeeping-card"
      data-tour={tour}
      data-hk-item={`${resource.resource_type}:${resource.resource_id}`}
      tabIndex={opening ? 0 : undefined}
      aria-current={opening?.selected ? "true" : undefined}
      onClick={
        opening &&
        ((event) => {
          if (!ownControl(event)) opening.onOpen();
        })
      }
      onKeyDown={
        opening &&
        ((event) => {
          if (event.target !== event.currentTarget) return;
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          opening.onOpen();
        })
      }
      className={cn(
        "gap-0 overflow-hidden py-0",
        urgent && "border-warning/40",
        opening &&
          "focus-visible:ring-ring cursor-pointer focus-visible:ring-2 focus-visible:outline-none",
        opening?.selected && "ring-2 ring-[var(--series-1)]",
      )}
    >
      <div className="flex flex-1 flex-col gap-2.5 p-4">
        <div className="flex items-start gap-3">
          {mark}
          <div className="min-w-0 flex-1">
            <Link
              href={href}
              className="block truncate text-[14.5px] font-semibold hover:underline"
            >
              {resource.resource_name || t("unnamed")}
            </Link>
            <span className="text-muted-foreground block truncate text-[12.5px]">
              {showType && tTypes(resource.resource_type)}
              {showType && tag !== null && " · "}
              {tag !== null && (
                <span className={cn(resource.resource_type === "api_key" && "font-mono")}>
                  {tag}
                </span>
              )}
            </span>
          </div>
          <div className="shrink-0 text-right">{aside}</div>
        </div>
        <div className="flex items-start gap-2.5">
          <span
            aria-hidden
            className="bg-muted text-muted-foreground grid size-[22px] shrink-0 place-items-center rounded-md"
          >
            {reason.icon}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex min-w-0 items-center gap-1.5 text-[13.5px] font-semibold">
              {typeof reason.title === "string" ? (
                <span className="min-w-0 truncate" title={reason.title}>
                  {reason.title}
                </span>
              ) : (
                reason.title
              )}
            </div>
            <div className="text-muted-foreground line-clamp-2 min-h-[2lh] text-[12.5px]">
              {reason.detail}
            </div>
          </div>
        </div>
      </div>
      <div className="flex min-h-11 items-center gap-2 border-t px-4 py-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1.5">
          {showOwner && <OwnerLine owner={resource.owner ?? null} />}
          {badge}
        </div>
        <ReviewScope>{action}</ReviewScope>
      </div>
    </Card>
  );
}

/**
 * One resource of the To review tab: what it would save a month, the reason it is
 * suggested with how many more there are, the evidence for it, the planned action's
 * date, and the same Review menu as the dashboard card's, on its lead suggestion.
 */
export function FindingCard({
  row,
  moneyVisible,
  showOwner,
  showType = true,
  opening,
  tour,
}: {
  row: ResourceRow;
  moneyVisible: boolean;
  showOwner: boolean;
  showType?: boolean;
  opening?: CardOpening;
  /** The onboarding walkthrough's anchor, on the one card it points at. */
  tour?: string;
}) {
  const t = useTranslations("housekeeping.page.review");
  const tWidget = useTranslations("dashboard.widgets.housekeeping");
  const locale = useLocale();
  const money = useMoney();
  const orgId = useTenantId();
  const label = useReasonLabel();
  const { primary, others, saving, planned } = row;
  const href = resourceHref(primary, orgId);
  return (
    <ResourceCard
      resource={primary}
      href={href}
      showOwner={showOwner}
      showType={showType}
      urgent={isUrgent(planned)}
      opening={opening}
      tour={tour}
      aside={
        moneyVisible &&
        (saving === null ? (
          <span className="text-muted-foreground/60 text-xs">{t("noSaving")}</span>
        ) : (
          <>
            <span className="block text-[15px] font-semibold text-[var(--series-2)] tabular-nums">
              {money.format(saving, locale)}
            </span>
            <span className="text-muted-foreground block text-[11px]">{t("aMonth")}</span>
          </>
        ))
      }
      reason={{
        icon: <RuleIcon rule={primary.rule} className="size-3" />,
        title: (
          <>
            <span className="min-w-0 truncate" title={label(primary)}>
              {label(primary)}
            </span>
            {others.length > 0 && (
              <Tooltip>
                <TooltipTrigger
                  type="button"
                  aria-label={t("moreReasonsNamed", {
                    count: others.length,
                    list: new Intl.ListFormat(locale).format(others.map(label)),
                  })}
                  className={cn(
                    badgeVariants({ variant: "secondary" }),
                    "focus-visible:ring-ring h-5 shrink-0 px-1.5 text-[11px] font-medium focus-visible:ring-2 focus-visible:outline-none",
                  )}
                >
                  {t("moreReasons", { count: others.length })}
                </TooltipTrigger>
                <TooltipContent className="flex flex-col gap-0.5">
                  {others.map((other) => (
                    <span key={other.id}>{label(other)}</span>
                  ))}
                </TooltipContent>
              </Tooltip>
            )}
          </>
        ),
        detail: <FindingEvidence finding={primary} />,
      }}
      badge={
        planned && <PlannedActionBadge planned={planned} resourceType={primary.resource_type} />
      }
      action={
        <HousekeepingRowActions
          finding={primary}
          open={{ key: "open", label: tWidget("open"), href }}
        />
      }
    />
  );
}
