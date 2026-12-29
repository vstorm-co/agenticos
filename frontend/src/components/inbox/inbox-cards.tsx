"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Clock, MessageCircleQuestionMark, Workflow } from "lucide-react";

import { AgentFace } from "@/components/dashboard/agent-face";
import { RequestSubject, useRequestWords } from "@/components/chat/tool-approval-dialog";
import { quoteOf, RequestQuote } from "@/components/runs/request-quote";
import { HeldRow, UndoAnswer, useHeldAnswer } from "@/components/runs/held-answer";
import { StepApprovalRow } from "@/components/runs/workflow-approvals-card";
import { SuggestionPriority } from "@/components/chat/suggestion-priority";
import {
  SuggestionMark,
  urgentFirst,
  useSuggestionActions,
  useSuggestionSource,
} from "@/components/chat/suggestion-actions";
import { SetupAction, useSetupLaterLabel, type SetupStep } from "@/components/inbox/setup-steps";
import { suggestionChatUrl } from "@/components/inbox/suggestion-rows";
import { Button } from "@/components/ui";
import { SwipeToDecide } from "@/components/ui/swipe-to-decide";
import { useDecideApproval } from "@/hooks/use-runs";
import { useDecideWorkflowApproval } from "@/hooks/use-workflow-approvals";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { isSmallApproval, requestOf } from "@/lib/approval-card";
import { ROUTES } from "@/lib/constants";
import type { WaitingChatQuestion } from "@/lib/chat-questions-api";
import type { Suggestion } from "@/lib/suggestions-api";
import { cn, timeAgo } from "@/lib/utils";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { ToolApproval } from "@/types/runs";
import styles from "./inbox-cards.module.css";

export interface InboxQueues {
  questions: WaitingChatQuestion[];
  /** Where each question a workflow asks is answered. */
  workflowQuestions: { id: string; title: string; source: string; href: string }[];
  steps: WorkflowApprovalRead[];
  tools: ToolApproval[];
  suggestions: Suggestion[];
  setup: SetupStep[];
}

/**
 * The Inbox on a phone: a card for each thing that waits, answered with a thumb.
 *
 * What a run is stopped on leads, then what cannot wait, then the rest.
 */
export function InboxCards({
  inbox,
  limit,
  grid = false,
}: {
  inbox: InboxQueues;
  /** Only the first few, where another page leads to the rest. */
  limit?: number;
  /** Side by side where there is room: the Overview's row of decisions. */
  grid?: boolean;
}) {
  const t = useTranslations("inbox");
  const cards = [
    ...inbox.questions.map((question) => (
      <li key={`question-${question.run_id}`}>
        <QuestionCard question={question} />
      </li>
    )),
    ...inbox.workflowQuestions.map((question) => (
      <li key={`workflow-question-${question.id}`}>
        <WorkflowQuestionCard question={question} />
      </li>
    )),
    ...inbox.steps.map((step) => (
      <li key={`step-${step.id}`}>
        <StepCard step={step} />
      </li>
    )),
    ...inbox.tools.map((approval) => (
      <li key={`tool-${approval.id}`}>
        <ToolCard approval={approval} />
      </li>
    )),
    ...urgentFirst(inbox.suggestions).map((suggestion) => (
      <li key={`suggestion-${suggestion.id}`}>
        <SuggestionCard suggestion={suggestion} />
      </li>
    )),
    ...inbox.setup.map((step) => (
      <li key={`setup-${step.id}`}>
        <SetupCard step={step} />
      </li>
    )),
  ];
  return (
    <ul aria-label={t("title")} className={cn(styles.cards, grid && styles.grid)}>
      {cards.slice(0, limit)}
    </ul>
  );
}

function Head({ mark, from, badge }: { mark: ReactNode; from: string; badge?: ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      {mark}
      <span className="text-muted-foreground min-w-0 flex-1 truncate text-sm">{from}</span>
      {badge}
    </div>
  );
}

function QuestionCard({ question }: { question: WaitingChatQuestion }) {
  const t = useTranslations("inbox.card");
  const words = useTranslations("inbox.questions");
  return (
    <>
      <Head
        mark={
          <span className={styles.mark}>
            <MessageCircleQuestionMark aria-hidden />
          </span>
        }
        from={question.agent_name}
      />
      <h2 className={styles.title}>{question.conversation_title ?? words("untitled")}</h2>
      <p className="text-warning-ink text-sm">{t("agentWaits")}</p>
      <Button asChild size="lg" className={styles.primary}>
        <Link
          href={`${ROUTES.CHAT}?${new URLSearchParams({
            id: question.conversation_id,
            question: `${question.conversation_id}:${question.run_id}`,
          })}`}
        >
          {t("answer")}
        </Link>
      </Button>
    </>
  );
}

function WorkflowQuestionCard({
  question,
}: {
  question: InboxQueues["workflowQuestions"][number];
}) {
  const t = useTranslations("inbox.card");
  return (
    <>
      <Head
        mark={
          <span className={styles.mark}>
            <Workflow aria-hidden />
          </span>
        }
        from={question.source}
      />
      <h2 className={styles.title}>{question.title}</h2>
      <p className="text-warning-ink text-sm">{t("workflowWaits")}</p>
      <Button asChild size="lg" className={styles.primary}>
        <Link href={question.href} prefetch={false}>
          {t("answer")}
        </Link>
      </Button>
    </>
  );
}

