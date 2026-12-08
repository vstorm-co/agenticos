"use client";

import { useState } from "react";
import { PanelLeft, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { usePermissions } from "@/hooks/use-permissions";
import { roleNavigation } from "@/lib/onboarding/quick-start";
import { SETTINGS_NAVIGATION_ENTRY } from "@/lib/nav-sections";
import { Perm } from "@/types/permissions";
import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui";
import { DIALOG_COLUMN, DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { ConsoleNavigationControls, type NavigationPreset } from "./console-navigation-controls";

/** The sidebar and profile share the same membership-scoped navigation editor. */
export function ConsoleNavigationDialog({
  compact = false,
  sidebar = false,
}: {
  compact?: boolean;
  sidebar?: boolean;
}) {
  const t = useTranslations("consoleExperience.presentation");
  const experience = useConsoleExperience();
  const { can } = usePermissions();
  const [open, setOpen] = useState(false);
  const [dirty, setDirty] = useState(false);
  const presentation = experience.data?.presentation;
  if (!presentation) return null;
  const allowed = presentation.organization_navigation.filter(
    (entry) => entry !== SETTINGS_NAVIGATION_ENTRY,
  );
  // The roles onboarding asks about, as ready selections, so the choice made on
  // the first run can be made again here and reads the same. Building agents is
  // the organization's default (`null`), which keeps the way back to
  // inheritance open to everyone; running the platform is offered, as
  // onboarding offers it, only to someone who holds the organization's settings.
  const offered: NavigationPreset[] = [
    {
      id: "use",
      label: t("presetUse"),
      hint: t("presetUseHint"),
      apply: roleNavigation("use", allowed),
    },
    {
      id: "build",
      label: t("presetBuild"),
      hint: t("presetBuildHint"),
      apply: roleNavigation("build", allowed),
    },
    ...(can(Perm.orgSettings)
      ? [
          {
            id: "administer",
            label: t("presetAdminister"),
            hint: t("presetAdministerHint"),
            apply: roleNavigation("administer", allowed),
          },
        ]
      : []),
  ];
  // Two roles that come out as the same pages are one choice: for an owner
  // whose organization default is every page, Build and Administer were the
  // same list under two names.
  const inherited = presentation.navigation_default;
  const pagesOf = (preset: NavigationPreset) =>
    allowed.filter((entry) => (preset.apply ?? inherited ?? allowed).includes(entry));
  const presets = offered.filter(
    (preset, index) =>
      !offered.slice(0, index).some((earlier) => sameSelection(pagesOf(earlier), pagesOf(preset))),
  );
  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className={
          sidebar
            ? compact
              ? "text-muted-foreground hover:text-foreground size-9 shrink-0 rounded-lg p-0"
              : "text-muted-foreground mx-3 mb-1 justify-start gap-2"
            : "gap-2"
        }
        aria-label={t("customizeNavigation")}
        title={compact ? t("customizeNavigation") : undefined}
        data-tour={sidebar ? "sidebar-navigation-customize" : "personal-console-navigation-open"}
        onClick={() => setOpen(true)}
      >
        {sidebar ? (
          <Settings2 className="size-4 shrink-0" strokeWidth={1.75} aria-hidden />
        ) : (
          <PanelLeft className="size-4 shrink-0" aria-hidden />
        )}
        {!compact && t("customizeNavigation")}
      </Button>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          if (!dirty && !experience.save.isPending) setOpen(next);
        }}
      >
        <DialogContent
          className={`${DIALOG_CONFIRM} ${DIALOG_COLUMN}`}
          dismissible={!dirty && !experience.save.isPending}
        >
          <DialogHeader data-tour="personal-console-navigation">
            <DialogTitle>{t("personalTitle")}</DialogTitle>
            <DialogDescription>{t("personalHint")}</DialogDescription>
          </DialogHeader>
          <div className="flex min-h-0 flex-1 flex-col">
            <ConsoleNavigationControls
              key={`${experience.organizationId}-${experience.userId}`}
              showUnavailable={false}
              scrollable
              value={presentation.preferences.navigation}
              allowed={allowed}
              inherited={presentation.navigation_default}
              presets={presets}
              onCancel={() => setOpen(false)}
              disabled={experience.save.isPending}
              onDirtyChange={setDirty}
              onSave={(navigation, saved) =>
                experience.save.mutate({ console: { navigation } }, () => {
                  saved();
                  setDirty(false);
                  setOpen(false);
                })
              }
            />
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

const sameSelection = (left: readonly string[], right: readonly string[]) =>
  left.length === right.length && left.every((entry) => right.includes(entry));
