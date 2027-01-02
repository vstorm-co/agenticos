"use client";

import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { useJustSaved } from "@/hooks/use-just-saved";
import { cn } from "@/lib/utils";

export interface SettingsSaveBarProps {
  /** Whether anything on the view is changed and not saved. */
  dirty: boolean;
  saving: boolean;
  onDiscard: () => void;
  /** Absent when Save submits `form`, so the button and Enter in a field take one path. */
  onSave?: () => void;
  /** The form Save submits. */
  form?: string;
  /** Why the change cannot be saved as it stands; Save is held shut while it is said. */
  problem?: string | null;
  /** The last save did not go through; said in the bar until the next attempt. */
  failed?: boolean;
  saveLabel?: string;
}

/**
 * The one place a settings view's changes are saved or dropped: held at the foot
 * of the content column while anything is unsaved, and absent otherwise - a Save
 * that is always there says nothing about whether there is anything to save.
 *
 * Controls that apply on change never reach it; they keep saving as they are
 * flipped. The status is announced from a region that is always mounted, because
 * a live region that appears together with its text is not reliably read out.
 */
export function SettingsSaveBar({
  dirty,
  saving,
  onDiscard,
  onSave,
  form,
  problem = null,
  failed = false,
  saveLabel,
}: SettingsSaveBarProps) {
  const t = useTranslations("settingsSaveBar");
  const saved = useJustSaved(saving, failed) && !dirty;
  const shown = dirty || saving || saved;
  const status = saving
    ? t("saving")
    : saved
      ? t("saved")
      : (problem ?? (failed ? t("failed") : t("unsaved")));
  const alarming = !saving && (problem !== null || failed);
  return (
    <>
      <p role="status" aria-live="polite" className="sr-only">
        {shown ? status : ""}
      </p>
      {shown && (
        <div
          data-slot="settings-save-bar"
          className="pointer-events-none sticky bottom-0 z-30 mt-auto pt-3 pb-[max(1rem,var(--safe-bottom))]"
        >
          <div
            role="region"
            aria-label={saved ? t("saved") : t("unsaved")}
            className="bg-card border-border pointer-events-auto mx-auto flex w-full max-w-4xl flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border px-4 py-3 shadow-lg"
          >
            <p
              aria-hidden
              className={cn(
                "min-w-0 flex-1 basis-48 text-sm font-medium",
                alarming ? "text-destructive-ink" : "text-foreground",
              )}
            >
              {status}
            </p>
            <div className="ms-auto flex shrink-0 items-center gap-2">
              <Button type="button" variant="ghost" disabled={saving || saved} onClick={onDiscard}>
                {t("discard")}
              </Button>
              <Button
                type={form ? "submit" : "button"}
                form={form}
                loading={saving}
                done={saved}
                disabled={problem !== null}
                onClick={form || saved ? undefined : onSave}
              >
                {saveLabel ?? t("save")}
              </Button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
