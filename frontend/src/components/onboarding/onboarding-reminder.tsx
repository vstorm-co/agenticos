"use client";

import Link from "next/link";
import { Compass, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import type { StartScope } from "@/lib/onboarding-api";
import type { ReminderDays } from "@/lib/console-experience-api";
import styles from "./onboarding-reminder.module.css";

export interface OnboardingReminderView {
  href: string;
  scope: StartScope;
  snoozeDays: ReminderDays;
  /** Steps behind and in all, from the server; absent where the setup is one screen. */
  progress?: { done: number; total: number } | null;
  dismiss: () => void;
  dismissing: boolean;
  failed: boolean;
}

export function OnboardingReminderCard({
  collapsed = false,
  onNavigate,
  reminder,
}: {
  collapsed?: boolean;
  onNavigate?: () => void;
  reminder: OnboardingReminderView;
}) {
  const { href } = reminder;
  const t = useTranslations("start.sidebarReminder");
  const scopes = useTranslations("start.scopes");
  const shared = reminder.scope === "personal" ? null : reminder.scope;
  const title = shared ? scopes(`${shared}.title`) : t("title");
  const { progress } = reminder;
  const count = progress ? t("progress", { done: progress.done, total: progress.total }) : null;
  if (collapsed)
    return (
      <Link
        href={href}
        onClick={onNavigate}
        title={title}
        aria-label={title}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch-hit mx-auto mb-1 grid size-9 shrink-0 place-items-center rounded-lg outline-none focus-visible:ring-2"
      >
        <span className={cn(styles.railMark, styles.unfinished)}>
          <Compass className="size-4 shrink-0" aria-hidden />
        </span>
      </Link>
    );

  // The same row as the desktop app's offer, so the sidebar's foot reads as
  // one list rather than two cards in two styles.
  return (
    <article aria-label={title} className={styles.card}>
      <div className={styles.row}>
        {/* One short label for every stage, so it fits the sidebar's width;
            which stage is left is the link's name and its tooltip. */}
        <Link
          href={href}
          onClick={onNavigate}
          aria-label={count ? `${title}, ${count}` : title}
          title={title}
          className={styles.rowLink}
        >
          <span className={styles.rowIcon} aria-hidden>
            <Compass />
          </span>
          <span className={styles.rowTitle}>{t("title")}</span>
          {count && (
            <span className={styles.count} aria-hidden>
              {count}
            </span>
          )}
        </Link>
        {!shared && (
          <button
            type="button"
            disabled={reminder.dismissing}
            onClick={reminder.dismiss}
            aria-label={t("snoozeDays", { days: reminder.snoozeDays })}
            title={t("snoozeDays", { days: reminder.snoozeDays })}
            className={styles.dismiss}
          >
            <X className="size-3.5" aria-hidden />
          </button>
        )}
      </div>
      {progress && (
        <span className={styles.track} aria-hidden>
          <span
            className={styles.fill}
            style={{ inlineSize: `${(100 * progress.done) / progress.total}%` }}
          />
        </span>
      )}
      {!shared && reminder.failed && (
        <p role="alert" className={styles.failure}>
          {t("saveFailed")}
        </p>
      )}
    </article>
  );
}
