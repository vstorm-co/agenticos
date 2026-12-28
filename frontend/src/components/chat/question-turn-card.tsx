"use client";

import { useLayoutEffect, useRef } from "react";
import { CheckCircle2, ChevronDown, MessageCircleQuestion } from "lucide-react";
import { useTranslations } from "next-intl";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { QuestionPrompt } from "@/components/ui/question-prompt";
import type { ToolCall } from "@/types";
import type { QuestionInteraction } from "./question-interaction";
import { AskedResult, parseAsked, type AskedQuestion } from "./tool-results/asked";
import { ToolCallCard } from "./tool-call-card";

/** The same surface owns waiting, submission and the persisted answer receipt. */
export function QuestionTurnCard({
  calls,
  interaction,
  answered,
  askedBy,
}: {
  calls: ToolCall[];
  interaction?: QuestionInteraction | null;
  answered?: AskedQuestion[];
  askedBy?: string;
}) {
  const root = useRef<HTMLDivElement>(null);
  const restoreFocus = useRef(false);
  const wasInteractive = useRef(!!interaction);
  useLayoutEffect(() => {
    if (
      wasInteractive.current &&
      !interaction &&
      restoreFocus.current &&
      document.activeElement === document.body
    )
      root.current?.querySelector("summary")?.focus({ preventScroll: true });
    wasInteractive.current = !!interaction;
  }, [interaction]);
  const t = useTranslations("chat.questions");
  const tools = useTranslations("chat.tools");
  const chat = useTranslations("chat");
  const ui = useTranslations("ui");
  const asked = answered ?? calls.flatMap((call) => parseAsked(call) ?? []);
  if (asked.length === 0 && !interaction)
    return (
      <>
        {calls.map((call) => (
          <ToolCallCard key={call.id} toolCall={call} mcpServers={[]} />
        ))}
      </>
    );
  const title =
    calls.length === 0 && !interaction
      ? askedBy
        ? chat("askUserAskedBy", { name: askedBy })
        : chat("askUserAsked")
      : t(interaction ? "heading" : "answered");
  const answerOf = (item: AskedQuestion) =>
    item.answer === null
      ? tools("notAnsweredYet")
      : item.answer.length === 0
        ? ui("skipped")
        : item.answer.join(", ");
  const heading = (
    <span className="flex items-center gap-2 text-sm font-medium">
      <MessageCircleQuestion className="text-muted-foreground size-4 shrink-0" aria-hidden />
      <span>{title}</span>
    </span>
  );
  // One element from the question asked to its answer, so focus and the
  // transcript's anchor stay put when the card folds into its line.
  return (
    <div
      ref={root}
      data-chat-question
      data-chat-anchor={calls[0]?.id ?? interaction?.id ?? "question-receipt"}
      data-question-pending={!!interaction || undefined}
      className={
        interaction
          ? "border-border bg-card my-3 w-full min-w-0 rounded-2xl border"
          : "my-2 w-full min-w-0"
      }
    >
      {!interaction ? (
        <AnsweredReceipt asked={asked} answerOf={answerOf} calls={calls} title={title} />
      ) : (
        <>
          <div className="flex items-center gap-2 px-4 pt-3 pb-2">
            {heading}
            {interaction.submitting && (
              <span role="status" className="text-muted-foreground ml-auto text-xs">
                {t("submitting")}
              </span>
            )}
          </div>
          <div data-question-panel className="max-h-[min(32rem,65dvh)] overflow-y-auto px-1 pb-1">
            <QuestionPrompt
              embedded
              autoFocus={false}
              questions={interaction.questions}
              disabled={interaction.disabled || interaction.submitting}
              onComplete={(answers) => {
                restoreFocus.current = !!root.current?.contains(document.activeElement);
                interaction.onAnswer(answers);
              }}
            />
          </div>
          {calls.length > 0 && (
            <NativeDisclosure className="border-border/60 border-t px-4 py-2">
              <summary className="text-muted-foreground focus-visible:outline-ring cursor-pointer text-xs">
                {t("details")}
              </summary>
              <div className="pt-2">
                {calls.map((call) => (
                  <ToolCallCard key={call.id} toolCall={call} mcpServers={[]} />
                ))}
              </div>
            </NativeDisclosure>
          )}
        </>
      )}
    </div>
  );
}

/**
 * Keep the original headers for tool results. Only the receipt turns machine
 * keys into labels, with the full questions available on expansion.
 */
function AnsweredReceipt({
  asked,
  answerOf,
  calls,
  title,
}: {
  asked: AskedQuestion[];
  answerOf: (item: AskedQuestion) => string;
  calls: ToolCall[];
  title: string;
}) {
  const t = useTranslations("chat.questions");
  const label = ({ header, question }: AskedQuestion) =>
    /^[a-z][a-z0-9]*(_[a-z0-9]+)*$/.test(header)
      ? header.charAt(0).toUpperCase() + header.slice(1).replaceAll("_", " ")
      : header || question;
  return (
    <NativeDisclosure className="group/receipt">
      <summary
        data-plain
        className="hover:bg-foreground/5 focus-visible:bg-foreground/5 focus-visible:ring-ring/60 w-fit max-w-full cursor-pointer list-none rounded-lg px-2.5 transition-colors focus-visible:ring-1 focus-visible:outline-hidden! focus-visible:ring-inset [&::-webkit-details-marker]:hidden"
      >
        <span className="text-muted-foreground flex min-w-0 items-start gap-2 text-[13px] leading-5">
          <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span className="sr-only">{title}</span>
          <span className="flex min-w-0 flex-wrap gap-x-4 gap-y-1">
            {asked.map((item, index) => (
              <span key={index} className="min-w-0 [overflow-wrap:anywhere]">
                <span className="font-normal">{label(item)}</span>{" "}
                <span className="text-foreground">{answerOf(item)}</span>
              </span>
            ))}
          </span>
          <ChevronDown
            className="mt-0.5 size-3.5 shrink-0 transition group-open/receipt:rotate-180 motion-reduce:transition-none"
            aria-hidden
          />
        </span>
      </summary>
      <div className="mt-2 space-y-2 pl-6 [overflow-wrap:anywhere]">
        <AskedResult asked={asked} />
        {calls.length > 0 && (
          <NativeDisclosure>
            <summary className="text-muted-foreground focus-visible:outline-ring cursor-pointer text-xs">
              {t("details")}
            </summary>
            <div className="pt-2">
              {calls.map((call) => (
                <ToolCallCard key={call.id} toolCall={call} mcpServers={[]} />
              ))}
            </div>
          </NativeDisclosure>
        )}
      </div>
    </NativeDisclosure>
  );
}
