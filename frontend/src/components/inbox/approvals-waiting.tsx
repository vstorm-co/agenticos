"use client";

import { useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import Link from "next/link";
import { Activity, MessageSquareText, UserCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { RequestSubject, useRequestWords } from "@/components/chat/tool-approval-dialog";
import { AgentFace } from "@/components/dashboard/agent-face";
import { useActor, useAskedLine, useCallLine } from "@/components/runs/approval-cards";
import { UndoAnswer, useHeldAnswer } from "@/components/runs/held-answer";
import { RejectionFeedback } from "@/components/runs/rejection-feedback";
import { quoteOf } from "@/components/runs/request-quote";
import {
  StepProposalDialog,
  useStepDecision,
  type StepDecision,
} from "@/components/runs/workflow-approvals-card";
import { Badge, Button } from "@/components/ui";
import { RowActions } from "@/components/ui/row-actions";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { useDecideApproval } from "@/hooks/use-runs";
import { useDecideWorkflowApproval } from "@/hooks/use-workflow-approvals";
import { requestOf } from "@/lib/approval-card";
import { destinationArgs, spokenArgs } from "@/lib/approval-view";
import { ROUTES } from "@/lib/constants";
import { formatDate, timeAgo } from "@/lib/utils";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";
import type { ToolApproval } from "@/types/runs";

import { EntryMark, InboxEntry, useEntry } from "./inbox-entry";

const SHOWN = 5;

export function ApprovalsWaiting({
  tools,
  steps,
  decidesAll,
}: {
  tools: ToolApproval[];
  steps: WorkflowApprovalRead[];
  /** False for a reader whose only calls here are their own: the queue is not theirs. */
  decidesAll: boolean;
}) {
  const t = useTranslations("inbox.approvals");
  const router = useRouter();
  const decideTool = useDecideApproval();
  const decideStep = useDecideWorkflowApproval();
  const deciding = decideTool.isPending || decideStep.isPending;
  const queue = `${ROUTES.RUNS}?tab=approvals`;
  // The rest is behind a link to the queue; without one, everything is here.
  const linked = decidesAll || steps.length > 0;
  const shown = linked ? SHOWN : tools.length;
  const shownSteps = steps.slice(0, shown);
  const hidden = tools.length + steps.length - shown;

  return (
    <section aria-labelledby="inbox-approvals">
      <h2 id="inbox-approvals" className="sr-only">
        {t("title")}
      </h2>
      <ul>
        {shownSteps.map((approval) => (
          <StepEntry
            key={approval.id}
            approval={approval}
            deciding={deciding}
            onDecide={(approved, final, choice, note) =>
              decideStep.mutate({ id: approval.id, approved, final, choice, note })
            }
          />
        ))}
        {tools.slice(0, shown - shownSteps.length).map((approval) => (
          <ToolEntry
            key={approval.id}
            approval={approval}
            deciding={deciding}
            onDecide={(approved, note) =>
              decideTool.mutate({ id: approval.id, approved, ...(note !== undefined && { note }) })
            }
            onOpenRun={
              decidesAll
                ? () => router.push(`${queue}&run=${encodeURIComponent(approval.run_id)}`)
                : undefined
            }
          />
        ))}
      </ul>
      {hidden > 0 && (
        <Button asChild variant="ghost" size="sm" className="mt-2">
          <Link href={queue}>{t("more", { count: hidden })}</Link>
        </Button>
      )}
    </section>
  );
}

const OPAQUE_ID = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;

/** Where a call goes and what it would say there: who is written to leads the message itself. */
function factOf(approval: ToolApproval, line: string | null): string | null {
  if (approval.content_hidden) return line;
  const goesTo = destinationArgs(spokenArgs(approval.tool_args))
    .map(([, value]) => value)
    .filter((value) => !OPAQUE_ID.test(value));
  const says = quoteOf(approval) ?? line;
  return [...new Set([...goesTo, ...(says === null ? [] : [says])])].join(" · ") || null;
}

/** One call waiting on a person: what it would do, for whom, and the two answers. */
function ToolEntry({
  approval,
  deciding,
  onDecide,
  onOpenRun,
}: {
  approval: ToolApproval;
  deciding: boolean;
  onDecide: (approved: boolean, note?: string) => void;
  /** Absent where the reader may not open the run's page. */
  onOpenRun?: () => void;
}) {
  const t = useTranslations("pages.runs");
  const feedback = useTranslations("approvalFeedback");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const entry = useEntry(approval.id);
  const answer = useHeldAnswer(deciding);
  const [noting, setNoting] = useState(false);
  const phrase = useActionPhrase();
  const actor = useActor(approval);
  const asked = useAskedLine(approval);
  const line = useCallLine(approval, true);
  const request = requestOf(approval);
  const words = useRequestWords(request);
  const title = words.ask ?? phrase(approval.tool_id);
  const hidden = Boolean(approval.always_asks && approval.content_hidden);
  const mayApprove = approval.may_approve ?? !hidden;
  const refusal = mayApprove
    ? null
    : t(
        hidden
          ? "approveNeedsTheRun"
          : approval.tool_id === "agenticos_change_deployment"
            ? "approveNeedsItsAdminPerson"
            : "approveNeedsItsPerson",
      );
  const give = (approved: boolean, note?: string) =>
    answer.hold(approved, () => onDecide(approved, note));
  return (
    <>
      <InboxEntry
        mark={<AgentFace agentId={approval.agent_id} className="size-9" />}
        title={title}
        source={[
          actor,
          approval.created_at && timeAgo(approval.created_at, tTime, locale),
          approval.account,
          asked,
        ]
          .filter(Boolean)
          .join(" · ")}
        fact={refusal ?? factOf(approval, line)}
        entry={entry}
        answer={answer}
        swipe={{
          onApprove: () => give(true),
          onReject: () => give(false),
          approveLabel: words.approve,
          rejectLabel: words.reject,
          disabled: deciding || answer.held !== null,
          rejectOnly: !mayApprove,
        }}
        actions={
          answer.held !== null ? (
            <UndoAnswer answer={answer} />
          ) : (
            <>
              {mayApprove && (
                <Button size="sm" disabled={deciding} onClick={() => give(true)}>
                  {words.approve}
                </Button>
              )}
              <Button
                size="sm"
                variant="secondary"
                data-second
                disabled={deciding}
                onClick={() => give(false)}
              >
                {words.reject}
              </Button>
            </>
          )
        }
        more={
          <RowActions
            name={title}
            disabled={answer.held !== null}
            actions={[
              onOpenRun && {
                key: "run",
                label: t("openTheRun"),
                icon: Activity,
                onSelect: onOpenRun,
              },
              {
                key: "note",
                label: feedback("trigger"),
                icon: MessageSquareText,
                disabled: deciding,
                onSelect: () => setNoting(true),
              },
            ]}
          />
        }
      >
        {refusal !== null && <p className="text-muted-foreground">{refusal}</p>}
        {asked !== null && <p className="text-muted-foreground">{asked}</p>}
        {approval.content_hidden ? (
          <p className="text-muted-foreground">{t("contentHidden")}</p>
        ) : (
          <RequestSubject action={request} titled />
        )}
      </InboxEntry>
      <RejectionFeedback
        requests={[{ id: approval.id }]}
        disabled={deciding}
        open={noting}
        onOpenChange={setNoting}
        onReject={([note]) => {
          setNoting(false);
          give(false, note);
        }}
      />
    </>
  );
}

/** One workflow step waiting on a person: its own question, and what it lets them choose. */
function StepEntry({
  approval,
  deciding,
  onDecide,
}: {
  approval: WorkflowApprovalRead;
  deciding: boolean;
  onDecide: StepDecision["decide"];
}) {
  const t = useTranslations("pages.runs");
  const feedback = useTranslations("approvalFeedback");
  const widget = useTranslations("dashboard.widgets.approvals");
  const phone = useTranslations("phone");
  const locale = useLocale();
  const entry = useEntry(approval.id);
  const [noting, setNoting] = useState(false);
  const step = useStepDecision(approval, deciding, onDecide);
  const { answer, approveDisabled, decide, edit, hasProposal, named, notYours } = step;
  // One choice is a button like any other; several are read before one is taken.
  const several = approval.choices.length > 1;
  const only = approval.choices[0];
  const refusal = notYours ? t("stepApprovalNotYours") : null;
  const notes = refusal ?? approval.details;

  const main = hasProposal ? (
    <StepProposalDialog approval={approval} step={step}>
      <Button size="sm" aria-label={t("stepApprovalReview")}>
        {widget("review")}
      </Button>
    </StepProposalDialog>
  ) : notYours ? null : several ? (
    <Button size="sm" disabled={approveDisabled} aria-expanded={entry.open} onClick={entry.toggle}>
      {phone("choose")}
    </Button>
  ) : (
    <Button size="sm" disabled={approveDisabled} onClick={() => decide(true, edit, only?.id)}>
      {only?.label ?? t("approve")}
    </Button>
  );
  return (
    <>
      <InboxEntry
        mark={
          <EntryMark>
            <UserCheck />
          </EntryMark>
        }
        title={approval.title}
        source={`${approval.workflow_name} · ${formatDate(approval.created_at, locale)}`}
        fact={notes}
        entry={entry}
        answer={answer}
        swipe={{
          onApprove: () => decide(true, edit),
          onReject: () => decide(false),
          approveLabel: t("approve"),
          rejectLabel: t("reject"),
          disabled: deciding || notYours || answer.held !== null,
          // Which choice a swipe would take, or an unread proposal, is not a guess to make.
          rejectOnly: approveDisabled || hasProposal || approval.choices.length > 0,
        }}
        actions={
          answer.held !== null ? (
            <UndoAnswer answer={answer} />
          ) : (
            <>
              {main}
              {!notYours && (
                <Button
                  size="sm"
                  variant="secondary"
                  data-second
                  disabled={deciding}
                  onClick={() => decide(false)}
                >
                  {t("reject")}
                </Button>
              )}
            </>
          )
        }
        more={
          <RowActions
            name={approval.title}
            disabled={answer.held !== null}
            actions={[
              {
                key: "run",
                label: t("openTheRun"),
                icon: Activity,
                href: ROUTES.WORKFLOW_RUN_DETAIL(approval.workflow_id, approval.workflow_run_id),
              },
              !notYours && {
                key: "note",
                label: feedback("trigger"),
                icon: MessageSquareText,
                disabled: deciding,
                onSelect: () => setNoting(true),
              },
            ]}
          />
        }
      >
        {(notes !== null || several || named || approval.expires_at !== null) && (
          <>
            {refusal !== null && <p className="text-muted-foreground">{refusal}</p>}
            {approval.details !== null && <p className="whitespace-pre-wrap">{approval.details}</p>}
            {several && !hasProposal && !notYours && answer.held === null && (
              <div className="flex flex-wrap gap-2">
                {approval.choices.map((choice) => (
                  <Button
                    key={choice.id}
                    size="sm"
                    variant="outline"
                    className="max-md:h-11"
                    disabled={approveDisabled}
                    onClick={() => decide(true, edit, choice.id)}
                  >
                    {choice.label}
                  </Button>
                ))}
              </div>
            )}
            {(named || approval.expires_at !== null) && (
              <p className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
                {approval.expires_at !== null &&
                  t("stepApprovalExpires", { at: formatDate(approval.expires_at, locale) })}
                {named && (
                  <Badge variant="outline">
                    {t("stepApprovalNamed", { count: approval.approver_user_ids.length })}
                  </Badge>
                )}
              </p>
            )}
          </>
        )}
      </InboxEntry>
      {!notYours && (
        <RejectionFeedback
          requests={[{ id: approval.id }]}
          disabled={deciding}
          open={noting}
          onOpenChange={setNoting}
          onReject={([note]) => {
            setNoting(false);
            decide(false, undefined, undefined, note);
          }}
        />
      )}
    </>
  );
}