/** A workflow's step keeps its own controls: it may offer choices, or text to edit first. */
function StepCard({ step }: { step: WorkflowApprovalRead }) {
  const decide = useDecideWorkflowApproval();
  return (
    <StepApprovalRow
      className={cn("min-h-full rounded-none border-0 p-4", styles.step)}
      frameClassName={styles.swipe}
      approval={step}
      deciding={decide.isPending}
      onDecide={(approved, final, choice, note) =>
        decide.mutate({ id: step.id, approved, final, choice, note })
      }
    />
  );
}

function ToolCard({ approval }: { approval: ToolApproval }) {
  const runs = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const decide = useDecideApproval();
  const request = requestOf(approval);
  const words = useRequestWords(request);
  // A small call asks in its own line, a cell with its old and new value.
  const small = isSmallApproval([request]);
  const hidden = Boolean(approval.always_asks && approval.content_hidden);
  const mayApprove = approval.may_approve ?? !hidden;
  const actor = approval.subagent_name ?? approval.agent_name ?? runs("anAgent");
  const [whole, setWhole] = useState(false);
  const quote = quoteOf(approval);
  const phrase = useActionPhrase();
  const answer = useHeldAnswer(decide.isPending);
  const give = (approved: boolean) =>
    answer.hold(approved, () => decide.mutate({ id: approval.id, approved }));
  return (
    <HeldRow answer={answer}>
      <SwipeToDecide
        onApprove={() => give(true)}
        onReject={() => give(false)}
        approveLabel={words.approve}
        rejectLabel={words.reject}
        disabled={decide.isPending || answer.held !== null}
        rejectOnly={!mayApprove}
        className={styles.held}
        frameClassName={styles.swipe}
      >
        <Head
          mark={<AgentFace agentId={approval.agent_id} className="size-9 shrink-0" />}
          from={
            approval.created_at ? `${actor}, ${timeAgo(approval.created_at, tTime, locale)}` : actor
          }
        />
        {(words.ask !== null || !small) && (
          <h2 className={styles.title}>{words.ask ?? phrase(approval.tool_id)}</h2>
        )}
        {approval.content_hidden && (
          <p className="text-muted-foreground text-sm">{runs("contentHidden")}</p>
        )}
        {quote !== null && !whole ? (
          <RequestQuote text={quote} onOpen={() => setWhole(true)} className={styles.quote} />
        ) : (
          <RequestSubject action={request} titled />
        )}
        {!mayApprove && (
          <p className="text-muted-foreground text-sm">
            {runs(hidden ? "approveNeedsTheRun" : "approveNeedsItsPerson")}
          </p>
        )}
        <div className={styles.answers}>
          {answer.held !== null ? (
            <UndoAnswer answer={answer} />
          ) : (
            <>
              {mayApprove && (
                <Button size="lg" disabled={decide.isPending} onClick={() => give(true)}>
                  {words.approve}
                </Button>
              )}
              <Button
                variant="secondary"
                size="lg"
                disabled={decide.isPending}
                onClick={() => give(false)}
              >
                {words.reject}
              </Button>
            </>
          )}
        </div>
      </SwipeToDecide>
    </HeldRow>
  );
}

function SuggestionCard({ suggestion }: { suggestion: Suggestion }) {
  const t = useTranslations("inbox");
  const words = useTranslations("chat.suggestions");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { sourceOf } = useSuggestionSource();
  const { take, notNow, dialog } = useSuggestionActions(null);
  const source = sourceOf(suggestion)?.name ?? t(`source.${suggestion.kind}`);
  return (
    <>
      <Head
        mark={<SuggestionMark suggestion={suggestion} className="size-9" />}
        from={`${source}, ${timeAgo(suggestion.created_at, tTime, locale)}`}
        badge={suggestion.urgent && <SuggestionPriority />}
      />
      <h2 className={styles.title}>{suggestion.title}</h2>
      {suggestion.detail && <p className={styles.detail}>{suggestion.detail}</p>}
      <div className={styles.answers}>
        <Button asChild size="lg">
          <Link href={suggestionChatUrl(suggestion.id)}>{t("card.discuss")}</Link>
        </Button>
        <Button variant="secondary" size="lg" onClick={() => void take(suggestion)}>
          {words(`take.${suggestion.kind}`)}
        </Button>
        <Button
          variant="ghost"
          size="icon"
          title={words("notNow")}
          aria-label={words("notNow")}
          onClick={() => void notNow(suggestion)}
        >
          <Clock aria-hidden />
        </Button>
      </div>
      {dialog}
    </>
  );
}

/** Putting a setup step off is its own "later": it comes back after the reminder interval. */
function SetupCard({ step }: { step: SetupStep }) {
  const t = useTranslations("inbox.setup");
  const later = useSetupLaterLabel();
  return (
    <>
      <Head
        mark={
          <span className={styles.mark}>
            <step.icon aria-hidden />
          </span>
        }
        from={t("label")}
      />
      <h2 className={styles.title}>{step.title}</h2>
      <div className={styles.answers}>
        <SetupAction step={step} size="lg" />
        <Button variant="secondary" size="lg" onClick={step.later}>
          {later}
        </Button>
      </div>
    </>
  );
}
