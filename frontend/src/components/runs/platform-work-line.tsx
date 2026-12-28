"use client";

import type { ReactNode, Ref } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Button } from "@/components/ui";
import type { RunsLeftOut } from "@/types/runs";

/**
 * Says whether the list below holds platform work, and changes that.
 *
 * Left out, it says how many runs that is and what they cost, because a list that hides
 * rows without saying so reads as the whole history. With nothing left out there is
 * nothing to say. Between a press and its answer the figures are not known, so the
 * sentence does without them rather than printing the old ones or a zero.
 *
 * Every sentence names its button `toggle`: that is the key React holds the element by,
 * so a press changes its words and the keyboard focus stays on it.
 */
export function PlatformWorkLine({
  shown,
  leftOut,
  onShownChange,
  ref,
}: {
  shown: boolean;
  /** As `useRuns` answers it: undefined before an answer, null from a list that holds it all. */
  leftOut: RunsLeftOut | null | undefined;
  onShownChange: (shown: boolean) => void;
  /** The button, for a control elsewhere that shows platform work and goes away. */
  ref?: Ref<HTMLButtonElement>;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();

  if (!shown && (leftOut === undefined || leftOut?.run_count === 0)) return null;

  const toggle = (label: ReactNode) => (
    <Button
      ref={ref}
      variant="link"
      size="sm"
      className="h-auto p-0 text-xs"
      onClick={() => onShownChange(!shown)}
    >
      {label}
    </Button>
  );
  const sentence = () => {
    if (shown) return t.rich("platformWorkIncluded", { toggle });
    if (!leftOut) return t.rich("platformWorkLeftOut", { toggle });
    return t.rich("platformWorkLeftOutCount", {
      count: leftOut.run_count,
      amount: money.runCost(leftOut.cost_usd, leftOut.partial_run_count > 0, locale),
      toggle,
    });
  };
  return (
    <div className="touch:min-h-11 flex min-w-0 items-center">
      <p className="text-muted-foreground text-xs">{sentence()}</p>
    </div>
  );
}
