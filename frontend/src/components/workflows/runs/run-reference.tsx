"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { CopyButton } from "@/components/chat/copy-button";
import { ROUTES } from "@/lib/constants";
import { getPathname } from "@/lib/locale-navigation";
import type { WorkflowRunRead, WorkflowRunReference } from "@/lib/workflows/types";

export function shortRunId(runId: string): string {
  return runId.slice(0, 8);
}

function RunLink({
  workflowId,
  runId,
  children,
}: {
  workflowId: string;
  runId: string;
  children: ReactNode;
}) {
  const locale = useLocale();
  return (
    <Link
      className="text-foreground touch:min-h-8 inline-flex items-center wrap-anywhere underline underline-offset-4"
      href={getPathname({ href: ROUTES.WORKFLOW_RUN_DETAIL(workflowId, runId), locale })}
      prefetch={false}
      title={runId}
      onClick={(event) => event.stopPropagation()}
    >
      {children}
    </Link>
  );
}

export function RunIdentity({ runId, workflowId }: { runId: string; workflowId?: string }) {
  const t = useTranslations("pages.workflows");
  const id = shortRunId(runId);
  const code = <code title={runId}>{id}</code>;
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      {workflowId ? (
        <RunLink workflowId={workflowId} runId={runId}>
          {code}
        </RunLink>
      ) : (
        <>
          <span className="text-muted-foreground text-xs">{t("runColumns.id")}</span>
          {code}
        </>
      )}
      <CopyButton
        text={runId}
        label={t("runCopyId", { id })}
        className="touch:size-8 shrink-0 opacity-100"
      />
    </span>
  );
}

export function RunRetryReference({ runId, workflowId }: { runId: string; workflowId: string }) {
  const t = useTranslations("pages.workflows");
  return t.rich("runRetryOf", {
    id: t("runTitle", { id: shortRunId(runId) }),
    run: (label) => (
      <RunLink workflowId={workflowId} runId={runId}>
        {label}
      </RunLink>
    ),
  });
}

/** Where a reused step really ran: a link to that earlier run. */
export function RunReusedReference({ runId, workflowId }: { runId: string; workflowId: string }) {
  const t = useTranslations("pages.workflows");
  return t.rich("runReusedFrom", {
    id: t("runTitle", { id: shortRunId(runId) }),
    run: (label) => (
      <RunLink workflowId={workflowId} runId={runId}>
        {label}
      </RunLink>
    ),
  });
}

type SourceRun = Omit<WorkflowRunReference, "workflow_name"> & { workflow_name?: string };

export function RunSource({
  run,
  reference = run.causing_run,
  describeTrigger = false,
}: {
  run: WorkflowRunRead;
  reference?: SourceRun | null;
  describeTrigger?: boolean;
}) {
  const t = useTranslations("pages.workflows");
  if (run.retry_of_run_id !== null && run.causation_run_id === null) {
    return <RunRetryReference workflowId={run.workflow_id} runId={run.retry_of_run_id} />;
  }
  const trigger = t(`trigger.${run.triggered_by}`);
  if (!reference) return describeTrigger ? t("runStartedBy", { trigger }) : trigger;

  const cause = run.triggered_by;
  const kind = cause === "workflow_call" || cause === "workflow_failed" ? cause : "other";
  const id = shortRunId(reference.run_id);
  const name = reference.workflow_name
    ? `${reference.workflow_name} · ${id}`
    : t("runTitle", { id });
  return t.rich(`runCausedBy.${kind}`, {
    name,
    trigger,
    run: (label) => (
      <RunLink workflowId={reference.workflow_id} runId={reference.run_id}>
        {label}
      </RunLink>
    ),
  });
}
