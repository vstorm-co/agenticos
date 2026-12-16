"use client";

import { useState } from "react";
import { CalendarClock } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  Badge,
  badgeVariants,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import type {
  HousekeepingFinding,
  HousekeepingPlanned,
  PlannedPause,
} from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { ReviewScope } from "./housekeeping-notice";
import { KeepDialog } from "./keep-dialog";

function useDay(options: Intl.DateTimeFormatOptions = { dateStyle: "medium" }) {
  const locale = useLocale();
  const format = new Intl.DateTimeFormat(locale, options);
  return (iso: string) => format.format(new Date(iso));
}

const SHORT_DAY: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" };

/** What housekeeping will do by itself, and when: a planned pause, or a key's revocation. */
type Planned = Pick<HousekeepingPlanned, "due_at"> & { kind?: HousekeepingPlanned["kind"] };

const COPY = {
  pause: { badge: "badge", sentence: "planned" },
  syncs: { badge: "syncsBadge", sentence: "syncsPlanned" },
  revoke: { badge: "revokeBadge", sentence: "revokePlanned" },
} as const;

/** A knowledge base's pause stops only its scheduled syncs; search keeps working. */
export function plannedKind(
  planned: Planned,
  resourceType: string | undefined,
): keyof typeof COPY {
  if (planned.kind === "revoke") return "revoke";
  return resourceType === "knowledge_base" ? "syncs" : "pause";
}

/**
 * What housekeeping will do to a suggestion's resource. A page that reads the planned
 * pauses itself passes the pending one, or null for none; without either, the
 * suggestion's own planned action stands.
 */
export function announced(
  finding: HousekeepingFinding | undefined,
  pause: PlannedPause | null | undefined,
): Planned | undefined {
  return pause === undefined ? (finding?.planned_action ?? undefined) : (pause ?? undefined);
}

/** The day housekeeping will pause or revoke the resource, beside the suggestion's badge. */
export function PlannedActionBadge({
  planned,
  resourceType,
}: {
  planned: Planned;
  resourceType: string;
}) {
  const t = useTranslations("housekeeping.autoPause");
  const day = useDay(SHORT_DAY);
  return (
    <Badge variant="warning" className="gap-1" data-testid="planned-pause">
      <CalendarClock aria-hidden className="h-3 w-3" />
      {t(COPY[plannedKind(planned, resourceType)].badge, { date: day(planned.due_at) })}
    </Badge>
  );
}

/** The whole planned-action sentence, as the first line of a review menu. */
export function PlannedActionLabel({
  planned,
  resourceType,
}: {
  planned: Planned;
  resourceType: string;
}) {
  const t = useTranslations("housekeeping.autoPause");
  const day = useDay();
  return (
    <DropdownMenuLabel className="text-muted-foreground flex max-w-xs gap-2 text-xs font-normal">
      <CalendarClock aria-hidden className="text-warning mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>
        {t(COPY[plannedKind(planned, resourceType)].sentence, { date: day(planned.due_at) })}
      </span>
    </DropdownMenuLabel>
  );
}

/**
 * The planned action on a row with no suggestion of the caller's to review, such as
 * one they snoozed: the badge opens the sentence, Keep it and, where the row may
 * pause it, Pause now. Keeping it closes the suggestion and with it the action.
 * A revocation is of the reader's own key unless `personal` says otherwise.
 */
export function PlannedActionMenu({
  planned: pause,
  onPauseNow,
  personal = pause.kind === "revoke",
  label,
}: {
  planned: PlannedPause;
  onPauseNow?: () => void;
  personal?: boolean;
  /** What the badge says, where its date is already given beside it. */
  label?: string;
}) {
  const t = useTranslations("housekeeping.autoPause");
  const th = useTranslations("housekeeping");
  const day = useDay(SHORT_DAY);
  const [keeping, setKeeping] = useState(false);
  return (
    <ReviewScope>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            className={cn(badgeVariants({ variant: "warning" }), "gap-1")}
            data-testid="planned-pause"
          >
            <CalendarClock aria-hidden className="h-3 w-3" />
            {label ??
              t(COPY[plannedKind(pause, pause.resource_type)].badge, { date: day(pause.due_at) })}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <PlannedActionLabel planned={pause} resourceType={pause.resource_type} />
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setKeeping(true)}>
            {th("actions.keep")}
          </DropdownMenuItem>
          {onPauseNow && <DropdownMenuItem onSelect={onPauseNow}>{t("pauseNow")}</DropdownMenuItem>}
        </DropdownMenuContent>
      </DropdownMenu>
      {keeping && (
        <KeepDialog
          resourceType={pause.resource_type}
          resourceId={pause.resource_id}
          personal={personal}
          onClose={() => setKeeping(false)}
        />
      )}
    </ReviewScope>
  );
}

/** Says the resource was paused by housekeeping, and on which day. */
export function PausedByHousekeeping({ at }: { at: string }) {
  const t = useTranslations("housekeeping.autoPause");
  const day = useDay();
  return <Badge variant="secondary">{t("pausedBy", { date: day(at) })}</Badge>;
}
