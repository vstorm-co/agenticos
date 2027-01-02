"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { AgentFace } from "@/components/dashboard/agent-face";
import { OperatorPlanProposal } from "@/components/chat/operator-plan";
import { RequestSubject, useRequestWords } from "@/components/chat/tool-approval-dialog";
import { ApprovalDelegate } from "@/components/runs/approval-delegate";
import {
  AccountBadge,
  ApprovalDetails,
  useArgumentLabel,
} from "@/components/runs/approval-request";
import { HeldRow, UndoAnswer, useHeldAnswer } from "@/components/runs/held-answer";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { RejectionFeedback } from "@/components/runs/rejection-feedback";
import { surfaceLabel } from "@/components/runs/surface-icon";
import { Badge, Button, SwipeToDecide } from "@/components/ui";
import { useAuthStore } from "@/stores/auth-store";
import { visibleHandle } from "@/lib/asked-in-chat";
import { approvalSummary } from "@/lib/agent-step-captions";
import { InviteQuestion } from "@/components/chat/approval-subject";
import { approvalKind, isSmallApproval, requestOf } from "@/lib/approval-card";
import {
  callSummary,
  destinationArgs,
  isMail,
  outgoingText,
  startsOutgoing,
  summaryArgument,
} from "@/lib/approval-view";
import { OPERATOR_PLAN_TOOL, readOperatorPlan } from "@/lib/operator-plan";
import { isTableTool } from "@/lib/table-tool-calls";
import { cn, formatDateTime, timeAgo } from "@/lib/utils";
import type { ToolApproval } from "@/types/runs";

import styles from "./approval-row.module.css";

/**
 * What the call will do in names, resolved when it was parked as the person the
 * run acts for; else, for a call still waiting, the one telling argument, as a
 * call nobody described always read. A decided row keeps its arguments folded. A
 * reader who may not see the run is told why the content is missing.
 */
export function useCallLine(approval: ToolApproval, withArguments: boolean): string | null {
  const t = useTranslations("pages.runs");
  const tTools = useTranslations("chat.tools");
  if (approval.content_hidden) return t("contentHidden");
  // A table write's first string argument is its table's id: the card shows it
  // only as the fallback of `TableCallReadout`, which names the table instead.
  const argumentLine =
    withArguments && !isTableTool(approval.tool_id) ? callSummary(approval.tool_args) : null;
  return (
    approvalSummary(approval.capability_tool_id, approval.context, tTools, approval.tool_id) ??
    argumentLine
  );
}

/** Whether the card already shows this line in full: as the subject row, or as the start of the text. */
function saidBelow(line: string, args: ToolApproval["tool_args"]): boolean {
  if (startsOutgoing(line, outgoingText(args))) return true;
  return isMail(args) && destinationArgs(args).length > 0 && line === callSummary(args);
}

/** Who may approve the call and what happens if nobody does, before anybody decides. */
function ApprovalTerms({ approval, mayApprove }: { approval: ToolApproval; mayApprove: boolean }) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  // A reader who may not approve is told why beside Reject, which names who may.
  const who = mayApprove && approval.approvable_by ? WHO_APPROVES[approval.approvable_by] : null;
  if (who === null && !approval.expires_at) return null;
  return (
    <p className="text-muted-foreground text-xs">
      {who !== null && <>{t(who)} </>}
      {approval.expires_at &&
        t(approval.mcp_app_tool_call_id ? "undecidedPageAction" : "undecidedCall", {
          when: formatDateTime(approval.expires_at, locale),
        })}
    </p>
  );
}

const WHO_APPROVES = {
  approvers: "approvableByApprovers",
  person: "approvableByYou",
  person_or_approvers: "approvableByEither",
} as const;

/**
 * Who the call is for, as a line: the chat account, unverified, for a stranger's
 * message (the run ran as the binding's publisher, whom it was not for), else the
 * person the run acts for.
 */
