"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import {
  AgentPicker,
  CastPicker,
  CustomPicker,
  Face,
  KINDS,
  type Kind,
} from "@/components/desktop/blobby-pickers";
import { DesktopOnly } from "@/components/desktop/desktop-only";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { Switch } from "@/components/ui/switch";
import { useSetBlobby } from "@/hooks/use-desktop";
import { faceOf } from "@/lib/desktop/blobby-cast";
import { BLOBBY_SIZE, CHATTER, type BlobbySettings } from "@/lib/desktop/commands";

/**
 * Blobby, configured: whether it is on the desktop, who it is - one of the cast,
 * one of your agents' faces, or a face of your own - and how it behaves. Each
 * change goes to the desktop app at once, and blobby changes on the desktop
 * while the page is still open.
 */
export function BlobbySettingsPanel() {
  const t = useTranslations("desktop.settings.blobby");
  const tChatter = useTranslations("desktop.settings.blobby.chatter");
  const change = useSetBlobby();
  const [kind, setKind] = useState<Kind | null>(null);

  return (
    <DesktopOnly>
      {({ blobby }) => {
        const set = (next: Partial<BlobbySettings>) => change.mutate({ ...blobby, ...next });
        const shownKind = kind ?? blobby.character.kind;
        const pickers = {
          cast: CastPicker,
          agent: AgentPicker,
          custom: CustomPicker,
        } satisfies Record<Kind, unknown>;
        const Picker = pickers[shownKind];
        return (
          <>
            <SectionCard framed title={t("title")} description={t("description")}>
              <SettingsRow>
                <div className="bg-muted flex size-28 items-center justify-center rounded-2xl">
                  <Face face={faceOf(blobby.character)} size={88} />
                </div>
              </SettingsRow>
              <SettingsRow
                label={t("shown")}
                htmlFor="blobby-shown"
                description={t("shownHint")}
                descriptionId="blobby-shown-hint"
                control={
                  <Switch
                    id="blobby-shown"
                    aria-describedby="blobby-shown-hint"
                    checked={blobby.enabled}
                    onCheckedChange={(enabled) => set({ enabled })}
                  />
                }
              />
            </SectionCard>
            <SectionCard framed title={t("who")} description={t("whoHint")}>
              <SettingsRow>
                <div className="space-y-4">
                  <ChoiceGroup
                    labelledBy="blobby-kind"
                    value={shownKind}
                    options={KINDS.map((value) => ({ value, label: t(`kinds.${value}`) }))}
                    onChange={setKind}
                  />
                  <span id="blobby-kind" className="sr-only">
                    {t("who")}
                  </span>
                  <Picker
                    value={blobby.character}
                    onChange={(character) => set({ character, enabled: true })}
                  />
                </div>
              </SettingsRow>
            </SectionCard>
            <SectionCard framed title={t("behaviour")}>
              <SettingsRow
                label={t("size")}
                htmlFor="blobby-size"
                description={t("sizeHint")}
                descriptionId="blobby-size-hint"
                control={
                  <input
                    id="blobby-size"
                    type="range"
                    aria-describedby="blobby-size-hint"
                    min={BLOBBY_SIZE.min}
                    max={BLOBBY_SIZE.max}
                    step={0.05}
                    defaultValue={blobby.size}
                    onPointerUp={(event) => set({ size: Number(event.currentTarget.value) })}
                    onKeyUp={(event) => set({ size: Number(event.currentTarget.value) })}
                    className="accent-foreground w-40"
                  />
                }
              />
              <SettingsRow
                label={<span id="blobby-chatter">{t("talk")}</span>}
                description={t("talkHint")}
                control={
                  <ChoiceGroup
                    labelledBy="blobby-chatter"
                    value={blobby.chatter}
                    options={CHATTER.map((value) => ({ value, label: tChatter(value) }))}
                    onChange={(chatter) => set({ chatter })}
                  />
                }
              />
              <SettingsRow
                label={t("activity")}
                htmlFor="blobby-activity"
                description={t("activityHint")}
                descriptionId="blobby-activity-hint"
                control={
                  <Switch
                    id="blobby-activity"
                    aria-describedby="blobby-activity-hint"
                    checked={blobby.activity}
                    onCheckedChange={(activity) => set({ activity })}
                  />
                }
              />
              <SettingsRow
                label={t("roams")}
                htmlFor="blobby-roams"
                description={t("roamsHint")}
                descriptionId="blobby-roams-hint"
                control={
                  <Switch
                    id="blobby-roams"
                    aria-describedby="blobby-roams-hint"
                    checked={blobby.roams}
                    onCheckedChange={(roams) => set({ roams })}
                  />
                }
              />
            </SectionCard>
          </>
        );
      }}
    </DesktopOnly>
  );
}
