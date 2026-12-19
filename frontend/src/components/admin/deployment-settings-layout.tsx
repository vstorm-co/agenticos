"use client";

import { useState, type ReactNode } from "react";
import { useUrlState } from "@/hooks/use-url-state";
import { Bell, Files, Loader2, Palette, Save, Server, ShieldCheck, Smartphone } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import { SettingsSaveBar } from "@/components/settings/settings-save-bar";
import { SectionPicker } from "@/components/ui/section-picker";

const SECTIONS = [
  { id: "identity", icon: Palette },
  { id: "access", icon: ShieldCheck },
  { id: "files", icon: Files },
  { id: "notices", icon: Bell },
  { id: "services", icon: Smartphone },
  { id: "operations", icon: Server },
] as const;

type Section = (typeof SECTIONS)[number]["id"];

type Props = Record<Section, ReactNode> & {
  guided?: boolean;
  onContinue?: () => void;
  dirty: boolean;
  pending: boolean;
  invalid?: boolean;
  /** The last save was refused; the save bar says so until the next attempt. */
  failed?: boolean;
  onSave: () => void;
  onDiscard: () => void;
};

/**
 * Keep drafts mounted across sections, including independently saved credentials.
 *
 * On the administration page the sections share one draft and one save bar at
 * the foot of the column. The guided setup keeps its own header instead, because
 * its button continues the setup even when nothing was changed.
 */
export function DeploymentSettingsLayout({
  dirty,
  pending,
  invalid = false,
  failed = false,
  onSave,
  onDiscard,
  guided,
  onContinue,
  ...content
}: Props) {
  const t = useTranslations("pages.adminSettingsLayout");
  const tc = useTranslations("common");
  const tBar = useTranslations("settingsSaveBar");
  const tStart = useTranslations("start.administration");
  const [requestedSection, setSection] = useUrlState("section");
  const [guidedSection, setGuidedSection] = useState<Section>("access");
  const active = guided
    ? guidedSection
    : (SECTIONS.find((section) => section.id === requestedSection)?.id ?? "identity");
  const changeSection = (value: string) => {
    const section = SECTIONS.find(({ id }) => id === value);
    if (section) {
      if (guided) setGuidedSection(section.id);
      else setSection(section.id);
    }
  };

  return (
    <div className={cn("flex min-w-0 flex-1 flex-col", guided ? "space-y-4 pb-6" : "w-full gap-4")}>
      {guided && (
        <div
          data-slot="deployment-settings-header"
          className="bg-background border-border sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b py-3"
        >
          <div className="min-w-0 flex-1 basis-full sm:basis-auto">
            <h2 className="text-base font-semibold tracking-tight">{t("title")}</h2>
            <p
              className="text-muted-foreground mt-1 text-[13px] leading-5 max-sm:sr-only"
              role="status"
              aria-live="polite"
            >
              {dirty ? t("unsaved") : t("hint")}
            </p>
          </div>
          <div className="ms-auto flex shrink-0 items-center gap-2">
            {dirty && (
              <Button variant="ghost" onClick={onDiscard} disabled={pending}>
                {t("discard")}
              </Button>
            )}
            <Button
              onClick={dirty ? onSave : onContinue}
              disabled={pending || invalid || (!dirty && !onContinue)}
            >
              {pending ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
              {onContinue ? tStart("saveContinue") : tc("save")}
            </Button>
          </div>
        </div>
      )}
      <Tabs value={active} onValueChange={changeSection} className="min-w-0 space-y-4">
        <SectionPicker
          label={t("title")}
          active={active}
          sections={SECTIONS.map((section) => ({ ...section, label: t(section.id) }))}
          onChange={changeSection}
          className="md:hidden"
        />
        <TabsList aria-label={t("title")} className="hidden md:flex" data-responsive-tab-activation>
          {SECTIONS.map(({ id, icon: Icon }) => (
            <TabsTrigger key={id} value={id} data-tour={`deployment-${id}-tab`} className="gap-2">
              <Icon className="size-4 shrink-0" aria-hidden />
              {t(id)}
            </TabsTrigger>
          ))}
        </TabsList>
        {!guided && <p className="text-muted-foreground text-sm">{t("hint")}</p>}
        <div className="min-w-0">
          {SECTIONS.map(({ id }) => (
            <TabsContent key={id} value={id} forceMount hidden={active !== id} className="mt-0">
              <div
                className={cn(
                  "grid gap-4 [&>*]:min-w-0",
                  guided && (id === "access" || id === "identity") && "md:grid-cols-2",
                )}
              >
                {content[id]}
              </div>
            </TabsContent>
          ))}
        </div>
      </Tabs>
      {!guided && (
        <SettingsSaveBar
          dirty={dirty}
          saving={pending}
          problem={invalid ? tBar("invalid") : null}
          failed={failed}
          onSave={onSave}
          onDiscard={onDiscard}
        />
      )}
    </div>
  );
}
