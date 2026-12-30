"use client";

import { Check } from "lucide-react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";

/**
 * The small tick beside a field that saves itself; `useJustSaved` says when.
 * Its place is always there, so nothing moves and a screen reader hears it.
 */
export function SavedTick({ saved, className }: { saved: boolean; className?: string }) {
  const t = useTranslations("settingsSaveBar");
  return (
    <span role="status" className={cn("inline-flex size-4 shrink-0", className)}>
      {saved && (
        <>
          <Check aria-hidden data-drawn-tick className="text-success size-4" />
          <span className="sr-only">{t("saved")}</span>
        </>
      )}
    </span>
  );
}
