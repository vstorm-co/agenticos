"use client";

import { useDeferredValue, useId, useState, type ReactNode } from "react";
import Link from "next/link";
import { CircleAlert, FileText, GitCompare, Undo2, UserCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { HeldRow, UndoAnswer, useHeldAnswer, type HeldAnswer } from "@/components/runs/held-answer";
import { RejectionFeedback } from "@/components/runs/rejection-feedback";
import { LoadingState } from "@/components/states";
import { SwipeToDecide } from "@/components/ui/swipe-to-decide";
import { Badge, Button, LineDiff, ListCard, MarkdownEditor, Textarea } from "@/components/ui";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { PageNavigation } from "@/components/ui/pagination-bar";
import { useWorkflowApprovals } from "@/hooks";
import { ROUTES } from "@/lib/constants";
import { DIALOG_BODY, DIALOG_BROAD, DIALOG_COLUMN } from "@/lib/dialog-sizes";
import { haptic } from "@/lib/mobile/haptics";
import { cn, formatDate } from "@/lib/utils";
import { WORKFLOW_APPROVAL_PAGE_SIZE } from "@/lib/workflows/approvals-api";
import { MAX_PROPOSAL_CHARS, type WorkflowApprovalRead } from "@/lib/workflows/types";
import { useAuthStore } from "@/stores/auth-store";

import styles from "./approval-row.module.css";

/**
 * The workflow steps waiting on a person: what each asks, from which workflow,
 * and the two buttons that answer it.
 *
 * Beside the tool approvals rather than inside their table: a step asks a
 * question in its own words and has no tool or arguments, and deciding it
 * wakes a workflow run. A confirmed empty queue leaves the tool queue in view.
 */
export function WorkflowApprovalsCard() {
  const t = useTranslations("pages.runs");
  const [page, setPage] = useState(0);
  // Activity already reads page one for its count. Keep it as the pager's
  // source so a loading or failed next page cannot hide the way back.
  const first = useWorkflowApprovals();
  const later = useWorkflowApprovals({
    enabled: page > 0,
    skip: page * WORKFLOW_APPROVAL_PAGE_SIZE,
  });
  const current = page === 0 ? first : later;
  const { total, decide } = first;
  const pageCount = Math.max(1, Math.ceil(total / WORKFLOW_APPROVAL_PAGE_SIZE));
  const error = current.error ?? first.error;
  if (page >= pageCount && !first.isLoading && !first.error) setPage(pageCount - 1);

  if (total === 0 && !error) return null;

  return (
    <ListCard title={t("stepApprovalsTitle")} contentClassName="space-y-2 pt-0">
      {error && (
        <div className="flex flex-wrap items-center justify-between gap-3 py-3">
          <p role="alert" className="flex min-w-0 items-center gap-2 text-sm">
            <CircleAlert className="text-destructive size-4 shrink-0" aria-hidden />
            {t("queueCouldNotBeRead")}
          </p>
          <Button
            size="sm"
            variant="outline"
            loading={current.isFetching || first.isFetching}
            onClick={() => {
              void first.refetch();
              if (page > 0) void later.refetch();
            }}
          >
            {t("tryAgain")}
          </Button>
        </div>
      )}
      {current.isLoading && <LoadingState variant="skeleton-list" rows={2} className="p-3" />}
      {current.approvals.map((approval) => (
        <StepApprovalRow
          key={approval.id}
          approval={approval}
          deciding={decide.isPending}
          onDecide={(approved, final, choice, note) =>
            decide.mutate({ id: approval.id, approved, final, choice, note })
          }
        />
      ))}
      {pageCount > 1 && (
        <div className="px-3 py-2">
          <PageNavigation
            page={page}
            pageCount={pageCount}
            hasNext={page < pageCount - 1}
            isLoading={current.isLoading}
            onPage={setPage}
          />
        </div>
      )}
    </ListCard>
  );
}

/** What one waiting step may be answered with, the same wherever it is drawn. */
export interface StepDecision {
  answer: HeldAnswer;
  decide: (approved: boolean, final?: string, choice?: string, note?: string) => void;
  draft: string;
  setDraft: (draft: string) => void;
  /** What goes with an approval: the edit, when there is one, whichever button is pressed. */
  edit: string | undefined;
  hasProposal: boolean;
  named: boolean;
  notYours: boolean;
  deciding: boolean;
  approveDisabled: boolean;
}

/**
 * The draft lives in state keyed by the approval: the queue is read again every
 * half minute, and a refetch must never overwrite what the approver is typing.
 */
export function useStepDecision(
  approval: WorkflowApprovalRead,
  deciding: boolean,
  onDecide: StepDecision["decide"],
): StepDecision {
  const answer = useHeldAnswer(deciding);
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const original = approval.proposal ?? "";
  const [draft, setDraft] = useState(original);
  const named = approval.approver_user_ids.length > 0;
  const notYours =
    approval.can_decide === undefined
      ? named && (userId === null || !approval.approver_user_ids.includes(userId))
      : !approval.can_decide;
  const unsendable = draft.trim() === "" || draft.length > MAX_PROPOSAL_CHARS;
  return {
    answer,
    decide: (...given) => answer.hold(given[0], () => onDecide(...given)),
    draft,
    setDraft,
    edit: approval.editable && draft !== original ? draft : undefined,
    hasProposal: approval.editable || approval.proposal !== null,
    named,
    notYours,
    deciding,
    approveDisabled: deciding || notYours || (approval.editable && unsendable),
  };
}

/** The same three places in a row and in the dialog: the yes, the no, the note. */
function StepAnswers({
  approval,
  step,
  listed,
}: {
  approval: WorkflowApprovalRead;
  step: StepDecision;
  listed: boolean;
}) {
  const t = useTranslations("pages.runs");
  const { approveDisabled, deciding, decide, edit, notYours } = step;
  return (
    <>
      {approval.choices.length > 0 ? (
        approval.choices.map((choice) => (
          <Button
            key={choice.id}
            size="sm"
            disabled={approveDisabled}
            onClick={() => {
              haptic("success");
              decide(true, edit, choice.id);
            }}
          >
            {choice.label}
          </Button>
        ))
      ) : (
        <Button
          size="sm"
          disabled={approveDisabled}
          onClick={() => {
            haptic("success");
            decide(true, edit);
          }}
        >
          {t("approve")}
        </Button>
      )}
      <Button
        size="sm"
        variant="secondary"
        disabled={deciding || notYours}
        onClick={() => {
          haptic("warning");
          decide(false);
        }}
      >
        {t("reject")}
      </Button>
      {!notYours && (
        <RejectionFeedback
          requests={[{ id: approval.id }]}
          disabled={deciding}
          onReject={([note]) => decide(false, undefined, undefined, note)}
          compact={listed}
        />
      )}
    </>
  );
}

/** The text a step asks about, read and edited in full before it is decided. */
export function StepProposalDialog({
  approval,
  step,
  children,
}: {
  approval: WorkflowApprovalRead;
  step: StepDecision;
  /** The button that opens it. */
  children: ReactNode;
}) {
  const t = useTranslations("pages.runs");
  const original = approval.proposal ?? "";
  const heading = approval.proposal_label ?? t("stepApprovalProposal");
  return (
    <Dialog>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className={cn(DIALOG_BROAD, DIALOG_COLUMN)} dismissible={!step.deciding}>
        <DialogHeader>
          <DialogTitle tabIndex={-1} data-initial-focus>
            {approval.title}
          </DialogTitle>
          <DialogDescription>{approval.workflow_name}</DialogDescription>
        </DialogHeader>
        <div className={cn(DIALOG_BODY, "space-y-4")}>
          {approval.details !== null && (
            <p className="text-foreground/80 text-sm break-words whitespace-pre-wrap">
              {approval.details}
            </p>
          )}
          {step.notYours && (
            <p className="text-muted-foreground text-xs">{t("stepApprovalNotYours")}</p>
          )}
          {approval.editable ? (
            <WorkflowProposalEditor
              heading={heading}
              format={approval.proposal_format}
              original={original}
              draft={step.draft}
              onDraftChange={step.setDraft}
              disabled={step.notYours}
            />
          ) : (
            <div className="space-y-1">
              <h3 className="text-sm font-medium">{heading}</h3>
              {approval.proposal_format === "markdown" ? (
                <MarkdownContent content={original} inertImages />
              ) : (
                <p className="text-foreground/80 text-sm break-words whitespace-pre-wrap">
                  {original}
                </p>
              )}
            </div>
          )}
        </div>
        <DialogFooter>
          <StepAnswers approval={approval} step={step} listed={false} />
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** One waiting step, on a card of its own. */
export function StepApprovalRow({
  approval,
  deciding,
  onDecide,
  className,
}: {
  className?: string;
  approval: WorkflowApprovalRead;
  deciding: boolean;
  /** Called once the answer can no longer be undone. */
  onDecide: (approved: boolean, final?: string, choice?: string, note?: string) => void;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const titleId = useId();
  const step = useStepDecision(approval, deciding, onDecide);
  const { answer, approveDisabled, decide, edit, hasProposal, named, notYours } = step;

  return (
    <HeldRow answer={answer}>
      <SwipeToDecide
        onApprove={() => decide(true, edit)}
        onReject={() => decide(false)}
        approveLabel={t("approve")}
        rejectLabel={t("reject")}
        disabled={deciding || notYours || answer.held !== null}
        // Which choice a swipe would take is not a guess to make.
        rejectOnly={approveDisabled || approval.choices.length > 0}
        className={cn(
          styles.card,
          "bg-card @container/approval flex flex-col gap-3 rounded-2xl border px-4 py-3.5",
          className,
        )}
      >
        <div className={cn("grid gap-3", styles.body)} data-approval-body>
          <div className="relative min-w-0 space-y-0.5 ps-12">
            <span
              aria-hidden
              className="bg-muted text-muted-foreground absolute start-0 top-0 grid size-9 place-items-center rounded-full"
            >
              <UserCheck className="size-4" />
            </span>
            <p id={titleId} className="text-sm leading-5 font-medium break-words">
              {approval.title}
            </p>
            {approval.details !== null && (
              <p
                className={cn(
                  "text-foreground/80 text-sm break-words whitespace-pre-wrap",
                  hasProposal && "line-clamp-2",
                )}
              >
                {approval.details}
              </p>
            )}
            <div className="text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
              <Link
                href={ROUTES.WORKFLOW_RUN_DETAIL(approval.workflow_id, approval.workflow_run_id)}
                className="hover:text-foreground underline-offset-2 hover:underline"
              >
                {approval.workflow_name}
              </Link>
              <span>{formatDate(approval.created_at, locale)}</span>
              {approval.expires_at !== null && (
                <span>
                  {t("stepApprovalExpires", { at: formatDate(approval.expires_at, locale) })}
                </span>
              )}
              {named && (
                <Badge variant="outline">
                  {t("stepApprovalNamed", { count: approval.approver_user_ids.length })}
                </Badge>
              )}
            </div>
          </div>
          <div className={styles.actions} data-approval-actions>
            {answer.held !== null ? (
              <UndoAnswer answer={answer} />
            ) : hasProposal ? (
              <StepProposalDialog approval={approval} step={step}>
                <Button size="sm" variant="outline" aria-describedby={titleId}>
                  <FileText aria-hidden />
                  {t("stepApprovalReview")}
                </Button>
              </StepProposalDialog>
            ) : (
              <StepAnswers approval={approval} step={step} listed />
            )}
          </div>
        </div>
        {!hasProposal && notYours && (
          <p className="text-muted-foreground text-xs">{t("stepApprovalNotYours")}</p>
        )}
      </SwipeToDecide>
    </HeldRow>
  );
}

function WorkflowProposalEditor({
  heading,
  format,
  original,
  draft,
  onDraftChange,
  disabled,
}: {
  heading: string;
  format: WorkflowApprovalRead["proposal_format"];
  original: string;
  draft: string;
  onDraftChange: (draft: string) => void;
  disabled: boolean;
}) {
  const t = useTranslations("pages.runs");
  const common = useTranslations("common");
  const ui = useTranslations("ui");
  const headingId = useId();
  const [editing, setEditing] = useState(false);
  const [showChanges, setShowChanges] = useState(false);
  // The diff is quadratic in the lines, so it may lag a keystroke behind the editor.
  const shownDraft = useDeferredValue(draft);
  const markdown = format === "markdown";

  return (
    <div className="min-w-0 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h3 id={headingId} className="text-sm font-medium">
          {heading}
        </h3>
        {markdown && !disabled && (
          <Button size="sm" variant="outline" onClick={() => setEditing((value) => !value)}>
            {editing ? ui("preview") : common("edit")}
          </Button>
        )}
      </div>
      {markdown ? (
        editing ? (
          <MarkdownEditor
            value={draft}
            onChange={onDraftChange}
            label={heading}
            mode="source"
            rows={12}
            disabled={disabled}
            inertImages
          />
        ) : (
          <div role="region" aria-label={ui("labelPreview", { label: heading })}>
            <MarkdownContent content={draft} inertImages />
          </div>
        )
      ) : (
        <Textarea
          aria-labelledby={headingId}
          value={draft}
          onChange={(event) => onDraftChange(event.target.value)}
          rows={8}
          disabled={disabled}
        />
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <p
          className={cn(
            "text-xs",
            draft.length > MAX_PROPOSAL_CHARS ? "text-destructive" : "text-muted-foreground",
          )}
        >
          {t("stepApprovalLength", { count: draft.length, max: MAX_PROPOSAL_CHARS })}
        </p>
        {draft.trim() === "" && !disabled && (
          <p className="text-muted-foreground text-xs">{t("stepApprovalEmpty")}</p>
        )}
        <Button
          size="sm"
          variant="ghost"
          disabled={disabled || draft === original}
          onClick={() => onDraftChange(original)}
        >
          <Undo2 className="h-4 w-4" />
          {t("stepApprovalRestore")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-expanded={showChanges}
          onClick={() => setShowChanges((shown) => !shown)}
        >
          <GitCompare className="h-4 w-4" />
          {showChanges ? t("stepApprovalHideChanges") : t("stepApprovalShowChanges")}
        </Button>
      </div>
      {showChanges && (
        <LineDiff
          before={original}
          after={shownDraft}
          identicalLabel={t("stepApprovalNoChanges")}
          unchangedLabel={(count) => t("stepApprovalUnchangedLines", { count })}
          tooLongLabel={t("stepApprovalDiffTooLong")}
        />
      )}
    </div>
  );
}

const DECISION_TONE: Record<string, string> = {
  approved: "bg-success/10 text-success",
  rejected: "bg-destructive/10 text-destructive",
};

const DECISION_LABEL: Record<string, string> = {
  approved: "decisionApproved",
  rejected: "decisionRejected",
  expired: "decisionExpired",
};

/** One workflow step's request somebody already answered, or that lapsed, as a line of the record. */
export function DecidedWorkflowApproval({ approval }: { approval: WorkflowApprovalRead }) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const labelKey = DECISION_LABEL[approval.status];
  const chosen = approval.choices.find((choice) => choice.id === approval.choice);

  return (
    <li className="px-6 py-3">
      <div className="flex items-center gap-3">
        <UserCheck className="text-muted-foreground size-5 shrink-0" aria-hidden />
        <Link
          href={ROUTES.WORKFLOW_RUN_DETAIL(approval.workflow_id, approval.workflow_run_id)}
          className="min-w-0 flex-1 truncate text-sm hover:underline"
        >
          <span className="font-medium">{approval.workflow_name}</span>
          <span className="text-muted-foreground"> · </span>
          {approval.title}
        </Link>
        <span
          className={cn(
            "shrink-0 rounded-full px-2 py-0.5 text-xs font-medium",
            DECISION_TONE[approval.status] ?? "bg-muted text-muted-foreground",
          )}
        >
          {labelKey ? t(labelKey) : approval.status}
        </span>
        {approval.choice !== null && (
          <Badge variant="outline">{chosen?.label ?? approval.choice}</Badge>
        )}
        {approval.edited && <Badge variant="outline">{t("stepApprovalEdited")}</Badge>}
      </div>
      {approval.note !== null && (
        <p className="text-foreground/80 mt-1 pl-8 text-sm break-words whitespace-pre-wrap">
          {approval.note}
        </p>
      )}
      <p className="text-muted-foreground mt-1 pl-8 text-xs">
        {formatDate(approval.decided_at ?? approval.created_at, locale)}
      </p>
    </li>
  );
}
