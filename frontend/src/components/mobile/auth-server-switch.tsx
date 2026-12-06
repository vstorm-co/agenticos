"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Server } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useShell } from "@/hooks/use-shell";
import { isMobileShell, type ShellPlatform } from "@/lib/desktop/shell";
import { chooseMobileServer, mobileSettings } from "@/lib/mobile/settings";
import { qk } from "@/lib/query-keys";

export function AuthServerSwitch() {
  const shell = useShell();
  return isMobileShell(shell) ? <ServerButton platform={shell.platform} /> : null;
}

function ServerButton({ platform }: { platform: ShellPlatform }) {
  const t = useTranslations("mobile.setup");
  const { data: settings } = useQuery({ queryKey: qk.mobile.settings(), queryFn: mobileSettings });
  const change = useMutation({
    mutationFn: () => chooseMobileServer(platform),
    onError: () => toast.error(t("switchFailed")),
  });
  if (!settings || settings.locked_server) return null;
  const current = settings.servers.find((server) => server.url === settings.active);

  return (
    <Button
      type="button"
      variant="ghost"
      className="text-muted-foreground min-h-11 max-w-[55%] gap-1.5 px-2 font-normal"
      disabled={change.isPending}
      title={current?.url}
      onClick={() => change.mutate()}
    >
      <Server aria-hidden className="size-4 shrink-0" />
      <span className="min-w-0 text-start">
        <span className="block truncate">{t(change.isPending ? "switching" : "servers")}</span>
        {current && <span className="block truncate text-xs">{current.name}</span>}
      </span>
    </Button>
  );
}
