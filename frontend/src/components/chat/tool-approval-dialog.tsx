"use client";

import { useState, type ReactNode } from "react";
import { ChevronDown, MessageSquare, ShieldCheck, TriangleAlert } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

import {
  AGENT_DRAFT_TOOL,
  AgentDraftProposal,
  draftArgs,
} from "@/components/chat/agent-draft-proposal";
import { ApprovalSubject } from "@/components/chat/approval-subject";
import { OperatorPlanProposal } from "@/components/chat/operator-plan";
import { callArgs, CallReason, SmallRequest } from "@/components/chat/small-approval";
import {
  AccountBadge,
  ApprovalDetails,
  Fields,
  ToolMark,
  useArgumentLabel,
} from "@/components/runs/approval-request";
import { ApprovalDelegate } from "@/components/runs/approval-delegate";
import { RejectionFeedback } from "@/components/runs/rejection-feedback";
import { Button, Checkbox } from "@/components/ui";
import { usePermissions } from "@/hooks";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { approvalSummary } from "@/lib/agent-step-captions";
import { approvalKind, isSmallApproval, type ApprovalKind } from "@/lib/approval-card";
import {
  callSummary,
  isMail,
  outgoingText,
  spokenArgs,
  startsOutgoing,
  summaryArgument,
} from "@/lib/approval-view";
import { OPERATOR_PLAN_TOOL, readOperatorPlan } from "@/lib/operator-plan";
import { cn } from "@/lib/utils";
import type { ActionRequest, ReviewConfig, Decision, PendingApproval } from "@/types";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";

interface ToolApprovalDialogProps {
  savedDecisions?: PendingApproval["savedDecisions"];
  actionRequests: ActionRequest[];
  reviewConfigs: ReviewConfig[];
  /** Decisions for `requests`, or for the whole batch when it is omitted. */
  onDecisions: (decisions: Decision[], requests?: ActionRequest[]) => void;
  disabled?: boolean;
  mayRemember?: boolean;
}

/**
 * The decision a parked run is waiting on, taken where the conversation is.
 *
 * **It checks `approvals:decide` itself**, for the same reason the model picker
 * beside it checks `connections:manage`: the permission belongs to the write, and
 * `onDecisions` sends `POST /approvals/{id}` followed by `POST /runs/{id}/resume`,
 * both of which ask for `Perm.APPROVALS_DECIDE`. Running an agent is not - `member`
 * and `builder` hold `agents:run` and not the decision - so the everyday chat user
 * was offered a Submit and refused by the API on the first call. What stays for them
 * is the call itself and the sentence saying who can decide: a panel that goes quiet
 * leaves a stopped conversation unexplained. The exceptions are the server's:
 * a platform call that always asks, which only its person may approve, and a call
 * through its person's own MCP account, which they may answer without the permission.
 * Each request says so in `may_decide` and `may_approve`. In a batch mixing the two, that person answers
 * their own calls and the rest waits for somebody who may decide it.
 *
 * **The arguments are read, not edited.** They used to sit in a `<textarea>` whose
 * contents were diffed into an `edit` decision - and the backend never offered it:
 * every `review_config` it sends carries `allow_edit: false`, because the arguments
 * were already recorded on the row the approver is deciding about and letting the
 * chat rewrite them would mean approving something other than what was asked. So
 * the edit path was dead, and the raw JSON box it needed was the loudest thing in
 * the transcript.
 *
 * **The harder a call is to undo, the more of it is shown.** One write a person can
 * take back is a line and two buttons (`isSmallApproval`); an invitation, a
 * publish or a share is a whole card naming who and what, and what follows from a
 * yes (`approvalKind`); a plan is its rows (#3904). Every other call keeps the
 * general card below.
 *
 * What replaces the box is a question a person can answer at a glance: the service's
 * logo or the tool's mark, "Search in Notion?", the one argument that says
 * what it is about, and two plain answers - with every other argument folded
 * behind Details, because a page of `"page_url": ""` leads with nothing. Approve
 * and Reject rather than "Submit 1 call" - the question is not how many calls
 * there are.
 */
