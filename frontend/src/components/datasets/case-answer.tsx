"use client";

import { Check, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { MarkdownContent } from "@/components/chat/markdown-content";
import type { LatestAnswer } from "@/hooks/use-latest-answers";
import { cn } from "@/lib/utils";

/** Whether the last answer to a question was right, as one mark. */
export function AnswerMark({ passed }: { passed: boolean | null }) {
  const t = useTranslations("datasets.answer");
  const label = t(passed === null ? "undecided" : passed ? "right" : "wrong");
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      className={cn(
        "grid size-5 shrink-0 place-items-center rounded-full",
        passed === null
          ? "bg-muted"
          : passed
            ? "bg-success/15 text-success-ink"
            : "bg-destructive/15 text-destructive-ink",
      )}
    >
      {passed === null ? null : passed ? (
        <Check className="size-3" strokeWidth={3} aria-hidden />
      ) : (
        <X className="size-3" strokeWidth={3} aria-hidden />
      )}
    </span>
  );
}

/** What the agent said to this question last time, under what it should have said. */
export function CaseAnswer({ answer, agentName }: { answer: LatestAnswer; agentName: string }) {
  const t = useTranslations("datasets.answer");
  return (
    <section className="mt-7 space-y-3 border-t pt-6">
      <div className="flex items-center gap-2">
        <AgentFace agentId={answer.agentId} className="size-7" />
        <h3 className="min-w-0 flex-1 truncate text-sm font-medium">
          {t("said", { name: agentName })}
        </h3>
        <AnswerMark passed={answer.passed} />
      </div>
      {answer.answer !== null ? (
        <div className="prose-sm min-w-0 text-sm leading-relaxed wrap-anywhere">
          <MarkdownContent content={answer.answer} inertImages />
        </div>
      ) : (
        <p className="text-muted-foreground text-sm">{answer.error ?? t("nothing")}</p>
      )}
    </section>
  );
}
