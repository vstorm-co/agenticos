"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { Button, Switch } from "@/components/ui";
import { readPreferences, resetSilenced, setBubblesOff } from "@/lib/assistant-bubbles";

/** Personal, browser-local tips. Organization assistant settings live in AI & services. */
export function AssistantSettings() {
  const t = useTranslations("assistantSettings");
  const [preferences, setPreferences] = useState(readPreferences);
  return (
    // A card like every other settings tab's section, not headings loose on
    // the page.
    <SectionCard framed title={t("yours")} description={t("yoursDescription")}>
      <div className="space-y-4">
        <SettingsRow
          htmlFor="assistant-tips"
          label={t("showTips")}
          control={
            <Switch
              id="assistant-tips"
              checked={!preferences.off}
              onCheckedChange={(on) => {
                setBubblesOff(!on);
                setPreferences(readPreferences());
              }}
            />
          }
        />
        {preferences.silenced.length > 0 && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              resetSilenced();
              setPreferences(readPreferences());
            }}
          >
            {t("unsilence", { count: preferences.silenced.length })}
          </Button>
        )}
      </div>
    </SectionCard>
  );
}
