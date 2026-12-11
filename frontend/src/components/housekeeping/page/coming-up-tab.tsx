"use client";

import Link from "next/link";
import { CalendarClock } from "lucide-react";
import { useTranslations } from "next-intl";

import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Card } from "@/components/ui/card";
import { useComingUp } from "@/hooks/use-housekeeping-findings";
import { ROUTES } from "@/lib/constants";
import type { PlannedPause } from "@/lib/housekeeping-api";
import { useAuthStore } from "@/stores/auth-store";
import { PlannedActionMenu } from "../planned-pause";
import { OwnerAvatar } from "./finding-row";
import { useResourceIdentity } from "./resource-identity";

/**
 * The Coming up tab: every pause and key revocation housekeeping has announced on
 * what the reader may act on, soonest first, split into this week and later. The
 * page's Coming up this week figure counts the first part, so the two always agree.
 */
export function ComingUpTab() {
  const t = useTranslations("housekeeping.page.comingUp");
  const tc = useTranslations("common");
  const { pending, thisWeek, isLoading, error, refetch } = useComingUp();

  if (isLoading) return <LoadingState variant="skeleton-list" rows={3} />;
  if (error)
    return (
      <ErrorState
        description={t("loadFailed")}
        cta={{ label: tc("retry"), onClick: () => void refetch() }}
      />
    );
  if (pending.length === 0)
    return <EmptyState icon={CalendarClock} title={t("empty")} description={t("emptyHint")} />;
  const later = pending.slice(thisWeek.length);
  return (
    <div className="flex flex-col gap-4">
      {thisWeek.length > 0 && <Part title={t("thisWeek")} actions={thisWeek} />}
      {later.length > 0 && <Part title={t("later")} actions={later} />}
    </div>
  );
}

function Part({ title, actions }: { title: string; actions: readonly PlannedPause[] }) {
  return (
    <section aria-label={title}>
      <h2 className="text-muted-foreground mb-2 text-sm font-medium">{title}</h2>
      <Card className="gap-0 px-4 py-0">
        <ul className="divide-border divide-y">
          {actions.map((action) => (
            <PlannedRow key={action.id} action={action} />
          ))}
        </ul>
      </Card>
    </section>
  );
}

/** Where a resource a planned action falls on is looked after. */
function plannedHref(action: PlannedPause): string {
  switch (action.resource_type) {
    case "routine":
      return `${ROUTES.ROUTINES}?routine=${action.resource_id}`;
    case "knowledge_base":
      return ROUTES.RAG_DETAIL(action.resource_id);
    case "api_key":
      return `${ROUTES.SETTINGS_API_KEYS}?show=review`;
  }
}

function PlannedRow({ action }: { action: PlannedPause }) {
  const t = useTranslations("housekeeping.page.review");
  const me = useAuthStore((state) => state.user?.id);
  const name = action.resource_name ?? "";
  const { mark, tag } = useResourceIdentity({ ...action, resource_name: name });
  const owner = action.owner ?? null;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5">
      {mark}
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
        <Link href={plannedHref(action)} className="min-w-0 truncate font-medium hover:underline">
          {name || t("unnamed")}
        </Link>
        {tag !== null && <span className="text-muted-foreground text-xs">{tag}</span>}
      </div>
      <PlannedActionMenu
        planned={action}
        personal={action.kind === "revoke" && owner !== null && owner.user_id === me}
      />
      <OwnerAvatar owner={owner} />
    </li>
  );
}
