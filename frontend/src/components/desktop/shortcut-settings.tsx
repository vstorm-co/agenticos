"use client";

import { Input } from "@/components/ui/input";
import { useState, type KeyboardEvent } from "react";
import { useTranslations } from "next-intl";

import { DesktopOnly } from "@/components/desktop/desktop-only";
import { SettingsDrafts, useSettingsDraft } from "@/components/settings/settings-drafts";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { Button } from "@/components/ui/button";
import { useSetShortcut } from "@/hooks/use-desktop";
import { useShell } from "@/hooks/use-shell";
import { acceleratorOf, describeAccelerator } from "@/lib/desktop/accelerator";
import type { ShortcutBinding } from "@/lib/desktop/commands";

/**
 * One global shortcut: a field that records the next combination pressed in it,
 * held as a draft for the save bar, and Clear to switch it off
 * at once. A combination another application already holds is refused by the
 * app, and the old binding stays.
 */
function ShortcutRow({ binding, mac }: { binding: ShortcutBinding; mac: boolean }) {
  const t = useTranslations("desktop.settings.shortcuts");
  const change = useSetShortcut();
  const [recorded, setRecorded] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const id = `shortcut-${binding.action}`;
  const shown = recorded ?? binding.accelerator;
  const dirty = recorded !== null && recorded !== binding.accelerator;

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Tab") return;
    event.preventDefault();
    if (event.key === "Escape") {
      setRecorded(null);
      event.currentTarget.blur();
      return;
    }
    const accelerator = acceleratorOf(event);
    if (accelerator) setRecorded(accelerator);
  };

  // The hook already tells the person a refused change failed; false keeps the
  // recording and the save bar up. The bar saves only a dirty draft.
  const save = async (): Promise<boolean> => {
    try {
      await change.mutateAsync({ action: binding.action, accelerator: recorded });
    } catch {
      return false;
    }
    setRecorded(null);
    return true;
  };
  useSettingsDraft(id, {
    dirty,
    saving: change.isPending,
    save,
    discard: () => setRecorded(null),
  });

  return (
    <SettingsRow
      label={<span id={id}>{t(`${binding.action}.label`)}</span>}
      description={t(`${binding.action}.hint`)}
      descriptionId={`${id}-hint`}
      control={
        <>
          <Input
            aria-labelledby={id}
            aria-describedby={`${id}-hint`}
            readOnly
            value={describeAccelerator(shown, mac)}
            placeholder={recording ? t("press") : t("notBound")}
            onFocus={() => setRecording(true)}
            onBlur={() => setRecording(false)}
            onKeyDown={onKeyDown}
            className="h-8 w-36 cursor-pointer px-3 text-center font-mono"
          />
          <Button
            size="sm"
            variant="outline"
            disabled={binding.accelerator === null || change.isPending}
            onClick={() =>
              change.mutate(
                { action: binding.action, accelerator: null },
                { onSuccess: () => setRecorded(null) },
              )
            }
          >
            {t("clear")}
          </Button>
        </>
      }
    >
      {binding.problem ? (
        <p role="alert" className="text-destructive-ink text-xs">
          {t("taken", { accelerator: describeAccelerator(binding.accelerator, mac) })}
        </p>
      ) : null}
    </SettingsRow>
  );
}

/**
 * The desktop app's global shortcuts: they work whichever application is in
 * front. Recorded combinations wait in one save bar, saved together.
 */
export function ShortcutSettings() {
  const t = useTranslations("desktop.settings.shortcuts");
  const mac = useShell()?.platform === "macos";
  return (
    <SettingsDrafts>
      <DesktopOnly>
        {({ shortcuts }) => (
          <SectionCard framed title={t("title")} description={t("description")}>
            {shortcuts.map((binding) => (
              <ShortcutRow key={binding.action} binding={binding} mac={mac} />
            ))}
          </SectionCard>
        )}
      </DesktopOnly>
    </SettingsDrafts>
  );
}
