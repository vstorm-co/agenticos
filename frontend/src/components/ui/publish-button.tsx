"use client";

import { useEffect } from "react";
import { Check } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, type ButtonProps } from "@/components/ui/button";

import styles from "./publish-button.module.css";

/** How long the button says that a version is live before what it is in moves on. */
export const LIVE_MS = 1600;

/**
 * The button that puts a version live, and says so itself.
 *
 * It fills while the version is being published and ends with a tick and the
 * version's number, so there is no message elsewhere to look for.
 */
export function PublishButton({
  publishing = false,
  live = null,
  onSettled,
  disabled,
  children,
  ...props
}: Omit<ButtonProps, "loading"> & {
  publishing?: boolean;
  /** The version just published, once it is. */
  live?: number | null;
  /** Called with the version when the tick has been read. */
  onSettled: (version: number) => void;
}) {
  const t = useTranslations("agents");
  useEffect(() => {
    if (live === null) return;
    const timer = setTimeout(() => onSettled(live), LIVE_MS);
    return () => clearTimeout(timer);
  }, [live, onSettled]);
  const state = live !== null ? "live" : publishing ? "publishing" : undefined;
  return (
    <Button
      {...props}
      disabled={disabled || state !== undefined}
      aria-busy={publishing || undefined}
      data-publish={state}
      className={styles.button}
    >
      <span className={styles.label} role={state === "live" ? "status" : undefined}>
        {live !== null ? (
          <>
            <Check aria-hidden className={styles.tick} />
            {t("versionLive", { version: live })}
          </>
        ) : (
          children
        )}
      </span>
    </Button>
  );
}
