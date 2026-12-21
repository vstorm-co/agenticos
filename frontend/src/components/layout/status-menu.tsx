"use client";

import { useFormatter, useTranslations } from "next-intl";
import { CalendarDays, CircleDot, Clock3, Coffee, Focus, X } from "lucide-react";
import { toast } from "sonner";

import { usePresenceLabel } from "@/components/presence/use-presence-label";
import { DropdownMenuCheckboxItem, DropdownMenuItem, DropdownMenuSeparator } from "@/components/ui";
import { useSaveCalendarPresence } from "@/hooks/use-account-profile";
import { useClearMyStatus, useSetMyStatus } from "@/hooks/use-my-status";
import { usePresence } from "@/hooks/use-presence";
import { getErrorMessage } from "@/lib/api-error";
import { statusPresets, type StatusPreset } from "@/lib/status-presets";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

import { PreferenceSection, type SectionProps } from "./preference-section";

type StatusMenuProps = SectionProps & { userId: string; onCustom: () => void };

/**
 * Focus or Away from the account menu, in one click or with "Custom…" (#3902).
 *
 * A status belongs to one organization, so there is nothing to set before one
 * is chosen. "Custom…" opens a dialog the caller keeps outside the menu, since
 * the menu unmounts everything in it as it closes. Below them, the switch that
 * lets a connected calendar show the person as in a meeting, which is theirs
 * across every organization.
 *
 * Choosing closes the menu and unmounts this before the request answers, and a
 * callback handed to `mutate` dies with its component, so a failure is caught
 * on the promise `mutateAsync` returns, which outlives it.
 */
export function StatusMenu(props: StatusMenuProps) {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  if (!organizationId) return null;
  return <StatusSubmenu {...props} />;
}

function StatusSubmenu({ userId, onCustom, ...section }: StatusMenuProps) {
  const t = useTranslations("myStatus");
  const errors = useTranslations("errors");
  const format = useFormatter();
  const presence = usePresence(userId);
  const current = usePresenceLabel(presence);
  const set = useSetMyStatus(userId);
  const clear = useClearMyStatus(userId);
  const failed = (error: unknown) =>
    toast.error(t("failed"), { description: getErrorMessage(error, errors) });
  const label = (preset: StatusPreset) =>
    preset.id === "focusHour"
      ? t("focusHour")
      : t("awayTomorrow", {
          time: format.dateTime(preset.until, { hour: "numeric", minute: "2-digit" }),
        });
  const hasStatus = presence?.state === "focus" || presence?.state === "away";
  const calendar = useAuthStore((state) => state.user?.calendar_presence ?? false);
  const saveCalendar = useSaveCalendarPresence();

  return (
    <PreferenceSection
      {...section}
      width="w-64"
      trigger={
        <>
          <CircleDot className="h-4 w-4 shrink-0" aria-hidden />
          <span className="flex-1">{t("title")}</span>
          {current && (
            <span
              title={current}
              className="text-muted-foreground max-w-[64%] text-right text-xs wrap-anywhere md:truncate"
            >
              {current}
            </span>
          )}
        </>
      }
    >
      {statusPresets(new Date()).map((preset) => (
        <DropdownMenuItem
          key={preset.id}
          onSelect={() =>
            void set
              .mutateAsync({ state: preset.state, until: preset.until.toISOString(), text: null })
              .catch(failed)
          }
        >
          {preset.id === "focusHour" ? <Focus aria-hidden /> : <Coffee aria-hidden />}
          {label(preset)}
        </DropdownMenuItem>
      ))}
      <DropdownMenuItem onSelect={onCustom}>
        <Clock3 aria-hidden />
        {t("custom")}
      </DropdownMenuItem>
      {hasStatus && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => void clear.mutateAsync().catch(failed)}>
            <X aria-hidden />
            {t("clear")}
          </DropdownMenuItem>
        </>
      )}
      <DropdownMenuSeparator />
      <DropdownMenuCheckboxItem
        checked={calendar}
        onCheckedChange={(on) => void saveCalendar(on).catch(failed)}
      >
        <CalendarDays aria-hidden />
        {t("calendarMeetings")}
      </DropdownMenuCheckboxItem>
    </PreferenceSection>
  );
}
