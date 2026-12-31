"use client";

import { useState } from "react";
import { Check, Pencil, Plus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { AgentFace } from "@/components/dashboard/agent-face";
import { MarkdownContent } from "@/components/chat/markdown-content";
import { ErrorState } from "@/components/states";
import { Button, Skeleton } from "@/components/ui";
import { SidePanel } from "@/components/ui/side-panel";
import { useAddToDataset } from "@/hooks/use-datasets";
import { useCaseSourceChats, useCaseSourceTurns } from "@/hooks/use-case-sources";
import { getErrorMessage } from "@/lib/api-error";
import { cn, formatDate } from "@/lib/utils";
import type { Conversation, ConversationMessage } from "@/types/conversation";
import { HistoryChoice } from "./history-choice";

/** What a question taken from a conversation starts the form with, to be corrected there. */
export interface TakenQuestion {
  input: string;
  counter_example: string;
}

/** The reader's own chats, each a place to take a question from. */
export function ConversationPicker({
  picked,
  onPick,
  onScratch,
}: {
  picked: Conversation | null;
  onPick: (conversation: Conversation) => void;
  /** Back to an empty form, where one is not already open. */
  onScratch?: () => void;
}) {
  const t = useTranslations("datasets");
  const locale = useLocale();
  const { chats, isLoading } = useCaseSourceChats();
  return (
    <section
      aria-label={t("fromConversations")}
      className="flex min-h-0 flex-1 flex-col gap-2 md:overflow-y-auto"
    >
      <h3 className="px-3 pt-1 text-sm font-medium">{t("fromConversations")}</h3>
      {isLoading ? (
        <div className="space-y-0.5" aria-busy>
          {Array.from({ length: 5 }, (_, index) => (
            <div key={index} className="flex min-h-14 flex-col justify-center gap-2 px-3">
              <Skeleton className={cn("h-4", index % 2 ? "w-2/5" : "w-3/5")} />
              <Skeleton className="h-3 w-20" />
            </div>
          ))}
        </div>
      ) : chats.length === 0 ? (
        <p className="text-muted-foreground px-3 text-sm">{t("noConversations")}</p>
      ) : (
        <ul className="space-y-0.5">
          {chats.map((chat) => (
            <li key={chat.id}>
              <button
                type="button"
                aria-pressed={chat.id === picked?.id}
                onClick={() => onPick(chat)}
                className={cn(
                  "hover:bg-foreground/5 focus-visible:ring-ring flex min-h-14 w-full flex-col justify-center rounded-xl px-3 py-2 text-start transition-colors outline-none focus-visible:ring-2",
                  chat.id === picked?.id && "bg-foreground/[0.07] hover:bg-foreground/[0.07]",
                )}
              >
                <span className="w-full truncate text-sm font-medium">
                  {chat.title || t("untitledConversation")}
                </span>
                <span className="text-muted-foreground text-xs">
                  {formatDate(chat.updated_at ?? chat.created_at, locale)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {onScratch && (
        <Button
          variant="outline"
          className="text-muted-foreground min-h-12 shrink-0 rounded-xl border-dashed"
          onClick={onScratch}
        >
          <Plus className="size-4" aria-hidden />
          {t("writeFromScratch")}
        </Button>
      )}
    </section>
  );
}

/** One chat, read to choose the question worth asking again and say how it was answered. */
export function ConversationQuestion({
  conversation,
  datasetId,
  datasetName,
  className,
  onClose,
  onKept,
  onCorrect,
}: {
  conversation: Conversation;
  datasetId: string;
  datasetName: string;
  className?: string;
  onClose: () => void;
  /** The question and its answer are in the dataset. */
  onKept: () => void;
  /** The answer was wrong: write what it should have been. */
  onCorrect: (taken: TakenQuestion) => void;
}) {
  const t = useTranslations("datasets");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const { turns, isLoading, error, refetch } = useCaseSourceTurns(conversation.id);
  const add = useAddToDataset();
  const [chosen, setChosen] = useState<string | null>(null);
  const [withHistory, setWithHistory] = useState(false);
  const at = turns.findIndex((turn) => turn.id === chosen);
  const question = turns[at];
  const answer = answerTo(turns, at);

  async function keep(message: ConversationMessage) {
    try {
      await add.mutateAsync({
        datasetId,
        messageId: message.id,
        answerAs: "reference_answer",
        withHistory,
      });
      toast.success(t("addedTo", { name: datasetName }));
      onKept();
    } catch (failure) {
      toast.error(getErrorMessage(failure, tErrors));
    }
  }

  return (
    <SidePanel
      title={conversation.title || t("untitledConversation")}
      subtitle={t("chooseQuestion")}
      onClose={onClose}
      className={className}
      footer={
        question &&
        answer && (
          <>
            <Button
              variant="ghost"
              size="sm"
              className="ms-auto"
              disabled={add.isPending}
              onClick={() =>
                onCorrect({ input: question.content, counter_example: answer.content })
              }
            >
              <Pencil className="size-3.5" aria-hidden />
              {t("correctIt")}
            </Button>
            <Button size="sm" loading={add.isPending} onClick={() => void keep(answer)}>
              <Check className="size-4" aria-hidden />
              {t("keepAnswer")}
            </Button>
          </>
        )
      }
    >
      {isLoading ? (
        <div className="space-y-5" aria-busy>
          <Skeleton className="ms-auto h-11 w-3/5 rounded-2xl" />
          <Skeleton className="h-20 w-4/5 rounded-2xl" />
          <Skeleton className="ms-auto h-11 w-2/5 rounded-2xl" />
        </div>
      ) : error ? (
        <ErrorState
          description={getErrorMessage(error, tErrors)}
          cta={{ label: tc("retry"), onClick: () => void refetch() }}
        />
      ) : (
        <ol className="space-y-5">
          {turns.map((turn, index) =>
            turn.role === "user" ? (
              <li key={turn.id} className="flex flex-col items-end">
                <button
                  type="button"
                  aria-pressed={turn.id === chosen}
                  disabled={answerTo(turns, index) === undefined}
                  onClick={() => {
                    setChosen(turn.id);
                    setWithHistory(false);
                  }}
                  className={cn(
                    "bg-foreground/[0.07] hover:bg-foreground/[0.12] focus-visible:ring-ring max-w-[92%] rounded-2xl rounded-ee-md px-4 py-3 text-start text-sm wrap-anywhere whitespace-pre-wrap transition-[background-color,box-shadow] outline-none focus-visible:ring-2 disabled:opacity-60",
                    turn.id === chosen && "ring-foreground ring-2",
                  )}
                >
                  {turn.content}
                </button>
                {turn.id === chosen && index > 0 && (
                  <div className="fade-in animate-in mt-3 w-full max-w-sm duration-200">
                    <HistoryChoice
                      idPrefix="from-conversation"
                      withHistory={withHistory}
                      onChange={setWithHistory}
                      asked={{ question: turn.content, earlier: true }}
                    />
                  </div>
                )}
              </li>
            ) : (
              <li key={turn.id} className="flex min-w-0 items-start gap-3">
                <AgentFace
                  agentId={turn.agent_id ?? conversation.agents?.[0]?.id ?? ""}
                  className="mt-0.5 size-6 shrink-0"
                />
                <div className="prose-sm min-w-0 flex-1 text-sm leading-relaxed wrap-anywhere">
                  <MarkdownContent content={turn.content} inertImages />
                </div>
              </li>
            ),
          )}
        </ol>
      )}
    </SidePanel>
  );
}

/** The answer a question got: the last thing said before the next question. */
function answerTo(turns: readonly ConversationMessage[], at: number) {
  if (at < 0) return undefined;
  const rest = turns.slice(at + 1);
  const next = rest.findIndex((turn) => turn.role === "user");
  return rest.slice(0, next < 0 ? undefined : next).at(-1);
}