export function useAskedLine(approval: ToolApproval): string | null {
  const t = useTranslations("pages.runs");
  const me = useAuthStore((state) => state.user?.email);
  const chat = approval.asked_in_chat;
  if (chat) {
    return t(chat.bot_name ? "askedInChatThrough" : "askedInChat", {
      platform: surfaceLabel(chat.platform, t),
      name: chat.name,
      hasHandle: visibleHandle(chat) ? "yes" : "no",
      handle: visibleHandle(chat) ?? "",
      bot: chat.bot_name ?? "",
    });
  }
  // For the reader themselves it is every row of their own queue, so it says nothing.
  return approval.triggered_by_email && approval.triggered_by_email !== me
    ? t("askedFor", { email: approval.triggered_by_email })
    : null;
}

/** Who is asking: the delegate when one is, else the run's own agent. */
export function useActor(approval: ToolApproval): string {
  const t = useTranslations("pages.runs");
  return approval.subagent_name ?? approval.agent_name ?? t("anAgent");
}

function isChannelMessage(approval: ToolApproval): boolean {
  return (approval.capability_tool_id ?? approval.tool_id) === "send_chat_message";
}

/**
 * One call waiting on a person: who wants to do what, for whom, with what -
 * and the two answers.
 *
 * A sentence leads rather than a tool id: "Architect wants to Save to memory"
 * is a request somebody can weigh; `write_memory` in a table cell is one they
 * stamp. The text it would send is in sight, and who may approve it and what
 * happens if nobody does stand right above the answers.
 */
