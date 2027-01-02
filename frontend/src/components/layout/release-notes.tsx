"use client";
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { version } from "../../../package.json";
import { useConsolePresentation } from "@/components/settings/console-experience-provider";
import { useAuthStore } from "@/stores/auth-store";
import { useReleaseNotesStore } from "@/stores/release-notes-store";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useCurrentRelease } from "@/hooks/use-current-release";
import { isNewerRelease, memberReleaseNotes } from "@/lib/releases";
import { isAppAdmin } from "@/lib/utils";
import { MarkdownContent } from "@/components/chat/markdown-content";
import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui";

const NEW_ACCOUNT_MS = 24 * 60 * 60 * 1000;

function isNewAccount(createdAt: string | undefined): boolean {
  const created = createdAt === undefined ? Number.NaN : Date.parse(createdAt);
  return Number.isFinite(created) && Date.now() - created < NEW_ACCOUNT_MS;
}

/** Public release notes after sign-in, once per account and installed version on this device. */
export function ReleaseNotes() {
  const userId = useAuthStore((s) => s.user?.id);
  const { productNotices } = useConsolePresentation();
  return userId && productNotices ? <AccountReleaseNotes key={userId} userId={userId} /> : null;
}
function AccountReleaseNotes({ userId }: { userId: string }) {
  const t = useTranslations("nav");
  const operator = useAuthStore((s) => isAppAdmin(s.user));
  const createdAt = useAuthStore((s) => s.user?.created_at);
  const seen = useReleaseNotesStore((s) => s.acknowledged[userId]);
  const acknowledge = useReleaseNotesStore((s) => s.acknowledge);
  // An account opened today has no earlier version to compare with: a list of
  // changes is not news to somebody who has just arrived, and it landed on top
  // of their first screen. Its baseline is the version it started on.
  const [arrived] = useState(() => isNewAccount(createdAt));
  const firstVisit = seen === undefined && arrived;
  // A phone opens the app for one thing at a time, and the notes took its whole
  // screen first. They open on a computer.
  const phone = usePhoneLayout();
  const unseen = !phone && !firstVisit && (seen === undefined || isNewerRelease(seen, version));
  useEffect(() => {
    if (firstVisit) acknowledge(userId, version);
  }, [firstVisit, acknowledge, userId]);
  const { data } = useCurrentRelease(unseen);
  const [open, setOpen] = useState(false);
  const release = data?.release;
  // Upgrade steps and migration notes are for whoever runs the deployment; a
  // release that holds only those has nothing to tell anyone else.
  const notes = release ? (operator ? release.body : memberReleaseNotes(release.body)) : "";
  // Nothing to tell this reader about the release: it is handled, so the notes
  // are not asked for again on every return to the window.
  const nothingForReader = release !== undefined && release !== null && !notes;
  useEffect(() => {
    if (unseen && nothingForReader) acknowledge(userId, version);
  }, [unseen, nothingForReader, acknowledge, userId]);
  useEffect(() => {
    if (!unseen || !notes || open) return;
    const tryOpen = () => {
      if (!document.querySelector('[role="dialog"], [role="alertdialog"], .driver-popover'))
        setOpen(true);
    };
    // Let onboarding/readiness take priority; show after its dialog is dismissed.
    const observer = new MutationObserver(tryOpen);
    const timer = setTimeout(() => {
      tryOpen();
      observer.observe(document.body, { childList: true, subtree: true });
    }, 800);
    return () => {
      clearTimeout(timer);
      observer.disconnect();
    };
  }, [unseen, notes, open]);
  if (!release || !notes) return null;
  const close = () => {
    acknowledge(userId, version);
    setOpen(false);
  };
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) close();
      }}
    >
      <DialogContent className="flex max-h-[85dvh] max-w-2xl flex-col overflow-hidden">
        <DialogHeader>
          <DialogTitle>{t("whatsNewTitle", { version })}</DialogTitle>
          <DialogDescription>{t("whatsNewDescription")}</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto py-2 pr-2">
          <MarkdownContent content={notes} inertImages bareCode />
        </div>
        <DialogFooter>
          <a
            href={release.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-muted-foreground inline-flex min-h-9 items-center text-sm underline underline-offset-4 sm:mr-auto"
          >
            {t("viewRelease")}
          </a>
          <Button onClick={close}>{t("whatsNewDone")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
