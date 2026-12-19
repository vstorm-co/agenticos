"use client";
import { qk } from "@/lib/query-keys";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { RefreshCw } from "lucide-react";
import { Button, Switch } from "@/components/ui";
import { SectionCard, SettingsRow } from "@/components/settings/settings-section";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell } from "@/lib/desktop/shell";
import { chooseMobileServer, mobileSettings, setMobileLock } from "@/lib/mobile/settings";

export function MobileSettingsPanel() {
  const shell = useShell();
  return isMobileShell(shell) ? <Settings platform={shell.platform} /> : null;
}
function Settings({ platform }: { platform: string }) {
  const t = useTranslations("mobile.setup");
  const settings = useQuery({
    queryKey: qk.mobile.settings(),
    queryFn: mobileSettings,
    refetchOnWindowFocus: "always",
  });
  const lock = useMutation({
    mutationFn: setMobileLock,
    onSuccess: () => settings.refetch(),
    onError: () => toast.error(t("failed")),
  });
  const change = useMutation({
    mutationFn: () => chooseMobileServer(platform),
    onError: () => toast.error(t("switchFailed")),
  });
  return (
    <SectionCard framed title={t("deviceTitle")} description={t("deviceHint")}>
      {settings.isPending ? (
        <SettingsRow>
          <p role="status" className="text-sm">
            {t("checking")}
          </p>
        </SettingsRow>
      ) : settings.isError ? (
        <SettingsRow>
          <Button variant="outline" onClick={() => settings.refetch()}>
            <RefreshCw className="mr-2 size-4" />
            {t("retry")}
          </Button>
        </SettingsRow>
      ) : (
        <>
          <SettingsRow
            label={t("lock")}
            htmlFor="mobile-lock"
            description={t(
              settings.data.biometric_managed
                ? "managed"
                : settings.data.biometric_available
                  ? "lockHint"
                  : "unavailable",
            )}
            descriptionId="mobile-lock-hint"
            control={
              <Switch
                id="mobile-lock"
                aria-describedby="mobile-lock-hint"
                checked={settings.data.biometric_lock}
                disabled={
                  lock.isPending ||
                  settings.data.biometric_managed ||
                  !settings.data.biometric_available
                }
                onCheckedChange={(value) => lock.mutate(value)}
              />
            }
          />
          <SettingsRow
            label={
              <span className="block truncate">
                {settings.data.servers.find((s) => s.url === settings.data.active)?.name ??
                  settings.data.active}
              </span>
            }
            description={<span className="block truncate">{settings.data.active}</span>}
            control={
              <Button
                variant="outline"
                disabled={change.isPending || settings.data.locked_server}
                onClick={() => change.mutate()}
              >
                {t(change.isPending ? "switching" : "servers")}
              </Button>
            }
          >
            <p className="text-muted-foreground text-[13px] leading-5">{t("serverHint")}</p>
          </SettingsRow>
        </>
      )}
    </SectionCard>
  );
}
