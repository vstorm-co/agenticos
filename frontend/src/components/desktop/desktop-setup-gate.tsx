"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTranslations } from "next-intl";
import { usePathname } from "next/navigation";
import { stripLocale } from "@/lib/active-route";
import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui";
import { useDesktopSetup } from "@/hooks/use-desktop-setup";
import { useArrival } from "@/hooks/use-arrival";
import { useShellEvent } from "@/hooks/use-desktop";
import { useDesktopPreferencesStore } from "@/stores/desktop-preferences-store";
import { ReadinessPanel } from "./readiness-panel";
import { OPEN_DESKTOP_SETUP } from "./desktop-setup-menu-item";

/** A connection review is per server/account/org and explicit connection revision, never user age. */
export function DesktopSetupGate() {
  const t = useTranslations("desktop.readiness");
  const setup = useDesktopSetup();
  const acceptingInvitation = stripLocale(usePathname()).startsWith("/invitations");
  const hydrated = useSyncExternalStore(
    useDesktopPreferencesStore.persist.onFinishHydration,
    useDesktopPreferencesStore.persist.hasHydrated,
    () => false,
  );
  const reviewed = useDesktopPreferencesStore((s) =>
    setup.scope ? s.reviewed[setup.scope] : undefined,
  );
  const mark = useDesktopPreferencesStore((s) => s.review);
  const offered = useRef(new Set<string>());
  const [requestedOpen, setOpen] = useState(false);
  const [repair, setRepair] = useState<string | null>(null);
  useEffect(() => {
    const openSetup = () => {
      setRepair(null);
      setOpen(true);
    };
    window.addEventListener(OPEN_DESKTOP_SETUP, openSetup);
    return () => window.removeEventListener(OPEN_DESKTOP_SETUP, openSetup);
  }, []);
  const settled = setup.items.every((item) => item.state !== "checking");
  const needsSetup = setup.items.some(
    (item) =>
      ["account", "device", "agent", "model"].includes(item.key) &&
      (item.state === "missing" || item.state === "error"),
  );
  const reviewDue =
    hydrated &&
    settled &&
    !!setup.scope &&
    setup.revision !== undefined &&
    reviewed !== setup.revision;
  // Answered for this connection already, so nothing waits for the checks.
  const answered = setup.revision !== undefined && reviewed === setup.revision;
  const turn = useArrival(
    "setup",
    acceptingInvitation || answered
      ? "none"
      : !settled
        ? "checking"
        : reviewDue && needsSetup
          ? "ready"
          : "none",
  );
  const open = requestedOpen || turn;
  useEffect(() => {
    if (reviewDue && !needsSetup && setup.scope && setup.revision !== undefined)
      mark(setup.scope, setup.revision);
  }, [reviewDue, needsSetup, setup.scope, setup.revision, mark]);
  useShellEvent("desktop:repair-needed", (value) => {
    if (typeof value === "string" && !offered.current.has(value)) {
      offered.current.add(value);
      setRepair(value);
      setOpen(true);
      setup.refresh();
    }
  });
  const close = () => {
    if (setup.scope && setup.revision !== undefined) mark(setup.scope, setup.revision);
    setOpen(false);
  };
  return (
    <>
      <Dialog
        open={open}
        onOpenChange={(value) => {
          if (!value) close();
        }}
      >
        <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{t("welcome")}</DialogTitle>
            <DialogDescription>{t("welcomeHint")}</DialogDescription>
          </DialogHeader>
          <ReadinessPanel repair={repair} />
          <DialogFooter>
            <Button variant="outline" onClick={close}>
              {t("later")}
            </Button>
            <Button onClick={close}>{t("done")}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
