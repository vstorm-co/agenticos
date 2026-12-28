"use client";

import Link from "next/link";
import { MessageCircleQuestionMark } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import type { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { ROUTES } from "@/lib/constants";
import styles from "./inbox-row.module.css";

export function QuestionsWaiting({
  questions,
}: {
  questions: ReturnType<typeof useWaitingChatQuestions>;
}) {
  const t = useTranslations("inbox.questions");
  const format = useFormatter();
  const rows = new Map(questions.items.map((item) => [item.run_id, item]));
  return (
    <section aria-labelledby="inbox-questions" className="border-b last:border-b-0">
      <h2
        id="inbox-questions"
        data-tour="inbox-questions"
        className="text-muted-foreground pt-4 pb-2 text-xs font-medium max-sm:px-3"
      >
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
      <ul className="list-rows pb-2">
        {Array.from(rows.values(), (question) => (
          <li key={question.run_id}>
            <Link
              href={`${ROUTES.CHAT}?${new URLSearchParams({
                id: question.conversation_id,
                question: `${question.conversation_id}:${question.run_id}`,
              })}`}
              aria-label={t("open", {
                conversation: question.conversation_title ?? t("untitled"),
                agent: question.agent_name,
              })}
              className={`${styles.row} list-row focus-visible:bg-muted/40 outline-offset-[-2px]`}
            >
              <span
                className={`${styles.mark} bg-muted/50 flex shrink-0 items-center justify-center rounded-lg`}
              >
                <MessageCircleQuestionMark className="text-muted-foreground size-4" aria-hidden />
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className={styles.title}>{question.conversation_title ?? t("untitled")}</span>
                <span className={styles.metadata}>
                  {t("source", {
                    agent: question.agent_name,
                    expiry: format.dateTime(new Date(question.expires_at), {
                      dateStyle: "medium",
                      timeStyle: "short",
                    }),
                  })}
                </span>
              </span>
            </Link>
          </li>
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