export function PendingApproval({
  approval,
  deciding,
  onDecide,
  onOpenRun,
  review = false,
  className,
}: {
  className?: string;
  approval: ToolApproval;
  deciding: boolean;
  /** A direct link opens the arguments and requires a button press to decide. */
  review?: boolean;
  /** Called once the answer can no longer be undone. */
  onDecide: (approved: boolean, note?: string) => void;
  /** Absent where the reader may not open the run's page. */
  onOpenRun?: () => void;
}) {
  const t = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const actor = useActor(approval);
  const phrase = useActionPhrase();
  const ago = approval.created_at ? timeAgo(approval.created_at, tTime, locale) : null;
  const channelMessage = isChannelMessage(approval);
  const line = useCallLine(approval, !channelMessage);
  const summary = line !== null && saidBelow(line, approval.tool_args) ? null : line;
  const plan =
    approval.tool_id === OPERATOR_PLAN_TOOL
      ? readOperatorPlan(approval.tool_args, approval.context?.covered ?? null)
      : null;
  const argumentLabel = useArgumentLabel();
  const summaryField = summaryArgument(approval.tool_args, summary);
  // Kept for a table write whose table this approver cannot read, so the card
  // still says what it targets; replaced by the named summary when it can.
  const tableLine =
    isTableTool(approval.tool_id) && !approval.content_hidden
      ? callSummary(approval.tool_args)
      : null;
  const askedLine = useAskedLine(approval);
  const hiddenFromThem = Boolean(approval.always_asks && approval.content_hidden);
  const mayApprove = approval.may_approve ?? !hiddenFromThem;
  const [unfolded, setUnfolded] = useState(review);
  const answer = useHeldAnswer(deciding);
  const decide = (approved: boolean, note?: string) =>
    answer.hold(approved, () =>
      note === undefined ? onDecide(approved) : onDecide(approved, note),
    );
  const call = requestOf(approval);
  const words = useRequestWords(call);
  // A call the chat asks about in its own words is asked the same way here, with
  // everything it carries in view, so there is nothing left to unfold.
  const spoken =
    !approval.content_hidden && (approvalKind([call]) !== null || isSmallApproval([call]));
  const asksInWords = spoken || (plan !== null && !approval.content_hidden);
  const request = t.rich("wantsTo", {
    actor,
    tool: lowerFirst(phrase(approval.tool_id)),
    strong: (chunks) => <span className="text-foreground font-medium">{chunks}</span>,
  });

  const meta = (
    <p className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs [&>*+*]:before:mr-1.5 [&>*+*]:before:inline-block [&>*+*]:before:content-['·']">
      {asksInWords && <span>{actor}</span>}
      <AccountBadge account={approval.account} />
      {askedLine && <span>{askedLine}</span>}
      {ago !== null && (
        <span title={formatDateTime(approval.created_at as string, locale)}>{ago}</span>
      )}
      {onOpenRun && (
        <button
          type="button"
          onClick={onOpenRun}
          className="hover:text-foreground focus-visible:ring-ring touch-hit relative rounded-sm underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:outline-none"
        >
          {t("openTheRun")}
        </button>
      )}
    </p>
  );

  return (
    <li className="@container/approval">
      <HeldRow answer={answer}>
        <SwipeToDecide
          onApprove={() => decide(true)}
          onReject={() => decide(false)}
          approveLabel={t("approve")}
          rejectLabel={t("reject")}
          disabled={deciding || review || answer.held !== null}
          rejectOnly={!mayApprove}
          className={cn(
            styles.card,
            "bg-card flex items-start gap-3 rounded-2xl border px-4 py-3.5",
            className,
          )}
        >
          <AgentFace agentId={approval.agent_id} className="size-9 shrink-0" />
          <div className={cn("grid min-w-0 flex-1 gap-3", styles.body)} data-approval-body>
            <div className="min-w-0 space-y-2">
              <div>
                {/* The request itself unfolds the call's arguments, in the inbox
                  and in Activity alike: a Details button beside it was one
                  more control on every card. */}
                {asksInWords ? (
                  words.ask !== null ? (
                    <p className="text-sm leading-5 font-medium wrap-anywhere">
                      {approvalKind([call]) === "invite" ? (
                        <InviteQuestion args={call.args} />
                      ) : (
                        words.ask
                      )}
                    </p>
                  ) : (
                    <RequestSubject action={call} meta={meta} row />
                  )
                ) : (
                  <button
                    type="button"
                    aria-expanded={unfolded}
                    onClick={() => setUnfolded((shown) => !shown)}
                    className="hover:decoration-muted-foreground focus-visible:ring-ring rounded-sm text-left text-sm decoration-transparent underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:outline-none"
                  >
                    {request}
                  </button>
                )}
                {!(asksInWords && words.ask === null) && meta}
              </div>
              {summary !== null && !asksInWords && (
                <p
                  className="text-foreground/80 line-clamp-2 text-sm wrap-anywhere"
                  title={summary}
                >
                  {summaryField !== undefined && (
                    <span className="text-muted-foreground inline-block w-21">
                      {argumentLabel(summaryField)}
                    </span>
                  )}
                  {summary}
                </p>
              )}
              <ApprovalDelegate
                name={approval.subagent_name}
                agentId={approval.subagent_agent_id}
              />
              {spoken ? (
                words.ask !== null && <RequestSubject action={call} row />
              ) : plan !== null ? (
                <OperatorPlanProposal plan={plan} />
              ) : (
                <ApprovalDetails
                  toolName={approval.tool_id}
                  args={approval.tool_args}
                  platformCall={approval.platform_call}
                  channelMessage={channelMessage}
                  open={unfolded}
                  fallback={
                    tableLine !== null && (
                      <p className="text-foreground/80 truncate text-sm" title={tableLine}>
                        {tableLine}
                      </p>
                    )
                  }
                />
              )}
              <ApprovalTerms approval={approval} mayApprove={mayApprove} />
            </div>
            <div data-approval-actions className={cn("touch:[&>button]:min-h-11!", styles.actions)}>
              {answer.held !== null ? (
                <UndoAnswer answer={answer} />
              ) : (
                <>
                  {mayApprove ? (
                    <Button size="sm" disabled={deciding} onClick={() => decide(true)}>
                      {asksInWords ? words.approve : t("approve")}
                    </Button>
                  ) : (
                    <p className="text-muted-foreground text-xs">
                      {hiddenFromThem
                        ? t("approveNeedsTheRun")
                        : approval.tool_id === "agenticos_change_deployment"
                          ? t("approveNeedsItsAdminPerson")
                          : t("approveNeedsItsPerson")}
                    </p>
                  )}
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={deciding}
                    onClick={() => decide(false)}
                  >
                    {asksInWords ? words.reject : t("reject")}
                  </Button>
                  <RejectionFeedback
                    requests={[{ id: approval.id }]}
                    disabled={deciding}
                    onReject={([note]) => decide(false, note)}
                    compact
                  />
                </>
              )}
            </div>
          </div>
        </SwipeToDecide>
      </HeldRow>
    </li>
  );
}

