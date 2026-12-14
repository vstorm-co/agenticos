"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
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
    // A chip naming the server, like an account switcher: the name is what a
    // person recognises, and the chevron says it can be changed. Two stacked
    // lines of grey text read as a caption, not a control.
    <Button
      type="button"
      variant="outline"
      className="h-9 max-w-[55%] gap-1.5 rounded-full px-3 font-medium"
      disabled={change.isPending}
      title={current?.url}
      aria-label={current ? `${t("servers")}: ${current.name}` : undefined}
      onClick={() => change.mutate()}
    >
      <span aria-hidden className="size-2 shrink-0 rounded-full bg-emerald-500" />
      <span className="min-w-0 truncate">
        {change.isPending ? t("switching") : (current?.name ?? t("servers"))}
      </span>
      <ChevronDown aria-hidden className="text-muted-foreground size-4 shrink-0" />
    </Button>
  );
}
