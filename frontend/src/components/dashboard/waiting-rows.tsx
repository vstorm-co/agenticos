"use client";

import Link from "next/link";
import { Clock, MessageCircleQuestionMark, Workflow } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";

import {
  SuggestionMark,
  urgentFirst,
  useSuggestionActions,
} from "@/components/chat/suggestion-actions";
import { callArgs } from "@/components/chat/small-approval";
import { fieldLabel } from "@/components/chat/tool-results/readable";
import { RequestSubject, useRequestWords } from "@/components/chat/tool-approval-dialog";
import { suggestionChatUrl } from "@/components/inbox/suggestion-rows";
import { HeldRow, UndoAnswer, useHeldAnswer } from "@/components/runs/held-answer";
import { quoteOf, RequestQuote } from "@/components/runs/request-quote";
import { StepApprovalRow } from "@/components/runs/workflow-approvals-card";
import { Button } from "@/components/ui";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { useDecideApproval } from "@/hooks/use-runs";
import { useDecideWorkflowApproval } from "@/hooks/use-workflow-approvals";
import { approvalKind, requestOf } from "@/lib/approval-card";
import { spokenArgs } from "@/lib/approval-view";
import { ROUTES } from "@/lib/constants";
import type { WaitingChatQuestion } from "@/lib/chat-questions-api";
import type { Suggestion } from "@/lib/suggestions-api";
import { timeAgo } from "@/lib/utils";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { ActionRequest } from "@/types";
import type { ToolApproval } from "@/types/runs";
import { AgentFace } from "./agent-face";
import { Tile } from "./primitives/status-list";

const OPAQUE = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;

export interface InboxQueues {
  questions: WaitingChatQuestion[];
  /** Where each question a workflow asks is answered. */
  workflowQuestions: { id: string; title: string; source: string; href: string }[];
  steps: WorkflowApprovalRead[];
  tools: ToolApproval[];
  suggestions: Suggestion[];
}

/**
 * A call's arguments as one line, each with its name, or null when a line would
 * leave something out: a reason, a nested or long value, an id nobody can read.
 */
function callLine(request: ActionRequest): string | null {
  const args = request.args ?? {};
  const spoken = Object.entries(spokenArgs(callArgs(request)));
  if (args.reason || spoken.length === 0 || spoken.length > 4) return null;
  const plain = spoken.every(
    ([, value]) =>
      ["string", "number", "boolean"].includes(typeof value) &&
      String(value).length < 80 &&
      !String(value).includes("\n") &&
      !OPAQUE.test(String(value)),
  );
  return plain
    ? spoken.map(([name, value]) => `${fieldLabel(name)}: ${String(value)}`).join(", ")
    : null;
}

/** What waits for the person, one line a thing, answered where it stands. */
export function WaitingRows({ inbox, limit }: { inbox: InboxQueues; limit: number }) {
  const t = useTranslations("inbox");
  const words = useTranslations("inbox.questions");
  const card = useTranslations("inbox.card");
  const rows = [
    ...inbox.questions.map((question) => (
      <li key={`question-${question.run_id}`}>
        <Row
          mark={
            <Tile>
              <MessageCircleQuestionMark aria-hidden />
            </Tile>
          }
          title={question.conversation_title ?? words("untitled")}
          sub={question.agent_name}
        >
          <Button asChild size="sm">
            <Link
              href={`${ROUTES.CHAT}?${new URLSearchParams({
                id: question.conversation_id,
                question: `${question.conversation_id}:${question.run_id}`,
              })}`}
            >
              {card("answer")}
            </Link>
          </Button>
        </Row>
      </li>
    )),
    ...inbox.workflowQuestions.map((question) => (
      <li key={`workflow-question-${question.id}`}>
        <Row
          mark={
            <Tile>
              <Workflow aria-hidden />
            </Tile>
          }
          title={question.title}
          sub={question.source}
        >
          <Button asChild size="sm">
            <Link href={question.href} prefetch={false}>
              {card("answer")}
            </Link>
          </Button>
        </Row>
      </li>
    )),
    ...inbox.steps.map((step) => (
      <li key={`step-${step.id}`}>
        <StepRow step={step} />
      </li>
    )),
    ...inbox.tools.map((approval) => (
      <li key={`tool-${approval.id}`}>
        <ToolRow approval={approval} />
      </li>
    )),
    ...urgentFirst(inbox.suggestions).map((suggestion) => (
      <li key={`suggestion-${suggestion.id}`}>
        <SuggestionRow suggestion={suggestion} />
      </li>
    )),
  ];
  return (
    <ul aria-label={t("title")} className="divide-border divide-y [--held-gap:0px]">
      {rows.slice(0, limit)}
    </ul>
  );
}