export function ToolApprovalDialog(props: ToolApprovalDialogProps) {
  // Answers collected from a stack belong to the calls they were given for.
  return <Request key={props.actionRequests.map((action) => action.id).join()} {...props} />;
}

function Request({
  actionRequests: asked,
  savedDecisions = [],
  onDecisions,
  disabled = false,
  mayRemember = false,
}: ToolApprovalDialogProps) {
  const t = useTranslations("chat");
  const feedback = useTranslations("approvalFeedback");
  const { can } = usePermissions();
  const decidesAll = can(Perm.approvalsDecide);
  const mine = decidesAll ? asked : asked.filter((action) => action.may_decide === true);
  const partial = mine.length < asked.length;
  // Several calls lie on each other: the top one is read and answered, then the next.
  // Nothing is sent before the last, as the run goes on only once all are answered.
  const [answers, setAnswers] = useState<Decision[]>([]);
  // Several of one kind - everybody an agent would invite - stay one question.
  const stacked = !partial && asked.length > 1 && approvalKind(asked) === null;
  const actionRequests = stacked ? [asked[answers.length]!] : asked;
  const yours = stacked ? actionRequests : mine;
  const mayDecide = decidesAll || yours.length > 0;
  // A call only one person may answer names them to everybody else who reads it.
  const waitsFor = actionRequests.find((action) => action.waits_for)?.waits_for;
  const phrase = useActionPhrase();
  const batch = actionRequests.length > 1;

  const sameTool =
    mine.length > 0 &&
    mine.every(
      (action) =>
        action.can_remember === true &&
        !action.subagent_name &&
        action.tool_name === mine[0]!.tool_name &&
        action.account === mine[0]!.account,
    );
  const hiddenFromThem = yours.some((action) => action.always_asks && action.content_hidden);
  const mayApprove = approvable(yours);
  const decide = (decisions: Decision[]) => {
    if (partial) return onDecisions(decisions, yours);
    const all = [...answers, ...decisions];
    if (all.length === asked.length) onDecisions(all);
    else setAnswers(all);
  };
  const decideAll = (
    type: "approve" | "reject",
    scope?: Decision["remember_scope"],
    calls: ActionRequest[] = yours,
  ) =>
    decide(
      calls.map((_, index) => ({
        type,
        ...(index === 0 && scope ? { remember_scope: scope } : {}),
      })),
    );

  const kind = approvalKind(actionRequests);
  const small = isSmallApproval(actionRequests);
  const planned = actionRequests.length === 1 ? planOf(actionRequests[0]!) : null;
  const coveredSteps = planned?.steps.filter((step) => step.covered === true).length ?? 0;
  const words = useTranslations("chat.approvals");
  // Remembering a tool answers every call of it still waiting.
  const mayAskAgain = mayRemember && sameTool && approvable(mine);
  const [rememberChat, setRememberChat] = useState(false);

  const approve = () =>
    decideAll("approve", small && mayAskAgain && rememberChat ? "conversation" : undefined);
  const approveLabel =
    kind !== null
      ? words(`${kind}.approve`)
      : coveredSteps > 0
        ? words("plan.approve", { count: coveredSteps })
        : yours.length === 1 && planned === null && yours[0]!.tool_name !== AGENT_DRAFT_TOOL
          ? said(phrase(yours[0]!.tool_name), t("approve"))
          : t("approve");
  const rest = stacked ? asked.slice(answers.length) : yours;
  const allowRest = stacked && rest.length > 1 && approvable(rest) && (
    <Button
      size="sm"
      variant="outline"
      disabled={disabled}
      onClick={() => decideAll("approve", undefined, rest)}
    >
      {words("allowAll", { count: rest.length })}
    </Button>
  );
  const rejectLabel = kind !== null ? words(`${kind}.reject`) : t("reject");

  const whyNot = hiddenFromThem
    ? t("approvalNeedsTheRun")
    : yours.some(
          (action) =>
            action.tool_name === "agenticos_change_deployment" && action.may_approve === false,
        )
      ? t("approvalNeedsItsAdminPerson")
      : t("approvalNeedsItsPerson");

  const approveButtons = (
    <>
      {mayApprove && (
        <Button size="sm" onClick={approve} disabled={disabled}>
          {approveLabel}
        </Button>
      )}
      {allowRest}
      {mayAskAgain && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              size="sm"
              variant="secondary"
              className="px-2"
              disabled={disabled}
              aria-label={t("approvalRememberOptions")}
            >
              <ChevronDown className="size-3.5" aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-w-[calc(100vw-2rem)]">
            {(!small || stacked) && (
              <DropdownMenuItem onSelect={() => decideAll("approve", "conversation", rest)}>
                <MessageSquare className="size-4" aria-hidden />
                {t("approvalRememberChat")}
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onSelect={() => decideAll("approve", "agent", rest)}>
              <ShieldCheck className="size-4" aria-hidden />
              {t("approvalRememberAgent")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </>
  );
  const rejectButton = (
    <Button size="sm" variant="ghost" onClick={() => decideAll("reject")} disabled={disabled}>
      {rejectLabel}
    </Button>
  );
  const askForChange = (
    <RejectionFeedback
      compact={small}
      label={planned ? words("changePlan") : words("askForChange")}
      requests={yours.map((action) => ({ id: action.id, label: phrase(action.tool_name) }))}
      disabled={disabled}
      onReject={(notes) =>
        decide(notes.map((note) => ({ type: "reject", ...(note ? { note } : {}) })))
      }
    />
  );
  const cannotDecide = (
    <p className="text-muted-foreground text-sm">
      {waitsFor ? t("room.waitsFor", { name: waitsFor.name }) : t("decidingNeedsPermission")}
    </p>
  );
  const frame = "border-border bg-card relative flex flex-col rounded-2xl border shadow-sm";
  // The edges of the calls still waiting under the one being read.
  const under = (stacked ? rest.slice(1, 3) : []).map((action, index) => (
    <div
      key={action.id}
      aria-hidden
      data-approval-under
      className={cn(
        "border-border bg-card absolute h-8 rounded-2xl border",
        index === 0 ? "inset-x-3 -bottom-1.5" : "inset-x-6 -bottom-3 -z-1",
      )}
    />
  ));
  const pile = cn("@container relative isolate", under.length > 0 && "mb-3");
  const place = stacked && (
    <p className="text-muted-foreground text-xs tabular-nums">
      {words("place", { place: answers.length + 1, count: asked.length })}
    </p>
  );

  if (small) {
    return (
      <div className={pile} role="group" aria-label={t("toolApprovalRequired")}>
        {under}
        <div
          key={answers.length}
          data-approval-card={stacked || undefined}
          className={cn(frame, "gap-2 p-3.5")}
        >
          {place}
          <div className="flex flex-col gap-3 @lg:flex-row @lg:items-start">
            <div className="max-h-[min(36dvh,20rem)] min-w-0 flex-1 overflow-y-auto overscroll-contain">
              <SmallRequest action={actionRequests[0]!} />
            </div>
            {mayDecide && (
              <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
                {askForChange}
                {rejectButton}
                {approveButtons}
              </div>
            )}
          </div>
          {!mayDecide && cannotDecide}
          {mayDecide && !mayApprove && <p className="text-muted-foreground text-sm">{whyNot}</p>}
          {mayDecide && mayAskAgain && !stacked && (
            <label className="text-muted-foreground flex min-h-8 items-center gap-2 text-sm @lg:ps-12">
              <Checkbox
                checked={rememberChat}
                disabled={disabled}
                onCheckedChange={(checked) => setRememberChat(checked === true)}
              />
              {words("rememberHere")}
            </label>
          )}
        </div>
      </div>
    );
  }

  const heading =
    kind !== null
      ? words(`${kind}.ask`, { count: actionRequests.length })
      : planned !== null
        ? coveredSteps > 0
          ? words("plan.ask", { count: coveredSteps })
          : words("plan.askAll")
        : null;

  return (
    <div className={pile} role="group" aria-label={t("toolApprovalRequired")}>
      {under}
      <div
        key={answers.length}
        data-approval-card={stacked || undefined}
        className={cn(frame, "gap-4 p-4 @lg:p-6")}
      >
        {place}
        {heading !== null && (
          <p className="text-base leading-6 font-semibold text-balance">{heading}</p>
        )}
        <ul
          className={cn(
            "max-h-[min(38dvh,22rem)] min-w-0 scrollbar-thin overflow-y-auto overscroll-contain",
            kind !== null
              ? "divide-border/70 divide-y"
              : batch
                ? "[scrollbar-gutter:stable] space-y-4 pe-2"
                : "space-y-4",
          )}
        >
          {savedDecisions.map(({ request, approved }) => (
            <li key={request.id} className="text-muted-foreground px-1 py-1 text-sm">
              {feedback(approved ? "savedApproval" : "savedRejection", {
                action: phrase(request.tool_name),
              })}
            </li>
          ))}
          {actionRequests.map((action) => (
            <li key={action.id}>
              {kind !== null ? (
                <KindRequest kind={kind} action={action} />
              ) : (
                <GeneralRequest action={action} titled={heading !== null} large={!batch} />
              )}
            </li>
          ))}
        </ul>
        {kind !== null && (
          <p className="flex items-start gap-2 text-sm leading-5">
            <TriangleAlert className="text-warning-ink mt-0.5 size-4 shrink-0" aria-hidden />
            {words(`${kind}.effect`)}
          </p>
        )}

        {mayDecide && actionRequests.length === 0 ? (
          <Button
            size="sm"
            className="self-start"
            disabled={disabled}
            onClick={() => onDecisions([])}
          >
            {feedback("retryResume")}
          </Button>
        ) : mayDecide ? (
          <div className="space-y-2">
            {partial && <p className="text-muted-foreground text-sm">{t("approvalOthersWait")}</p>}
            {!mayApprove && <p className="text-muted-foreground text-sm">{whyNot}</p>}
            <div className="flex flex-wrap items-center gap-2">
              {approveButtons}
              {askForChange}
              {rejectButton}
            </div>
          </div>
        ) : (
          cannotDecide
        )}
      </div>
    </div>
  );
}

/** Whether the server would take this person's approval of every one of them. */
const approvable = (actions: ActionRequest[]) =>
  actions.every((action) => action.may_approve ?? !(action.always_asks && action.content_hidden));

/** The longest call a button can name; a longer one is asked in the card and answered plainly. */
const NAMED = 32;

/** What the button will do, in the words of the question over it. */
const said = (action: string, plain: string) => (action.length <= NAMED ? action : plain);

function planOf(action: ActionRequest) {
  return action.tool_name === OPERATOR_PLAN_TOOL
    ? readOperatorPlan(action.args, action.context?.covered ?? null)
    : null;
}

/** The words one waiting call is asked and answered in, as its card in the chat has them. */
export function useRequestWords(action: ActionRequest): {
  ask: string | null;
  approve: string;
  reject: string;
} {
  const t = useTranslations("chat");
  const words = useTranslations("chat.approvals");
  const kind = approvalKind([action]);
  if (kind !== null)
    return {
      ask: words(`${kind}.ask`, { count: 1 }),
      approve: words(`${kind}.approve`),
      reject: words(`${kind}.reject`),
    };
  const plan = planOf(action);
  const covered = plan?.steps.filter((step) => step.covered === true).length ?? 0;
  return {
    ask: plan ? (covered ? words("plan.ask", { count: covered }) : words("plan.askAll")) : null,
    approve: covered ? words("plan.approve", { count: covered }) : t("approve"),
    reject: t("reject"),
  };
}

/** What one waiting call is about, under the question `useRequestWords` asks. */
export function RequestSubject({
  action,
  meta,
  row = false,
  titled = false,
}: {
  action: ActionRequest;
  /** The card around it already asks in a heading. */
  titled?: boolean;
  /** Who asks and when, under a small call's own question. */
  meta?: ReactNode;
  /** In a list, where every row already carries the agent's face and a card would be a frame in a frame. */
  row?: boolean;
}) {
  const words = useTranslations("chat.approvals");
  const kind = approvalKind([action]);
  if (kind === null)
    return isSmallApproval([action]) ? (
      <SmallRequest action={action} meta={meta} marked={!row} />
    ) : (
      <GeneralRequest action={action} titled={titled || planOf(action) !== null} large />
    );
  return (
    <div className="space-y-1">
      {/* A row asks an invitation by address and role, which is all it carries. */}
      {!(row && kind === "invite") && <KindRequest kind={kind} action={action} />}
      <p className={cn("flex items-start gap-2 text-sm leading-5", row && "text-muted-foreground")}>
        {!row && <TriangleAlert className="text-warning-ink mt-0.5 size-4 shrink-0" aria-hidden />}
        {words(`${kind}.effect`)}
      </p>
    </div>
  );
}

function KindRequest({ kind, action }: { kind: ApprovalKind; action: ActionRequest }) {
  return (
    <>
      <ApprovalSubject
        kind={kind}
        action={action}
        fallback={
          <div className="@container py-1">
            <Fields args={spokenArgs(callArgs(action))} nested />
          </div>
        }
      />
      <div className="empty:hidden">
        <CallReason action={action} />
      </div>
      {/* An invitation's row already holds both of its arguments. */}
      {kind !== "invite" && (
        <div className="pb-1.5">
          <ApprovalDetails
            toolName={action.tool_name}
            args={callArgs(action)}
            platformCall={action.platform_call}
            named
          />
        </div>
      )}
    </>
  );
}

/** Any other call: the service's mark, the question, and what the call is about. */
function GeneralRequest({
  action,
  titled,
  large,
}: {
  action: ActionRequest;
  /** The card's own heading already asks. */
  titled: boolean;
  large: boolean;
}) {
  const t = useTranslations("chat");
  const tTools = useTranslations("chat.tools");
  const phrase = useActionPhrase();
  const argumentLabel = useArgumentLabel();
  // The Architect's agent draft is decided as a draft, not as a JSON call (#1799).
  const draft = action.tool_name === AGENT_DRAFT_TOOL ? draftArgs(action.args) : null;
  // An operator's plan is decided as the list of changes it is (#3904).
  const plan = planOf(action);
  const args = callArgs(action);
  // What the call will do in names rather than the ids below, resolved when
  // it was parked as the person the run acts for; else the one telling argument.
  const summary =
    draft === null && plan === null && !isMail(args)
      ? (approvalSummary(action.capability_tool_id, action.context, tTools, action.tool_name) ??
        callSummary(args))
      : null;
  // The whole text stands below, so a line that only starts it says nothing more.
  const repeated = summary !== null && startsOutgoing(summary, outgoingText(args));
  const summaryField = summaryArgument(args, summary);
  return (
    <div className="flex gap-3">
      {!titled && <ToolMark toolName={action.tool_name} className={large ? "size-9" : "size-7"} />}
      <div className="min-w-0 flex-1 space-y-1">
        {/* The question, in the words the step above it uses - "Search in
            Notion?" - rather than `notion_notion-search`. */}
        {!titled && (
          <p
            className={cn(
              "text-foreground",
              large ? "pt-1.5 text-base leading-6 font-semibold" : "pt-1 text-sm font-medium",
            )}
          >
            {draft !== null
              ? t("draftProposalTitle")
              : t("approvalAsk", { action: phrase(action.tool_name) })}
          </p>
        )}
        <AccountBadge account={action.account} />
        <ApprovalDelegate name={action.subagent_name} agentId={action.subagent_agent_id} />
        {/* First: a request to share a view mid-way through "publish a page"
            reads as unrelated without the reason for it. */}
        <CallReason action={action} />
        {/* The one argument that says what the call is about. A command is read
            by its characters, so it keeps a code face. */}
        {summary !== null && !repeated && (
          <p
            className={cn(
              "text-muted-foreground line-clamp-2 text-sm break-words",
              ("command" in args || "cmd" in args) && "font-mono",
            )}
            title={summary}
          >
            {summaryField === undefined ? (
              summary
            ) : (
              <>
                <span className="inline-block w-21">{argumentLabel(summaryField)}</span>
                <span className="text-foreground">{summary}</span>
              </>
            )}
          </p>
        )}
        {draft !== null ? (
          <AgentDraftProposal draft={draft} />
        ) : plan !== null ? (
          <OperatorPlanProposal plan={plan} />
        ) : (
          <ApprovalDetails
            toolName={action.tool_name}
            args={args}
            platformCall={action.platform_call}
          />
        )}
      </div>
    </div>
  );
}
