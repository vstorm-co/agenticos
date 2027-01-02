"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { percent } from "@/components/evals/format";
import { Button } from "@/components/ui";
import { useCountUp } from "@/hooks/use-count-up";

/** How long the face waits for the last verdict before it is glad. */
const GLAD_AFTER_MS = 500;

export interface Reviewed {
  agentId: string | null;
  good: number;
  total: number;
}

/** The end of a review: what all that reading came to, and the one thing worth doing next. */
export function ReviewDone({
  reviewed: { agentId, good, total },
  onFix,
  onClose,
}: {
  reviewed: Reviewed;
  /** Shows the answers that were not good. */
  onFix: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("datasets.reviewDone");
  const locale = useLocale();
  const share = useCountUp(good / total);
  const [glad, setGlad] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setGlad(true), GLAD_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <section
      role="status"
      className="flex flex-1 flex-col items-center justify-center gap-6 py-16 text-center"
    >
      {agentId && (
        <AgentFace agentId={agentId} mood={glad ? "done" : undefined} className="size-28" />
      )}
      <div className="space-y-1">
        <p className="text-6xl font-semibold tracking-tight tabular-nums">
          {percent(share, locale)}
        </p>
        <p className="text-muted-foreground text-base">{t("summary", { good, total })}</p>
      </div>
      <div className="flex flex-wrap justify-center gap-2">
        {good < total && <Button onClick={onFix}>{t("fix", { count: total - good })}</Button>}
        <Button variant={good < total ? "outline" : "default"} onClick={onClose}>
          {t("close")}
        </Button>
      </div>
    </section>
  );
}
