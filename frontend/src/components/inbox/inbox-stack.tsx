"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { MessageCircleQuestionMark, Workflow } from "lucide-react";

import { AgentFace } from "@/components/dashboard/agent-face";
import { RequestSubject, useRequestWords } from "@/components/chat/tool-approval-dialog";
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
import { useDecideApproval } from "@/hooks/use-runs";
import { useDecideWorkflowApproval } from "@/hooks/use-workflow-approvals";
import { requestOf } from "@/lib/approval-card";
import { ROUTES } from "@/lib/constants";
import type { WaitingChatQuestion } from "@/lib/chat-questions-api";
import type { Suggestion } from "@/lib/suggestions-api";
import { timeAgo } from "@/lib/utils";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { ToolApproval } from "@/types/runs";
import styles from "./inbox-stack.module.css";

export interface StackedInbox {
  questions: WaitingChatQuestion[];
  /** Where each question a workflow asks is answered. */
  workflowQuestions: { id: string; title: string; source: string; href: string }[];
  steps: WorkflowApprovalRead[];
  tools: ToolApproval[];
  suggestions: Suggestion[];
  setup: SetupStep[];
}

/**
 * The Inbox on a phone: one thing at a time, decided with a thumb.
 *
 * What a run is stopped on leads, then what cannot wait, then the rest. "Later"
 * only moves a card to the back of the stack; nothing is answered until a button
 * that says so is pressed.
 */
export function InboxStack({ inbox, total }: { inbox: StackedInbox; total: number }) {
  const t = useTranslations("inbox.stack");
  const [later, setLater] = useState<string[]>([]);
  const cards = cardsOf(inbox);
  const order = [
    ...cards.filter((card) => !later.includes(card.key)),
    ...later.flatMap((key) => cards.filter((card) => card.key === key)),
  ];
  const [top] = order;
  if (!top) return null;
  // Counted over what is loaded, so going round the stack comes back to 1.
  const position = later.filter((key) => cards.some((card) => card.key === key)).length + 1;
  const shown = Math.min(position, cards.length);
  const putOff =
    cards.length > 1
      ? () =>
          setLater((keys) =>
            position >= cards.length ? [] : [...keys.filter((key) => key !== top.key), top.key],
          )
      : undefined;
  return (
    <div className={styles.root}>
      <div className={styles.progress}>
        <span
          role="progressbar"
          aria-label={t("position", { index: shown, total })}
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={shown}
          className={styles.bar}
        >
          <span style={{ inlineSize: `${(100 * shown) / total}%` }} />
        </span>
        <span aria-hidden className="text-muted-foreground text-sm tabular-nums">
          {t("of", { index: shown, total })}
        </span>
      </div>
      <div className={styles.stack} data-behind={Math.min(order.length - 1, 2)}>
        <div key={top.key} className={styles.card}>
          {top.render(putOff)}
        </div>
      </div>
    </div>
  );
}

interface Card {
  key: string;
  render: (later: (() => void) | undefined) => ReactNode;
}

function cardsOf(inbox: StackedInbox): Card[] {
  return [
    ...inbox.questions.map((question) => ({
      key: `question-${question.run_id}`,
      render: (later?: () => void) => <QuestionCard question={question} later={later} />,
    })),
    ...inbox.workflowQuestions.map((question) => ({
      key: `workflow-question-${question.id}`,
      render: (later?: () => void) => <WorkflowQuestionCard question={question} later={later} />,
    })),
    ...inbox.steps.map((step) => ({
      key: `step-${step.id}`,
      render: (later?: () => void) => <StepCard step={step} later={later} />,
    })),
    ...inbox.tools.map((approval) => ({
      key: `tool-${approval.id}`,
      render: (later?: () => void) => <ToolCard approval={approval} later={later} />,
    })),
    ...urgentFirst(inbox.suggestions).map((suggestion) => ({
      key: `suggestion-${suggestion.id}`,
      render: (later?: () => void) => <SuggestionCard suggestion={suggestion} later={later} />,
    })),
    ...inbox.setup.map((step) => ({
      key: `setup-${step.id}`,
      render: () => <SetupCard step={step} />,
    })),
  ];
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

function Later({ onClick }: { onClick: (() => void) | undefined }) {
  const t = useTranslations("inbox.stack");
  if (!onClick) return null;
  return (
    <Button variant="secondary" size="lg" onClick={onClick}>
      {t("later")}
    </Button>
  );
}

function QuestionCard({
  question,
  later,
}: {
  question: WaitingChatQuestion;
  later: (() => void) | undefined;
}) {
  const t = useTranslations("inbox.stack");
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
      <div className={styles.others}>
        <Later onClick={later} />
      </div>
    </>
  );
}

