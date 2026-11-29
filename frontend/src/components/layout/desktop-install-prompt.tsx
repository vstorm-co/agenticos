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
  return (
    <aside className={cn(styles.card, embedded && styles.embedded)} aria-label={t("title")}>
      <div className={styles.heading}>
        <span className={styles.desktopArtwork} aria-hidden>
          <MonitorDown className="size-5" />
        </span>
        <h3>{t("title")}</h3>
        <button
          type="button"
          aria-label={t("dismiss")}
          onClick={dismiss}
          disabled={dismissing}
          className={styles.dismiss}
        >
          <X className="size-3.5" aria-hidden />
        </button>
      </div>
      <p className={styles.hint}>{t("description")}</p>
      <a
        href="https://github.com/vstorm-co/agenticos/releases/latest"
        target="_blank"
        rel="noopener noreferrer"
        className={styles.action}
      >
        <span className={styles.actionLabel}>{t("download")}</span>
        <ArrowUpRight className="size-3.5" aria-hidden />
      </a>
    </aside>
  );
}
