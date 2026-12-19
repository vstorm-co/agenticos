"use client";

import { useTranslations } from "next-intl";

import { DesktopOnly } from "@/components/desktop/desktop-only";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { Switch } from "@/components/ui/switch";
import { useSetWindowPreferences } from "@/hooks/use-desktop";
import type { WindowPreferences } from "@/lib/desktop/commands";

const ROWS: readonly (keyof WindowPreferences)[] = ["launch_at_login", "keep_running", "badge"];

/**
 * How the desktop app behaves as an application: whether it opens at login,
 * whether closing its window quits it or leaves it in the menu bar, and whether
 * the Dock icon counts what is waiting.
 */
export function WindowSettings() {
  const t = useTranslations("desktop.settings.window");
  const change = useSetWindowPreferences();
  return (
    <DesktopOnly>
      {({ window }) => (
        <SectionCard framed title={t("title")} description={t("description")}>
          {ROWS.map((row) => (
            <SettingsRow
              key={row}
              label={t(`${row}.label`)}
              htmlFor={`window-${row}`}
              description={t(`${row}.hint`)}
              descriptionId={`window-${row}-hint`}
              control={
                <Switch
                  id={`window-${row}`}
                  aria-describedby={`window-${row}-hint`}
                  checked={window[row]}
                  disabled={change.isPending}
                  onCheckedChange={(checked) => change.mutate({ ...window, [row]: checked })}
                />
              }
            />
          ))}
        </SectionCard>
      )}
    </DesktopOnly>
  );
}
