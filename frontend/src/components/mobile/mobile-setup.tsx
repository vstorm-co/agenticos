"use client";
import { cn } from "@/lib/utils";
import { qk } from "@/lib/query-keys";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  Bell,
  Bot,
  Check,
  CircleAlert,
  CircleDashed,
  Fingerprint,
  LoaderCircle,
  RefreshCw,
  UserRound,
} from "lucide-react";
import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui";
import { SectionCard } from "@/components/settings/settings-section";
import { useShell } from "@/hooks/use-shell";
import { useAgents } from "@/hooks/use-agents";
import { useTenantId } from "@/hooks/use-organizations";
import { useAuthStore } from "@/stores";
import { isMobileShell } from "@/lib/desktop/shell";
import { DIALOG_BODY, DIALOG_COLUMN } from "@/lib/dialog-sizes";
import { mobileSettings } from "@/lib/mobile/settings";
import { iphonePush } from "@/lib/mobile/apns";
import { phonePushStatus } from "@/lib/mobile/push";
import Link from "next/link";
import { IphonePush } from "./iphone-push";
import { PhonePush } from "./phone-push";

type State = "ready" | "missing" | "checking" | "error" | "unavailable";
export function mobileNotificationState(
  platform: string,
  value: Awaited<ReturnType<typeof iphonePush>> | Awaited<ReturnType<typeof phonePushStatus>>,
): State {
  if (platform === "ios" && "configured" in value)
    return value.configured && value.permission === "granted" && value.token ? "ready" : "missing";
  if ("subscription" in value)
    return value.subscription && (value.permission === undefined || value.permission === "granted")
      ? "ready"
      : "missing";
  return "error";
}
function useSetup(platform: string) {
  const userId = useAuthStore((s) => s.user?.id);
  const tenant = useTenantId();
  const agents = useAgents({ enabled: !!userId });
  const settings = useQuery({
    queryKey: qk.mobile.settings(),
    staleTime: 5000,
    queryFn: mobileSettings,
    refetchOnWindowFocus: "always",
  });
  const notifications = useQuery<
    Awaited<ReturnType<typeof iphonePush>> | Awaited<ReturnType<typeof phonePushStatus>>
  >({
    queryKey: qk.mobile.push(userId, tenant),
    staleTime: 5000,
    queryFn: () => (platform === "ios" ? iphonePush() : phonePushStatus()),
    refetchOnWindowFocus: "always",
    refetchInterval: 15_000,
    retry: false,
  });
  const refetchNotifications = notifications.refetch;
  useEffect(() => {
    const refresh = () => {
      void refetchNotifications();
    };
    window.addEventListener("mobile:push-changed", refresh);
    return () => window.removeEventListener("mobile:push-changed", refresh);
  }, [refetchNotifications]);
  const items: { key: "account" | "agent" | "lock" | "notifications"; state: State }[] = [
    { key: "account", state: userId ? "ready" : "missing" },
    {
      key: "agent",
      state: agents.error
        ? "error"
        : agents.isLoading
          ? "checking"
          : agents.agents.some((a) => a.status === "published" && a.can_run)
            ? "ready"
            : "missing",
    },
    {
      key: "lock",
      state: settings.isError
        ? "error"
        : !settings.data
          ? "checking"
          : !settings.data.biometric_available
            ? "unavailable"
            : settings.data.biometric_lock
              ? "ready"
              : "missing",
    },
    {
      key: "notifications",
      state: notifications.isError
        ? "error"
        : !notifications.data
          ? "checking"
          : mobileNotificationState(platform, notifications.data),
    },
  ];
  return {
    items,
    scope: userId && tenant ? JSON.stringify([userId, tenant]) : null,
    refresh: () => {
      void agents.refetch();
      void settings.refetch();
      void notifications.refetch();
    },
  };
}
const ICONS = { account: UserRound, agent: Bot, lock: Fingerprint, notifications: Bell };
function Checklist({
  setup,
  review = false,
}: {
  setup: ReturnType<typeof useSetup>;
  review?: boolean;
}) {
  const t = useTranslations("mobile.setup");
  const ready = setup.items.filter((item) => item.state === "ready").length;
  return (
    <div>
      <div className="flex items-center gap-3">
        <div className="bg-muted h-1.5 flex-1 overflow-hidden rounded-full" aria-hidden>
          <div
            className="bg-foreground h-full rounded-full motion-safe:transition-[width]"
            style={{ width: `${(100 * ready) / setup.items.length}%` }}
          />
        </div>
        <span className="text-muted-foreground text-xs font-medium tabular-nums">
          {ready} / {setup.items.length} {t("ready")}
        </span>
        <Button variant="ghost" size="icon" aria-label={t("retry")} onClick={setup.refresh}>
          <RefreshCw className="size-4" />
        </Button>
      </div>
      <ul className="divide-border/60 divide-y">
        {setup.items.map((item) => {
          const Icon = ICONS[item.key];
          const Status =
            item.state === "ready"
              ? Check
              : item.state === "checking"
                ? LoaderCircle
                : item.state === "error"
                  ? CircleAlert
                  : CircleDashed;
          return (
            <li key={item.key} className="flex min-h-14 items-center gap-3 py-2">
              <span className="bg-muted text-muted-foreground grid size-9 shrink-0 place-items-center rounded-xl">
                <Icon className="size-[18px]" aria-hidden />
              </span>
              <span className="flex-1 text-sm font-medium">{t(item.key)}</span>
              <span
                className={cn(
                  "text-muted-foreground flex max-w-[46%] items-center gap-1 text-xs",
                  item.state === "ready" && "text-success",
                  item.state === "error" && "text-destructive",
                )}
              >
                <Status
                  className={cn(
                    "size-3.5 shrink-0",
                    item.state === "checking" && "motion-safe:animate-spin",
                  )}
                  aria-hidden
                />
                {t(item.state)}
              </span>
              {!review && item.state === "missing" && item.key === "agent" && (
                <Button variant="outline" size="sm" asChild>
                  <Link href="/agents">{t("open")}</Link>
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Panel({ platform }: { platform: string }) {
  const t = useTranslations("mobile.setup");
  const setup = useSetup(platform);
  return (
    <div className="space-y-4">
      <Checklist setup={setup} />
      {platform === "ios" ? <IphonePush /> : <PhonePush />}
      <p className="text-muted-foreground text-xs">{t("contextPermissions")}</p>
    </div>
  );
}
export function MobileSetupPanel() {
  const shell = useShell();
  const t = useTranslations("mobile.setup");
  return isMobileShell(shell) ? (
    <SectionCard framed title={t("title")}>
      <Panel platform={shell.platform} />
    </SectionCard>
  ) : null;
}
export function MobileSetupGate() {
  const shell = useShell();
  return isMobileShell(shell) ? <Gate platform={shell.platform} /> : null;
}
function Gate({ platform }: { platform: string }) {
  const nav = useTranslations("nav");
  const t = useTranslations("mobile.setup");
  const setup = useSetup(platform);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const settled = setup.items.every((i) => i.state !== "checking");
  // The missing set changes when permissions are revoked, even for old users.
  const fingerprint = JSON.stringify(
    setup.items.filter((i) => i.state === "missing").map((i) => i.key),
  );
  const key = setup.scope ? `agenticos:mobile-setup:v1:${setup.scope}` : null;
  const reviewed = useSyncExternalStore(
    subscribeReview,
    () => {
      if (!key) return undefined;
      try {
        return localStorage.getItem(key);
      } catch {
        return null;
      }
    },
    () => undefined,
  );
  const signature = JSON.stringify([key, fingerprint]);
  const open =
    !!key &&
    reviewed !== undefined &&
    settled &&
    fingerprint !== "[]" &&
    reviewed !== fingerprint &&
    dismissed !== signature;
  const close = () => {
    if (key) {
      try {
        localStorage.setItem(key, fingerprint);
        window.dispatchEvent(new Event(REVIEW_EVENT));
      } catch {
        /* The in-memory dismissal still lasts for this connection. */
      }
    }
    setDismissed(signature);
  };
  const needsAgent = setup.items.some((item) => item.state === "missing" && item.key === "agent");
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!value) close();
      }}
    >
      <DialogContent mobilePresentation="sheet" className={cn(DIALOG_COLUMN, "outline-none")}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription className="sr-only">{t("welcome")}</DialogDescription>
        </DialogHeader>
        <div className={DIALOG_BODY}>
          <Checklist setup={setup} review />
        </div>
        <DialogFooter className="shrink-0">
          <Button variant="ghost" onClick={close}>
            {t("continue")}
          </Button>
          <Button asChild onClick={close}>
            <Link href={needsAgent ? "/agents" : "/settings/mobile"}>
              {needsAgent ? nav("agents") : t("settings")}
            </Link>
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const REVIEW_EVENT = "agenticos:mobile-setup-reviewed";
function subscribeReview(notify: () => void) {
  window.addEventListener("storage", notify);
  window.addEventListener(REVIEW_EVENT, notify);
  return () => {
    window.removeEventListener("storage", notify);
    window.removeEventListener(REVIEW_EVENT, notify);
  };
}
