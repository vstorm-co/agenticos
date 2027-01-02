"use client";

import { RoutinePermissions } from "./routine-permissions";

import { ExternalAgentSettings } from "@/components/desktop/external-agent-settings";
import { LocalAgentSettings } from "./local-agent-settings";
import { LocalServiceSettings } from "./local-service-settings";

import { Laptop, Link2, Unlink } from "lucide-react";
import { useTranslations } from "next-intl";

import { DesktopOnly } from "@/components/desktop/desktop-only";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { Badge, Button } from "@/components/ui";
import { useDeviceLink, useDeviceStatus } from "@/hooks/use-desktop";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/**
 * This computer as a place the person's own agents can work (#2305): linked once,
 * then reachable whenever the app runs. What it may do is chosen per chat - the
 * folder and the mode - so this card only says whether the door is there.
 */
export function DeviceSettings() {
  const t = useTranslations("desktop.settings.device");
  const { data: status } = useDeviceStatus();
  const { link, unlink } = useDeviceLink();
  return (
    <DesktopOnly>
      {() => (
        <>
          <SectionCard framed title={t("title")} description={t("description")}>
            <SettingsRow
              label={
                <span className="flex items-center gap-2">
                  <Laptop className="text-muted-foreground h-4 w-4" aria-hidden />
                  {!status?.linked
                    ? t("notLinked")
                    : status.connected
                      ? t("connected")
                      : t("reconnecting")}
                  {status?.linked && status.connected && (
                    <Badge variant="secondary">{t("live")}</Badge>
                  )}
                </span>
              }
              control={
                status?.linked ? (
                  <UnlinkButton pending={unlink.isPending} onConfirm={() => unlink.mutate()} />
                ) : (
                  <Button size="sm" disabled={link.isPending} onClick={() => link.mutate()}>
                    <Link2 className="h-4 w-4" />
                    {t("link")}
                  </Button>
                )
              }
            />
          </SectionCard>
          {/* Sections the profile page also embeds unframed; here they share one
              card rather than sitting loose between this page's cards. */}
          <div className="bg-card min-w-0 rounded-xl border px-(--card-pad)">
            <RoutinePermissions />
            <LocalAgentSettings />
            <ExternalAgentSettings />
            <LocalServiceSettings />
          </div>
        </>
      )}
    </DesktopOnly>
  );
}

const CLEARED = ["folders", "services", "consents", "routines", "sessions"] as const;

/** Unlinking forgets everything this computer was allowed, so it asks first and says what. */
function UnlinkButton({ pending, onConfirm }: { pending: boolean; onConfirm: () => void }) {
  const t = useTranslations("desktop.settings.device");
  return (
    <ConfirmDialog
      trigger={
        <Button variant="outline" size="sm" disabled={pending}>
          <Unlink className="h-4 w-4" />
          {t("unlink")}
        </Button>
      }
      title={t("unlinkTitle")}
      description={t("unlinkBody")}
      cancelLabel={t("unlinkCancel")}
      confirmLabel={t("unlinkConfirm")}
      destructive
      onConfirm={onConfirm}
    >
      <ul className="text-muted-foreground list-disc space-y-1 pl-6 text-sm">
        {CLEARED.map((key) => (
          <li key={key}>{t(`unlinkClears.${key}`)}</li>
        ))}
      </ul>
    </ConfirmDialog>
  );
}
