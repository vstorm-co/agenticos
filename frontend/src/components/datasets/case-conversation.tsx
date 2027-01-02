"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useTranslations } from "next-intl";
import { MarkdownContent } from "@/components/chat/markdown-content";
import { cn } from "@/lib/utils";
import type { DatasetCaseContent } from "@/types/datasets";

/** Transcript styling from chat, without attributing a saved case to its reader. */
function CaseTurn({
  kind,
  label,
  text,
}: {
  kind: "user" | "assistant" | "reference";
  label: string;
  text: string;
}) {
  if (kind === "user")
    return (
      <li className="flex min-w-0 flex-col items-end">
        <h3 className="sr-only">{label}</h3>
        <div className="bg-foreground/[0.07] max-w-[92%] rounded-2xl rounded-ee-md px-4 py-3 text-sm break-words whitespace-pre-wrap">
          {text}
        </div>
      </li>
    );
  return (
    <li
      className={cn("min-w-0 space-y-1.5", kind === "reference" && "bg-card rounded-2xl px-4 py-3")}
    >
      <h3
        className={cn(
          "text-muted-foreground text-sm font-medium",
          kind === "assistant" && "sr-only",
        )}
      >
        {label}
      </h3>
      <div className="prose-sm w-full min-w-0 text-sm leading-relaxed wrap-anywhere">
        <MarkdownContent content={text} inertImages />
      </div>
    </li>
  );
}

/** A reference is an expectation, explicitly labelled rather than posed as a recorded answer. */
export function CaseConversation({
  content,
}: {
  content: Pick<DatasetCaseContent, "history" | "input" | "reference_answer">;
}) {
  const t = useTranslations("datasets");
  return (
    <section aria-label={t("conversationTitle")} className="space-y-6">
      {content.history.length > 0 && (
        <NativeDisclosure className="group border-border border-b pb-4">
          <summary className="text-muted-foreground flex min-h-10 cursor-pointer items-center gap-2 text-sm">
            {t("turnsBefore", { count: content.history.length })}
          </summary>
          <ol className="space-y-7 py-6">
            {content.history.map((turn, index) => (
              <CaseTurn
                key={index}
                kind={turn.role}
                label={t(`role.${turn.role}`)}
                text={turn.content}
              />
            ))}
          </ol>
        </NativeDisclosure>
      )}
      <ol className="space-y-7">
        <CaseTurn kind="user" label={t("field.input")} text={content.input} />
        {content.reference_answer && (
          <CaseTurn
            kind="reference"
            label={t("field.reference_answer")}
            text={content.reference_answer}
          />
        )}
      </ol>
    </section>
  );
}
