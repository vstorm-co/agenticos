"use client";

import Link from "next/link";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useHousekeepingDecisions } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { HousekeepingFinding, PlannedPause, SnoozeDuration } from "@/lib/housekeeping-api";
import { FindingDetail } from "./finding-badge";
import { ReviewButton, ReviewScope } from "./housekeeping-notice";
import { KeepDialog } from "./keep-dialog";
import { announced, PlannedActionLabel } from "./planned-pause";

/** One thing the resource's own controls can do about a suggestion, or a page to open. */
export type FindingAction = {
  key: string;
  label: string;
  destructive?: boolean;
} & ({ onSelect: () => void; href?: never } | { href: string; onSelect?: never });

interface FindingActionsProps {
  finding: HousekeepingFinding;
  /** What the row can do, offered only where the row's own control would be. */
  actions: FindingAction[];
  /**
   * A pause housekeeping has planned for the resource, said above the actions; null when
   * the page knows there is none. Without it the menu says what the suggestion itself
   * says housekeeping will do.
   */
  plannedPause?: PlannedPause | null;
}

/**
 * The review menu of one suggestion: the row's own actions, then Keep it and
 * Remind me later, which every suggestion has.
 */
export function FindingActions({ finding, actions, plannedPause }: FindingActionsProps) {
  const t = useTranslations("housekeeping");
  const { remindLater, neverRemind, keeping, setKeeping, keepDialog } =
    useFindingDecisions(finding);
  const planned = announced(finding, plannedPause);

  return (
    <ReviewScope>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <ReviewButton>{t("review")}</ReviewButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuLabel>
            <FindingDetail finding={finding} />
          </DropdownMenuLabel>
          {planned && <PlannedActionLabel planned={planned} resourceType={finding.resource_type} />}
          <DropdownMenuSeparator />
          {actions.map((action) =>
            action.href !== undefined ? (
              <DropdownMenuItem key={action.key} asChild>
                <Link href={action.href}>{action.label}</Link>
              </DropdownMenuItem>
            ) : (
              <DropdownMenuItem
                key={action.key}
                className={
                  action.destructive ? "text-destructive focus:text-destructive" : undefined
                }
                onSelect={action.onSelect}
              >
                {action.label}
              </DropdownMenuItem>
            ),
          )}
          {actions.length > 0 && <DropdownMenuSeparator />}
          <DropdownMenuItem onSelect={() => setKeeping(true)}>{t("actions.keep")}</DropdownMenuItem>
          <DropdownMenuSub>
            <DropdownMenuSubTrigger>{t("actions.remindLater")}</DropdownMenuSubTrigger>
            <DropdownMenuSubContent>
              <DropdownMenuItem onSelect={() => void remindLater("1w")}>
                {t("actions.remindWeek")}
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void remindLater("1m")}>
                {t("actions.remindMonth")}
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => void neverRemind()}>
                {t("actions.remindNever")}
              </DropdownMenuItem>
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        </DropdownMenuContent>
      </DropdownMenu>
      {keeping && keepDialog}
    </ReviewScope>
  );
}

/**
 * What every suggestion offers after its own actions - Keep it, Remind me later and
 * Never - each with the toast and Undo the Review menu shows. The keep dialog is
 * returned to be mounted while `keeping`.
 */
export function useFindingDecisions(finding: HousekeepingFinding) {
  const t = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const { snooze, unsnooze, mute, unmute } = useHousekeepingDecisions();
  const [keeping, setKeeping] = useState(false);

  async function undo(undoing: Promise<void>) {
    try {
      await undoing;
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  async function remindLater(duration: SnoozeDuration) {
    try {
      await snooze.mutateAsync({ findingId: finding.id, duration });
      toast.success(t("snoozed"), {
        action: { label: t("undo"), onClick: () => void undo(unsnooze.mutateAsync(finding.id)) },
      });
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  async function neverRemind() {
    try {
      const resource = { resourceType: finding.resource_type, resourceId: finding.resource_id };
      await mute.mutateAsync(resource);
      toast.success(t("muted"), {
        action: { label: t("undo"), onClick: () => void undo(unmute.mutateAsync(resource)) },
      });
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  }

  return {
    remindLater,
    neverRemind,
    keeping,
    setKeeping,
    keepDialog: (
      <KeepDialog
        resourceType={finding.resource_type}
        resourceId={finding.resource_id}
        personal={finding.personal}
        onClose={() => setKeeping(false)}
      />
    ),
  };
}
