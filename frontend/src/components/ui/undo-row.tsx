"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import { REMOVAL_UNDO_MS, useRemovalStore } from "@/stores/removal-store";

import styles from "./undo-row.module.css";

/** The time left to take something back, drawn as the fill of the button around it. */
export function UndoTime({ ms, className }: { ms: number; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(styles.time, className)}
      style={{ animationDuration: `${ms}ms` }}
    />
  );
}

/** The whole row as one button that puts a deleted thing back. */
export function UndoButton({
  removalKey,
  name,
  className,
}: {
  removalKey: string;
  name: string;
  className?: string;
}) {
  const t = useTranslations("ui");
  const undo = useRemovalStore((state) => state.undo);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // The control that deleted it is gone, and a keyboard's place with it.
    if (document.activeElement === document.body) button.current?.focus({ preventScroll: true });
  }, []);
  return (
    <button
      ref={button}
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        undo(removalKey);
      }}
      onKeyDown={(event) => event.stopPropagation()}
      className={cn(
        "bg-secondary text-secondary-foreground focus-visible:outline-ring absolute inset-0 z-[1] flex min-w-0 items-center justify-center gap-3 overflow-hidden rounded-xl px-4 text-sm focus-visible:outline-2 focus-visible:-outline-offset-2",
        className,
      )}
    >
      <UndoTime ms={REMOVAL_UNDO_MS} />
      {/* Not `role="status"`: a browser leaves that out of the button's name. */}
      <span aria-live="polite" className="text-muted-foreground relative min-w-0 truncate">
        {t("removedNamed", { name })}
      </span>
      <span className="relative shrink-0 font-medium">{t("undoRemoval")}</span>
    </button>
  );
}

/**
 * A row, or a card, that a delete can be taken back on: it turns into Undo where
 * it stands, and closes up once the time is over.
 *
 * Delete with `useRemovalStore().remove(removalKey, send)`. The row does not have
 * to be on screen for the delete to be sent.
 */
export function UndoRow({
  removalKey,
  name,
  className,
  children,
}: {
  removalKey: string;
  name: string;
  className?: string;
  children: ReactNode;
}) {
  const phase = useRemovalStore((state) => state.phases[removalKey]);
  return (
    <div
      data-removal={phase}
      className={cn(
        styles.row,
        phase === "held" && styles.held,
        phase === "sent" && styles.sent,
        className,
      )}
    >
      <div className={styles.fold} inert={phase !== undefined}>
        {children}
      </div>
      {phase === "held" && <UndoButton removalKey={removalKey} name={name} />}
    </div>
  );
}
