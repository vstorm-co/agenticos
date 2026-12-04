"use client";

import Link from "next/link";
import { ArrowRight, Compass, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import type { StartScope } from "@/lib/onboarding-api";
import type { ReminderDays } from "@/lib/console-experience-api";
import styles from "./onboarding-reminder.module.css";

export interface OnboardingReminderView {
  href: string;
  scope: StartScope;
  snoozeDays: ReminderDays;
  dismiss: () => void;
  dismissing: boolean;
  failed: boolean;
}

export function OnboardingReminderCard({
  collapsed = false,
  onNavigate,
  reminder,
  embedded = false,
}: {
  collapsed?: boolean;
  onNavigate?: () => void;
  reminder: OnboardingReminderView;
  embedded?: boolean;
}) {
  const { href } = reminder;
  const t = useTranslations("start.sidebarReminder");
  const scopes = useTranslations("start.scopes");
  const shared = reminder.scope === "personal" ? null : reminder.scope;
  const title = shared ? scopes(`${shared}.title`) : t("title");
  if (collapsed)
    return (
      <Link
        href={href}
        onClick={onNavigate}
        title={title}
        aria-label={title}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring touch:min-h-11 touch:min-w-11 mx-auto mb-1 grid size-9 shrink-0 place-items-center rounded-lg outline-none focus-visible:ring-2"
      >
        <span className={cn(styles.railMark, styles.unfinished)}>
          <Compass className="size-4 shrink-0" aria-hidden />
        </span>
      </Link>
    );

  return (
    <article aria-label={title} className={cn(styles.card, embedded && styles.embedded)}>
      <div className={cn(styles.artwork, styles.setupArtwork)} aria-hidden="true">
        <span className={styles.artworkIcon}>
          <Compass className="size-5" />
        </span>
      </div>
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
      <div className={styles.content}>
        <h3>{shared ? scopes(`${shared}.title`) : t("heading")}</h3>
        {shared !== "deployment" && (
          <p className={styles.hint}>
            {t(shared === "organization" ? "organizationHint" : "hint")}
          </p>
        )}
        <Link href={href} onClick={onNavigate} aria-label={title} className={styles.action}>
          <span className={styles.actionLabel}>{scopes("continueShort")}</span>
          <ArrowRight className="size-3.5" aria-hidden />
        </Link>
        {!shared && reminder.failed && (
          <p role="alert" className="text-destructive text-xs">
            {t("saveFailed")}
          </p>
        )}
      </div>
    </article>
  );
}
