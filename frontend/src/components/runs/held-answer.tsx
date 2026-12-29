"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import { ANSWER_UNDO_MS } from "@/lib/answer-undo";
import { cn } from "@/lib/utils";

import styles from "./held-answer.module.css";

/** A sent row with nothing under way for this long was refused, or the send never started. */
const SETTLED_MS = 400;

interface Held {
  approved: boolean;
  send: () => void;
}

export interface HeldAnswer {
  /** What the person answered, until the row leaves; null while it still asks. */
  held: { approved: boolean } | null;
  /** The answer is on its way: the row folds and can no longer be undone. */
  sent: boolean;
  /** Set on the row, whose neighbour takes the keyboard once the answer is sent. */
  attach: (row: HTMLDivElement | null) => void;
  hold: (approved: boolean, send: () => void) => void;
  undo: () => void;
}

/**
 * An answer to a request, kept back for a moment so it can be undone.
 *
 * Nothing can take an approved call back once it ran, so the undo is the not
 * sending. Leaving does not drop an answer: it goes out when the row goes away or
 * the page is left. A send the browser cuts off leaves the request waiting.
 * `deciding` is whether the send is under way; a row
 * still here after it ended was refused, and asks again.
 */
export function useHeldAnswer(deciding: boolean): HeldAnswer {
  const [row, attach] = useState<HTMLDivElement | null>(null);
  const waiting = useRef<Held | null>(null);
  const [held, setHeld] = useState<{ approved: boolean } | null>(null);
  const [sent, setSent] = useState(false);

  const send = useCallback(() => {
    const answer = waiting.current;
    if (answer === null) return;
    waiting.current = null;
    answer.send();
  }, []);

  useEffect(() => {
    if (held === null || sent) return;
    // Pressed from the keyboard, the button that had focus is gone.
    if (document.activeElement === document.body)
      row?.querySelector<HTMLElement>("[data-undo]")?.focus({ preventScroll: true });
    const leave = () => {
      if (row?.contains(document.activeElement))
        row
          .closest("li")
          ?.nextElementSibling?.querySelector<HTMLElement>("[data-approval-actions] button")
          ?.focus({ preventScroll: true });
      setSent(true);
      send();
    };
    const timer = setTimeout(leave, ANSWER_UNDO_MS);
    window.addEventListener("pagehide", leave);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("pagehide", leave);
    };
  }, [held, sent, send, row]);

  useEffect(() => send, [send]);

  useEffect(() => {
    if (!sent || deciding) return;
    const timer = setTimeout(() => {
      setSent(false);
      setHeld(null);
    }, SETTLED_MS);
    return () => clearTimeout(timer);
  }, [deciding, sent]);

  return {
    held,
    sent,
    attach,
    hold: (approved, sendIt) => {
      waiting.current = { approved, send: sendIt };
      setHeld({ approved });
    },
    undo: () => {
      waiting.current = null;
      setHeld(null);
    },
  };
}

/** The row an answer is held in: it folds away once sent, so the list closes up instead of jumping. */
export function HeldRow({
  answer,
  className,
  children,
}: {
  answer: HeldAnswer;
  /** The layout of what is inside. */
  className?: string;
  children: ReactNode;
}) {
  const { attach, held, sent } = answer;
  return (
    <div
      ref={attach}
      data-held-row
      data-answered={held !== null || undefined}
      data-sent={sent || undefined}
      inert={sent}
      className={styles.row}
    >
      <div className={cn(styles.fold, className)}>{children}</div>
    </div>
  );
}

/** What was answered and the way back, on one button that fills up as the time runs out. */
export function UndoAnswer({ answer, className }: { answer: HeldAnswer; className?: string }) {
  const t = useTranslations("pages.runs");
  if (answer.held === null) return null;
  const { approved } = answer.held;
  return (
    <Button
      data-undo
      size="sm"
      variant="secondary"
      onClick={answer.undo}
      className={cn("relative overflow-hidden", className)}
    >
      <span
        aria-hidden
        className={styles.time}
        style={{ animationDuration: `${ANSWER_UNDO_MS}ms` }}
      />
      <span role="status" className="relative inline-flex items-center gap-1.5">
        <svg
          viewBox="0 0 20 20"
          aria-hidden
          className={cn("size-4.5!", approved ? "text-success" : "text-muted-foreground")}
        >
          <circle cx="10" cy="10" r="10" fill="currentColor" />
          <path
            className={styles.mark}
            pathLength={1}
            d={approved ? "M5.8 10.4l2.8 2.8 5.6-6" : "M6.8 6.8l6.4 6.4M13.2 6.8l-6.4 6.4"}
          />
        </svg>
        {t(approved ? "decisionApproved" : "decisionRejected")}
      </span>
      <span className="relative underline underline-offset-4">{t("undoAnswer")}</span>
    </Button>
  );
}
