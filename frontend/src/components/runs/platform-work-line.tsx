"use client";

import { useId, useState, type ReactNode, type Ref } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui";
import { heldFigures } from "@/lib/query-freshness";
import type { RunsLeftOut } from "@/types/runs";

/**
 * Says whether the list below holds platform work, and changes that.
 *
 * Left out, it says how many runs that is and what they cost, because a list that hides
 * rows without saying so reads as the whole history. With nothing left out there is
 * nothing to say, and its place is held only until the first answer shows which it is.
 * Between a press and its answer the figures are not known, so the sentence does without
 * them rather than printing the old ones or a zero.
 *
 * Once pressed it stays, whatever the list answers: going away, it would take the
 * keyboard focus and the way back with it. Every sentence names its button `toggle`,
 * the key React holds the element by, so a press changes only its words.
 */
export function PlatformWorkLine({
  shown,
  leftOut,
  waiting,
  loading,
  isStale,
  onShownChange,
  ref,
}: {
  shown: boolean;
  /** As `useRuns` answers it: undefined before an answer, null from a list that holds it all. */
  leftOut: RunsLeftOut | null | undefined;
  /** Whether a row below is platform work all the same, because it waits for approval. */
  waiting: boolean;
  /** Whether the list's first answer is still on its way. */
  loading: boolean;
  /** Whether `leftOut` still answers the question before this one. */
  isStale: boolean;
  onShownChange: (shown: boolean) => void;
  /** The button, for a control elsewhere that shows platform work and goes away. */
  ref?: Ref<HTMLButtonElement>;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();
  const sentenceId = useId();
  const [pressed, setPressed] = useState(false);

  const nothingLeftOut = leftOut === undefined || leftOut?.run_count === 0;
  const silent = nothingLeftOut && !shown && !pressed;
  if (silent && !loading) return null;

  const toggle = (label: ReactNode) => (
    <Button
      ref={ref}
      variant="link"
      size="sm"
      // Held figures take no clicks, and this is no figure.
      className="pointer-events-auto h-auto p-0 text-xs"
      aria-describedby={sentenceId}
      onClick={() => {
        setPressed(true);
        onShownChange(!shown);
      }}
    >
      {label}
    </Button>
  );
  const sentence = () => {
    if (shown) return t.rich("platformWorkIncluded", { toggle });
    if (!leftOut || leftOut.run_count === 0) return t.rich("platformWorkLeftOut", { toggle });
    return t.rich("platformWorkLeftOutCount", {
      count: leftOut.run_count,
      amount: money.runCost(leftOut.cost_usd, leftOut.partial_run_count > 0, locale),
      toggle,
    });
  };
  return (
    <div className="touch:min-h-11 flex min-h-4 min-w-0 items-center">
      {!silent && (
        <p
          id={sentenceId}
          aria-live="polite"
          {...heldFigures(isStale, "text-muted-foreground text-xs")}
        >
          {sentence()}
          {waiting && !shown && <> {t("platformWorkWaiting")}</>}
        </p>
      )}
    </div>
  );
}
