"use client";

import { useLayoutEffect, useRef } from "react";
import { useCompareVariant } from "@/lib/compare-variant";
import { ChevronDown, CornerDownRight, MessageCircleQuestion } from "lucide-react";
import { useTranslations } from "next-intl";
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { QuestionPrompt } from "@/components/ui/question-prompt";
import type { ToolCall } from "@/types";
import type { QuestionInteraction } from "./question-interaction";
import { AskedResult, parseAsked, type AskedQuestion } from "./tool-results/asked";
import { ToolCallCard } from "./tool-call-card";

/** How an answered round reads in the transcript, picked by `?qa=` while it is compared. */
export const RECEIPT_VARIANTS = ["card", "line", "bubble", "chips"] as const;
type ReceiptVariant = (typeof RECEIPT_VARIANTS)[number];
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
  const variant = useCompareVariant("qa", RECEIPT_VARIANTS, "card");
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
  if (!interaction && variant !== "card")
    return (
      <AnsweredReceipt
        variant={variant}
        asked={asked}
        answerOf={answerOf}
        calls={calls}
        title={title}
        anchor={calls[0]?.id ?? "question-receipt"}
      />
    );
  const heading = (
    <span className="flex items-center gap-2 text-sm font-medium">
      <MessageCircleQuestion className="text-muted-foreground size-4 shrink-0" aria-hidden />
      <span>{title}</span>
    </span>
  );
  return (
    <div
      ref={root}
      data-chat-question
      data-chat-anchor={calls[0]?.id ?? interaction?.id ?? "question-receipt"}
      data-question-pending={!!interaction || undefined}
      className="border-border bg-card my-3 w-full min-w-0 rounded-2xl border"
    >
      {interaction ? (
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
        </>
      ) : (
        <NativeDisclosure className="group/question">
          <summary
            data-plain
            className="focus-visible:outline-ring cursor-pointer list-none rounded-2xl px-4 py-3 [&::-webkit-details-marker]:hidden"
          >
            <span className="flex items-center justify-between gap-3">
              {heading}
              <ChevronDown
                className="text-muted-foreground size-4 shrink-0 transition-transform group-open/question:rotate-180 motion-reduce:transition-none"
                aria-hidden
              />
            </span>
            <span className="mt-2 grid min-w-0 gap-1 pl-6 text-sm">
              {asked.slice(0, 2).map((item, index) => (
                <span key={index} className="line-clamp-1 break-words">
                  <span className="text-muted-foreground">{item.header || item.question}: </span>
                  {item.answer === null
                    ? tools("notAnsweredYet")
                    : item.answer.length === 0
                      ? ui("skipped")
                      : item.answer.join(", ")}
                </span>
              ))}
            </span>
          </summary>
          <div className="border-border/60 border-t px-4 py-3">
            <AskedResult asked={asked} />
          </div>
        </NativeDisclosure>
      )}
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
    </div>
  );
}

/**
 * An answered round, lighter than the card: the answers are the person's own
 * words, so they read as a line of the chat rather than a form left behind.
 * `line` is one quiet line; `bubble` the question asked and the answer given in
 * the reader's own bubble; `chips` the answers as small tags. Each opens to the
 * full questions and, under them, the tool's details.
 */
function AnsweredReceipt({
  variant,
  asked,
  answerOf,
  calls,
  title,
  anchor,
}: {
  variant: Exclude<ReceiptVariant, "card">;
  asked: AskedQuestion[];
  answerOf: (item: AskedQuestion) => string;
  calls: ToolCall[];
  title: string;
  anchor: string;
}) {
  const t = useTranslations("chat.questions");
  const details = (
    <div className="mt-2 space-y-2 pl-6">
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
  );
  const chevron = (
    <ChevronDown
      className="text-muted-foreground size-3.5 shrink-0 opacity-0 transition group-open/receipt:rotate-180 group-open/receipt:opacity-100 group-hover/receipt:opacity-100 motion-reduce:transition-none"
      aria-hidden
    />
  );
  return (
    <div
      data-chat-question
      data-chat-anchor={anchor}
      data-qa-variant={variant}
      className="my-2 w-full min-w-0"
    >
      <NativeDisclosure className="group/receipt">
        <summary
          data-plain
          aria-label={title}
          className="focus-visible:outline-ring cursor-pointer list-none rounded-lg [&::-webkit-details-marker]:hidden"
        >
          {variant === "line" && (
            <span className="text-muted-foreground flex min-w-0 items-center gap-2 text-sm">
              <MessageCircleQuestion className="size-4 shrink-0" aria-hidden />
              <span className="min-w-0 truncate">
                {asked.map((item, index) => (
                  <span key={index}>
                    {index > 0 && " · "}
                    {item.header || item.question}{" "}
                    <span className="text-foreground">{answerOf(item)}</span>
                  </span>
                ))}
              </span>
              {chevron}
            </span>
          )}
          {variant === "bubble" && (
            <span className="grid gap-1.5">
              {asked.map((item, index) => (
                <span key={index} className="grid gap-1">
                  <span className="text-muted-foreground flex items-center gap-2 text-sm">
                    <MessageCircleQuestion className="size-4 shrink-0" aria-hidden />
                    <span className="min-w-0 truncate">{item.question || item.header}</span>
                    {index === 0 && chevron}
                  </span>
                  <span className="flex justify-end">
                    <span className="chat-bubble chat-bubble-self max-w-[85%] px-3.5 py-1.5 text-sm">
                      {answerOf(item)}
                    </span>
                  </span>
                </span>
              ))}
            </span>
          )}
          {variant === "chips" && (
            <span className="flex flex-wrap items-center gap-1.5">
              <MessageCircleQuestion
                className="text-muted-foreground size-4 shrink-0"
                aria-hidden
              />
              {asked.map((item, index) => (
                <span
                  key={index}
                  className="bg-foreground/[0.05] inline-flex max-w-full min-w-0 items-center gap-1 rounded-full px-2.5 py-0.5 text-xs"
                >
                  <span className="text-muted-foreground truncate">
                    {item.header || item.question}
                  </span>
                  <CornerDownRight className="text-muted-foreground size-3 shrink-0" aria-hidden />
                  <span className="truncate font-medium">{answerOf(item)}</span>
                </span>
              ))}
              {chevron}
            </span>
          )}
        </summary>
        {details}
      </NativeDisclosure>
    </div>
  );
}