const DECISION_TONE: Record<string, "success" | "destructive"> = {
  approved: "success",
  rejected: "destructive",
};

const DECISION_LABEL: Record<string, string> = {
  pending: "decisionPending",
  approved: "decisionApproved",
  rejected: "decisionRejected",
  expired: "decisionExpired",
};

/** One call somebody already answered, as a line of the record. */
export function DecidedApproval({
  approval,
  onOpenRun,
}: {
  approval: ToolApproval;
  onOpenRun: () => void;
}) {
  const t = useTranslations("pages.runs");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const actor = useActor(approval);
  const phrase = useActionPhrase();
  // A status this build does not know is shown as the data it is - labelling it
  // "Expired" would put a specific claim on a row the backend said something
  // newer about.
  const labelKey = DECISION_LABEL[approval.status];
  const summary = useCallLine(approval, false);
  const askedLine = useAskedLine(approval);

  return (
    <li className="py-3">
      <div className="flex items-center gap-3">
        <AgentFace agentId={approval.agent_id} className="size-7 shrink-0" />
        <button
          type="button"
          onClick={onOpenRun}
          className="min-w-0 flex-1 text-left text-sm hover:underline"
        >
          <span className="font-medium">{actor}</span>
          <span className="text-muted-foreground"> · </span>
          {phrase(approval.tool_id)}
        </button>
        <Badge variant={DECISION_TONE[approval.status] ?? "secondary"} className="shrink-0">
          {labelKey ? t(labelKey) : approval.status}
        </Badge>
      </div>
      {summary !== null && (
        <p className="text-foreground/80 mt-1 truncate pl-10 text-sm" title={summary}>
          {summary}
        </p>
      )}
      {approval.status === "rejected" && approval.note && (
        <p className="text-foreground/80 mt-1 pl-10 text-sm break-words whitespace-pre-wrap">
          {approval.note}
        </p>
      )}
      <div className="text-muted-foreground mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 pl-10 text-xs">
        <AccountBadge account={approval.account} />
        {askedLine && <span>{askedLine}</span>}
        {approval.decided_by_email && (
          <span>{t("decidedByWhom", { email: approval.decided_by_email })}</span>
        )}
        {/* Who, and how. A call granted by a conversation that had waived
            approvals is `approved` like any other, and nobody read these
            arguments before they ran - so the line says so (#925). */}
        {approval.decided_via === "standing" && <span>{t("decidedByStandingConsent")}</span>}
        {approval.decided_via === "plan" && <span>{t("decidedByPlan")}</span>}
        {approval.decided_via === "reviewer" && approval.decided_by_reviewer && (
          <span>{t("decidedByReviewer", { name: approval.decided_by_reviewer })}</span>
        )}
        {approval.decided_via === "judge" && (
          <span>{t("decidedByJudge", { name: approval.decided_by_judge ?? "" })}</span>
        )}
        {approval.created_at && (
          <span title={formatDateTime(approval.created_at, locale)}>
            {timeAgo(approval.created_at, tTime, locale)}
          </span>
        )}
        <div className="w-full pt-1">
          <ApprovalDetails
            toolName={approval.tool_id}
            args={approval.tool_args}
            platformCall={approval.platform_call}
            channelMessage={isChannelMessage(approval)}
            folded
          />
        </div>
      </div>
    </li>
  );
}

/** "Search in Notion" read inside a sentence: "wants to search in Notion". */
function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}
