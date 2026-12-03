"use client";

import { ArrowUpRight, MonitorDown, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import styles from "../onboarding/onboarding-reminder.module.css";

export function DesktopInstallCard({
  dismiss,
  embedded = false,
  dismissing = false,
}: {
  dismiss: () => void;
  embedded?: boolean;
  dismissing?: boolean;
}) {
  const t = useTranslations("layout.desktopInstall");
  // One row, not an illustrated card: the sidebar carries it on every page,
  // and at 170 px it pushed the navigation below the fold on a laptop screen.
  return (
    <article
      className={cn(styles.card, styles.desktopCard, styles.row, embedded && styles.embedded)}
      aria-label={t("title")}
    >
      <a
        href="https://github.com/vstorm-co/agenticos/releases/latest"
        target="_blank"
        rel="noopener noreferrer"
        title={t("description")}
        className={styles.rowLink}
      >
        <MonitorDown className={styles.rowIcon} aria-hidden />
        <span className={styles.rowText}>
          <span className={styles.rowTitle}>{t("title")}</span>
          <span className={styles.rowHint}>{t("download")}</span>
        </span>
        <ArrowUpRight className="size-3.5 shrink-0" aria-hidden />
      </a>
      <button
        type="button"
        aria-label={t("dismiss")}
        title={t("dismiss")}
        onClick={dismiss}
        disabled={dismissing}
        className={cn(styles.dismiss, styles.rowDismiss)}
      >
        <X className="size-3.5" aria-hidden />
      </button>
    </article>
  );
}
