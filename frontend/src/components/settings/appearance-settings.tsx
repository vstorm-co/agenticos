"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { ContextHelp } from "@/components/ui/context-help";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { LookPicker } from "@/components/settings/look-picker";
import { PalettePicker } from "@/components/settings/palette-picker";
import { SectionCard } from "@/components/settings/settings-section";
import { useMounted } from "@/hooks/use-mounted";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { useResolvedTheme } from "@/hooks/use-resolved-theme";
import { CHAT_FONT_FAMILY, CHAT_FONTS } from "@/lib/appearance";
import { useMotionStore, type MotionPreference } from "@/stores/motion-store";
import { useThemeStore, type Theme } from "@/stores/theme-store";
import { useVoiceGlowStore, type VoiceGlowStyle } from "@/stores/voice-glow-store";
import { useWorkflowNodeStyleStore, type NodeStyle } from "@/stores/workflow-node-style-store";

const THEMES: readonly Theme[] = ["light", "dark", "system"];
const GLOW_STYLES: readonly VoiceGlowStyle[] = ["vivid", "subtle", "off"];
const MOTIONS: readonly MotionPreference[] = ["system", "reduce", "full"];
const NODE_STYLES: readonly NodeStyle[] = ["colour", "simple"];

/** One labelled choice in the card: a name, the group, and what it means. */
function Setting({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div>
      <div className="mb-2 flex items-center gap-1">
        <p id={id} className="text-foreground text-sm font-medium">
          {label}
        </p>
        {hint && <ContextHelp>{hint}</ContextHelp>}
      </div>
      {children}
    </div>
  );
}

/**
 * How the console looks and moves for this person: the theme, the style, the
 * voice glow, Motion preference and how workflow steps are drawn, side by side.
 *
 * Theme and style synchronize with the account. Other choices stay local
 * to this browser. Every choice applies immediately. Gated on `useMounted` for the reason the account menu's
 * Appearance submenu is: the stored values are unknown on the server, so
 * before hydration nothing is shown as checked.
 *
 * Under reduced motion the glow is not drawn at all, so its choice shows Off,
 * offers nothing to pick, and says why - while the stored style survives for
 * when motion comes back.
 */
export function AppearanceSettings() {
  const t = useTranslations("appearance");
  const tTheme = useTranslations("theme");
  const tGlow = useTranslations("voiceGlow");
  const mounted = useMounted();
  const { theme, setTheme, look, setLook, palette, setPalette, chatFont, setChatFont } =
    useThemeStore();
  const resolved = useResolvedTheme();
  const { style, setStyle } = useVoiceGlowStore();
  const { motion, setMotion } = useMotionStore();
  const { style: nodeStyle, setStyle: setNodeStyle } = useWorkflowNodeStyleStore();
  const reduced = useReducedMotion();
  const glow: VoiceGlowStyle = reduced ? "off" : style;

  return (
    <div data-tour="settings-appearance">
      <SectionCard framed title={tTheme("appearance")} description={t("description")}>
        <div className="space-y-5">
          <Setting id="appearance-theme" label={t("theme")}>
            <ChoiceGroup
              labelledBy="appearance-theme"
              value={mounted ? theme : undefined}
              options={THEMES.map((value) => ({ value, label: tTheme(value) }))}
              onChange={setTheme}
            />
          </Setting>
          <Setting id="appearance-palette" label={t("palette")} hint={t("paletteHint")}>
            <PalettePicker
              labelledBy="appearance-palette"
              value={mounted ? palette : undefined}
              onChange={setPalette}
            />
          </Setting>
          <Setting id="appearance-chat-font" label={t("chatFont")}>
            <ChoiceGroup
              labelledBy="appearance-chat-font"
              value={mounted ? chatFont : undefined}
              options={CHAT_FONTS.map((value) => ({
                value,
                label: (
                  <span style={{ fontFamily: CHAT_FONT_FAMILY[value] }}>
                    {t(`chatFonts.${value}`)}
                  </span>
                ),
              }))}
              onChange={setChatFont}
            />
          </Setting>
          <Setting id="appearance-look" label={t("look")} hint={t("lookHint")}>
            <LookPicker
              labelledBy="appearance-look"
              value={mounted ? look : undefined}
              dark={resolved === "dark"}
              onChange={setLook}
            />
          </Setting>
          <NativeDisclosure className="border-border group/advanced border-t pt-3">
            <summary className="focus-visible:outline-ring flex cursor-pointer list-none items-center gap-3 rounded-lg py-2 [&::-webkit-details-marker]:hidden">
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{t("advancedTitle")}</span>
                <span className="text-muted-foreground mt-1 block text-[13px] font-normal">
                  {t("advancedHint")}
                </span>
              </span>
            </summary>
            <div className="space-y-5 pt-4">
              <Setting id="appearance-motion" label={t("motion")} hint={t("motionHint")}>
                <ChoiceGroup
                  labelledBy="appearance-motion"
                  value={mounted ? motion : undefined}
                  options={MOTIONS.map((value) => ({ value, label: t(value) }))}
                  onChange={setMotion}
                />
              </Setting>
              <Setting id="appearance-voice-glow" label={tGlow("title")} hint={t("voiceGlowHint")}>
                <ChoiceGroup
                  labelledBy="appearance-voice-glow"
                  value={mounted ? glow : undefined}
                  options={GLOW_STYLES.map((value) => ({ value, label: tGlow(value) }))}
                  onChange={setStyle}
                  disabled={reduced}
                />
                {reduced && (
                  <p className="text-muted-foreground mt-1.5 text-[13px]">
                    {tGlow("reducedMotion")}
                  </p>
                )}
              </Setting>
              <Setting
                id="appearance-workflow-nodes"
                label={t("workflowNodes")}
                hint={t("workflowNodesHint")}
              >
                <ChoiceGroup
                  labelledBy="appearance-workflow-nodes"
                  value={mounted ? nodeStyle : undefined}
                  options={NODE_STYLES.map((value) => ({ value, label: t(value) }))}
                  onChange={setNodeStyle}
                />
              </Setting>
            </div>
          </NativeDisclosure>
        </div>
      </SectionCard>
    </div>
  );
}