function WorkflowQuestionCard({
  question,
  later,
}: {
  question: StackedInbox["workflowQuestions"][number];
  later: (() => void) | undefined;
}) {
  const t = useTranslations("inbox.stack");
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
      <div className={styles.others}>
        <Later onClick={later} />
      </div>
    </>
  );
}

/** A workflow's step keeps its own controls: it may offer choices, or text to edit first. */
function StepCard({
  step,
  later,
}: {
  step: WorkflowApprovalRead;
  later: (() => void) | undefined;
}) {
  const decide = useDecideWorkflowApproval();
  return (
    <>
      <StepApprovalRow
        className={styles.step}
        approval={step}
        deciding={decide.isPending}
        onDecide={(approved, final, choice, note) =>
          decide.mutate({ id: step.id, approved, final, choice, note })
        }
      />
      <div className={styles.others}>
        <Later onClick={later} />
      </div>
    </>
  );
}

function ToolCard({
  approval,
  later,
}: {
  approval: ToolApproval;
  later: (() => void) | undefined;
}) {
  const runs = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const decide = useDecideApproval();
  const request = requestOf(approval);
  const words = useRequestWords(request);
  const hidden = Boolean(approval.always_asks && approval.content_hidden);
  const mayApprove = approval.may_approve ?? !hidden;
  const actor = approval.subagent_name ?? approval.agent_name ?? runs("anAgent");
  const answer = (approved: boolean) => decide.mutate({ id: approval.id, approved });
  return (
    <>
      <Head
        mark={<AgentFace agentId={approval.agent_id} className="size-9 shrink-0" />}
        from={
          approval.created_at ? `${actor}, ${timeAgo(approval.created_at, tTime, locale)}` : actor
        }
      />
      {words.ask && <h2 className={styles.title}>{words.ask}</h2>}
      {approval.content_hidden && (
        <p className="text-muted-foreground text-sm">{runs("contentHidden")}</p>
      )}
      <div className={styles.subject}>
        <RequestSubject action={request} />
      </div>
      {!mayApprove && (
        <p className="text-muted-foreground text-sm">
          {runs(hidden ? "approveNeedsTheRun" : "approveNeedsItsPerson")}
        </p>
      )}
      {mayApprove && (
        <Button
          size="lg"
          className={styles.primary}
          disabled={decide.isPending}
          onClick={() => answer(true)}
        >
          {words.approve}
        </Button>
      )}
      <div className={styles.others}>
        <Button
          variant="secondary"
          size="lg"
          disabled={decide.isPending}
          onClick={() => answer(false)}
        >
          {words.reject}
        </Button>
        <Later onClick={later} />
      </div>
    </>
  );
}

function SuggestionCard({
  suggestion,
  later,
}: {
  suggestion: Suggestion;
  later: (() => void) | undefined;
}) {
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
      <Button size="lg" className={styles.primary} onClick={() => void take(suggestion)}>
        {words(`take.${suggestion.kind}`)}
      </Button>
      <div className={styles.others}>
        <Button asChild variant="secondary" size="lg">
          <Link href={suggestionChatUrl(suggestion.id)}>{t("stack.discuss")}</Link>
        </Button>
        {later ? (
          <Later onClick={later} />
        ) : (
          <Button variant="secondary" size="lg" onClick={() => void notNow(suggestion)}>
            {words("notNow")}
          </Button>
        )}
      </div>
      {later && (
        <button
          type="button"
          className="text-muted-foreground mx-auto min-h-11 px-4 text-sm"
          onClick={() => void notNow(suggestion)}
        >
          {t("stack.dismiss")}
        </button>
      )}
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
      <SetupAction step={step} size="lg" className={styles.primary} />
      <div className={styles.others}>
        <Button variant="secondary" size="lg" onClick={step.later}>
          {later}
        </Button>
      </div>
    </>
  );
}
