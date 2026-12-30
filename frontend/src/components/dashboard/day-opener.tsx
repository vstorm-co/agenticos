"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { AvatarFace } from "@/components/ui/avatar-face";
import { Button } from "@/components/ui";
import { useLocalClock } from "@/hooks/use-local-clock";
import { useWaitingInbox } from "@/hooks/use-waiting-inbox";
import { ROUTES } from "@/lib/constants";
import { WaitingRows } from "./waiting-rows";

/** The day this browser last opened with one thing first. */
const OPENED_KEY = "agenticos.day-opened";
/** Long enough to see that it is settled before the page follows. */
const SETTLED_MS = 900;

/** Storage a browser refuses means the day is taken as opened: no greeting beats one on every visit. */
function openedOn(): string | null {
  try {
    return window.localStorage.getItem(OPENED_KEY);
  } catch {
    return "blocked";
  }
}

/**
 * Whether today's first look at one's own page has yet to happen in this browser.
 *
 * Settled once per visit to the page: whatever is decided is remembered as the
 * day's, so nothing waiting in the morning never cuts in at noon.
 */
export function useDayOpener(enabled: boolean) {
  const now = useLocalClock();
  const [closed, setClosed] = useState(false);
  const [due, setDue] = useState<boolean | null>(null);
  const today = now === null ? null : now.toLocaleDateString("en-CA");
  if (enabled && due === null && today !== null) {
    const last = openedOn();
    setDue(last !== today && last !== "blocked");
  }
  useEffect(() => {
    if (!due || today === null) return;
    window.localStorage.setItem(OPENED_KEY, today);
  }, [due, today]);
  const close = useCallback(() => setClosed(true), []);
  return { opening: enabled && due === true && !closed, close };
}

/**
 * The day's first screen: what matters most, settled here, or straight on to the page.
 *
 * Shows `fallback`, the page's own loading, until every queue has answered: a
 * page that opened and was then replaced by a greeting would jump.
 */
export function DayOpener({ fallback, onClose }: { fallback: ReactNode; onClose: () => void }) {
  const t = useTranslations("dashboard.opener");
  const { inbox, count, isLoading } = useWaitingInbox();
  const [first, setFirst] = useState<number | null>(null);
  if (first === null && !isLoading) setFirst(count);
  const settled = first !== null && first > 0 && count < first;

  useEffect(() => {
    if (first === 0) onClose();
    if (!settled) return;
    const timer = window.setTimeout(onClose, SETTLED_MS);
    return () => window.clearTimeout(timer);
  }, [first, settled, onClose]);

  if (!first) return fallback;
  return (
    <section
      aria-label={t("title")}
      className="rise-in m-auto flex w-full max-w-xl flex-col items-center gap-6 py-10 text-center"
    >
      <span className="size-20">
        <AvatarFace seed="agenticos" mood={settled ? "done" : undefined} alive background={false} />
      </span>
      <h2 className="text-xl font-semibold">{t("title")}</h2>
      {!settled && (
        <div className="bg-card w-full rounded-2xl border px-4 py-2 text-start">
          <WaitingRows limit={1} inbox={inbox} />
        </div>
      )}
      <div className="flex flex-wrap items-center justify-center gap-2 max-md:w-full max-md:flex-col [&>*]:max-md:w-full">
        <Button onClick={onClose}>{t("go")}</Button>
        {count > 1 && (
          <Button asChild variant="ghost">
            <Link href={ROUTES.INBOX}>{t("more", { count: count - 1 })}</Link>
          </Button>
        )}
      </div>
    </section>
  );
}
