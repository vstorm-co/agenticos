"use client";

import { useTranslations } from "next-intl";

import { ShortcutSettings } from "@/components/desktop/shortcut-settings";

/** A desktop app tab: shown in the tab row only inside the app (`settings-tabs.ts`). */
export default function ShortcutsPage() {
  const t = useTranslations("desktop.settings.shortcuts");

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-4">
      <p className="text-muted-foreground text-sm">{t("headingHint")}</p>
      <ShortcutSettings />
    </div>
  );
}
