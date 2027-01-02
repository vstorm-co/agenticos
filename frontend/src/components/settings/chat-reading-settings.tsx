"use client";

import { useTranslations } from "next-intl";

import { Switch } from "@/components/ui";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { useMounted } from "@/hooks/use-mounted";
import { TEXT_SIZES, useChatReadingStore } from "@/stores/chat-reading-store";

import { SectionCard, SettingsRow } from "./settings-section";

/** How a person reads answers and writes messages, in this browser. */
export function ChatReadingSettings() {
  const t = useTranslations("appearance.reading");
  const mounted = useMounted();
  const { textSize, enterSends, followAnswers, set } = useChatReadingStore();
  return (
    <SectionCard framed title={t("title")}>
      <SettingsRow
        label={<span id="reading-text-size">{t("textSize")}</span>}
        control={
          <ChoiceGroup
            labelledBy="reading-text-size"
            value={mounted ? textSize : undefined}
            options={TEXT_SIZES.map((value) => ({ value, label: t(`sizes.${value}`) }))}
            onChange={(next) => set({ textSize: next })}
          />
        }
      />
      <SettingsRow
        htmlFor="reading-enter"
        label={t("enterSends")}
        description={t("enterSendsHint")}
        descriptionId="reading-enter-hint"
        control={
          <Switch
            id="reading-enter"
            checked={!mounted || enterSends}
            aria-describedby="reading-enter-hint"
            onCheckedChange={(next) => set({ enterSends: next })}
          />
        }
      />
      <SettingsRow
        htmlFor="reading-follow"
        label={t("follow")}
        description={t("followHint")}
        descriptionId="reading-follow-hint"
        control={
          <Switch
            id="reading-follow"
            checked={!mounted || followAnswers}
            aria-describedby="reading-follow-hint"
            onCheckedChange={(next) => set({ followAnswers: next })}
          />
        }
      />
    </SectionCard>
  );
}
