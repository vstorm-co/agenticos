"use client";

import { useFormatter, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { Button } from "@/components/ui/button";
import type { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import type { WaitingChatQuestion } from "@/lib/chat-questions-api";
import { ROUTES } from "@/lib/constants";

import { EntryLink, InboxEntry, useEntry } from "./inbox-entry";

export function QuestionsWaiting({
  questions,
}: {
  questions: ReturnType<typeof useWaitingChatQuestions>;
}) {
  const t = useTranslations("inbox.questions");
  const rows = new Map(questions.items.map((item) => [item.run_id, item]));
  return (
    <section aria-labelledby="inbox-questions">
      <h2 id="inbox-questions" data-tour="inbox-questions" className="sr-only">
        {t("title")}
      </h2>
      {questions.error && (
        <div className="flex flex-wrap items-center gap-2 pb-3 text-sm max-sm:px-3">
          <span>{t("failed")}</span>
          <Button
            variant="outline"
            size="sm"
            className="touch:min-h-11"
            onClick={() => void questions.refetch()}
          >
            {t("retry")}
          </Button>
        </div>
      )}
      <ul>
        {Array.from(rows.values(), (question) => (
          <QuestionEntry key={question.run_id} question={question} />
        ))}
      </ul>
      {questions.hasNextPage && (
        <div className="pb-3 max-sm:px-3">
          <Button
            variant="outline"
            size="sm"
            className="touch:min-h-11"
            disabled={questions.isFetching}
            onClick={() => void questions.fetchNextPage()}
          >
            {t("loadMore")}
          </Button>
        </div>
      )}
    </section>
  );
}

/** Answered in its chat, so the whole row leads there. */
function QuestionEntry({ question }: { question: WaitingChatQuestion }) {
  const t = useTranslations("inbox.questions");
  const card = useTranslations("inbox.card");
  const format = useFormatter();
  const title = question.conversation_title ?? t("untitled");
  return (
    <InboxEntry
      mark={<AgentFace agentId={question.agent_id} className="size-9" />}
      title={title}
      source={t("source", {
        agent: question.agent_name,
        expiry: format.dateTime(new Date(question.expires_at), {
          dateStyle: "medium",
          timeStyle: "short",
        }),
      })}
      fact={card("agentWaits")}
      entry={useEntry(question.run_id)}
      actions={
        <Button asChild size="sm">
          <EntryLink
            href={`${ROUTES.CHAT}?${new URLSearchParams({
              id: question.conversation_id,
              question: `${question.conversation_id}:${question.run_id}`,
            })}`}
            aria-label={t("open", { conversation: title, agent: question.agent_name })}
          >
            {t("answer")}
          </EntryLink>
        </Button>
      }
    />
  );
}