function Row({
  mark,
  title,
  sub,
  hint,
  detail,
  children,
}: {
  mark: ReactNode;
  title: string;
  sub?: ReactNode;
  /** Who asks and when, for a row whose second line is what they ask. */
  hint?: string;
  /** What is asked, in full: a yes is given to it, not to the title. */
  detail?: ReactNode;
  /** The answers. */
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-16 flex-wrap items-center gap-x-3 gap-y-2 py-3">
      <span className="flex size-8 shrink-0 self-start" aria-hidden>
        {mark}
      </span>
      <div className="min-w-0 flex-1 basis-48 space-y-0.5">
        <p title={hint} className="text-sm font-medium wrap-anywhere">
          {title}
          {hint && !sub ? <span className="sr-only">, {hint}</span> : null}
        </p>
        {sub ? <p className="text-muted-foreground truncate text-xs">{sub}</p> : null}
        {detail}
      </div>
      <div className="ms-auto flex shrink-0 items-center gap-2 max-sm:w-full max-sm:[&_:is(a,button)]:rounded-full max-sm:[&_:is(a,button):not([data-size=icon])]:h-11 max-sm:[&_:is(a,button):not([data-size=icon])]:flex-1 max-sm:[&_[data-approval-actions]]:w-full">
        {children}
      </div>
    </div>
  );
}

function StepRow({ step }: { step: WorkflowApprovalRead }) {
  const decide = useDecideWorkflowApproval();
  return (
    <StepApprovalRow
      className="rounded-none border-0 bg-transparent px-0 py-3"
      approval={step}
      deciding={decide.isPending}
      onDecide={(approved, final, choice, note) =>
        decide.mutate({ id: step.id, approved, final, choice, note })
      }
    />
  );
}

function ToolRow({ approval }: { approval: ToolApproval }) {
  const runs = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const decide = useDecideApproval();
  const request = requestOf(approval);
  const words = useRequestWords(request);
  const phrase = useActionPhrase();
  const answer = useHeldAnswer(decide.isPending);
  const [whole, setWhole] = useState(false);
  const quote = quoteOf(approval);
  // What a call without a message says, on one line: every argument it carries,
  // so a yes is given to all of it. Kinds with consequences keep their own view.
  const spoken =
    quote === null && approvalKind([request]) === null && words.ask === null
      ? callLine(request)
      : null;
  const line = approval.content_hidden ? null : (quote ?? spoken);
  const hidden = Boolean(approval.always_asks && approval.content_hidden);
  const mayApprove = approval.may_approve ?? !hidden;
  const actor = approval.subagent_name ?? approval.agent_name ?? runs("anAgent");
  const asked = approval.created_at
    ? `${actor}, ${timeAgo(approval.created_at, tTime, locale)}`
    : actor;
  const give = (approved: boolean) =>
    answer.hold(approved, () => decide.mutate({ id: approval.id, approved }));
  return (
    <HeldRow answer={answer}>
      <Row
        mark={<AgentFace agentId={approval.agent_id} className="size-8" />}
        title={words.ask ?? phrase(approval.tool_id)}
        sub={line === null || whole ? asked : undefined}
        hint={asked}
        detail={
          <>
            {approval.content_hidden ? (
              <p className="text-muted-foreground text-xs">{runs("contentHidden")}</p>
            ) : line !== null && !whole ? (
              <RequestQuote text={line} onOpen={() => setWhole(true)} />
            ) : (
              <RequestSubject action={request} row titled />
            )}
            {mayApprove ? null : (
              <p className="text-muted-foreground text-xs">
                {runs(hidden ? "approveNeedsTheRun" : "approveNeedsItsPerson")}
              </p>
            )}
          </>
        }
      >
        <div data-approval-actions className="flex gap-2">
          {answer.held !== null ? (
            <UndoAnswer answer={answer} />
          ) : (
            <>
              {mayApprove ? (
                <Button size="sm" disabled={decide.isPending} onClick={() => give(true)}>
                  {words.approve}
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                disabled={decide.isPending}
                onClick={() => give(false)}
              >
                {words.reject}
              </Button>
            </>
          )}
        </div>
      </Row>
    </HeldRow>
  );
}

function SuggestionRow({ suggestion }: { suggestion: Suggestion }) {
  const words = useTranslations("chat.suggestions");
  const card = useTranslations("inbox.card");
  const { take, notNow, dialog } = useSuggestionActions(null);
  return (
    <>
      <Row
        mark={<SuggestionMark suggestion={suggestion} />}
        title={suggestion.title}
        sub={suggestion.detail}
      >
        <Button size="sm" onClick={() => void take(suggestion)}>
          {words(`take.${suggestion.kind}`)}
        </Button>
        <Button asChild size="sm" variant="secondary">
          <Link href={suggestionChatUrl(suggestion.id)}>{card("discuss")}</Link>
        </Button>
        <Button
          size="icon"
          variant="ghost"
          className="size-8"
          title={words("notNow")}
          aria-label={words("notNow")}
          onClick={() => void notNow(suggestion)}
        >
          <Clock aria-hidden />
        </Button>
      </Row>
      {dialog}
    </>
  );
}
