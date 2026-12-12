"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { ApprovalDetails } from "@/components/runs/approval-request";
import { Button } from "@/components/ui";
import { useTable } from "@/hooks/use-tables";
import { ApiError } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import {
  PLATFORM_PREFIX,
  planProgress,
  turnPlans,
  type OperatorPlan,
  type PlanStepProgress,
  type TurnPlan,
} from "@/lib/operator-plan";
import { toolLookupName } from "@/lib/tool-identity";
import { cn } from "@/lib/utils";
import type { ToolCall } from "@/types";

import { PlanChecklist } from "./plan-checklist";
import { platformCallError } from "./tool-results/platform-objects";

function WeeklyCost({ usd }: { usd: number | null }) {
  const t = useTranslations("chat.operatorPlan");
  const locale = useLocale();
  const money = useMoney();
  // #3959 review: an unpriced plan says so rather than reading as free or saying nothing.
  return (
    <p className="text-muted-foreground text-xs">
      {usd === null ? t("weeklyCostUnknown") : t("weeklyCost", { cost: money.cost(usd, locale) })}
    </p>
  );
}

/**
 * A plan an operator asks to have approved once (#3904), as the person deciding reads it.
 *
 * Each object with what happens to it, and - from the server, never worked out
 * here - whether approving the plan stands in for its call or the step asks
 * again when it runs: a delete, a publish, a role or a visibility change, and a
 * step whose ids wait on an earlier one always do. A covered step shows the exact
 * call approving runs unasked, as a single call's approval would: the names and
 * summaries are the model's words, the tool and its arguments are what happens.
 */
export function OperatorPlanProposal({ plan }: { plan: OperatorPlan }) {
  const t = useTranslations("chat.operatorPlan");
  return (
    <div className="space-y-2 text-sm">
      <p className="text-foreground font-medium">{plan.title}</p>
      <ol className="space-y-2">
        {plan.steps.map((step) => (
          <li key={step.number} className="flex items-start gap-2.5">
            <span className="text-muted-foreground w-4 shrink-0 pt-px text-right text-xs tabular-nums">
              {step.number}
            </span>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-baseline gap-x-1.5">
                <span className="bg-muted rounded px-1.5 py-px text-[11px] font-medium">
                  {t(`operation.${step.operation}`)}
                </span>
                <span className="text-muted-foreground text-xs">{step.kind}</span>
                <span className="text-foreground min-w-0 font-medium break-words">{step.name}</span>
              </p>
              {step.summary !== null && (
                <p className="text-muted-foreground text-[13px] leading-snug">{step.summary}</p>
              )}
              {step.tool !== null && step.covered !== null && (
                <p
                  className={cn(
                    "mt-0.5 text-xs",
                    step.covered ? "text-muted-foreground" : "text-warning-ink",
                  )}
                >
                  {t(step.covered ? "covered" : "asksAgain")}
                </p>
              )}
              {step.covered === true && step.tool !== null && step.arguments !== null && (
                <ApprovalDetails
                  toolName={PLATFORM_PREFIX + step.tool}
                  args={step.arguments}
                  platformCall
                />
              )}
            </div>
          </li>
        ))}
      </ol>
      <WeeklyCost usd={plan.weeklyCostUsd} />
    </div>
  );
}

interface CreatedTable {
  id: string;
  name: string;
  schemaVersion: number;
  updatedAt: string | null;
  /** When the create call answered: an undo archives only if nothing changed it since. */
  since: string;
}

function answer(call: ToolCall): Record<string, unknown> | null {
  let value = call.result;
  if (typeof value === "string") {
    try {
      value = JSON.parse(value) as unknown;
    } catch (error) {
      if (error instanceof SyntaxError) return null;
      throw error;
    }
  }
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** The table a completed step created, as its answer described it then. */
function createdTable({ status, call }: PlanStepProgress): CreatedTable | null {
  if (status !== "completed" || call === null) return null;
  if (toolLookupName(call) !== "agenticos_create_virtual_table") return null;
  const data = answer(call);
  if (
    typeof data?.id !== "string" ||
    typeof data.name !== "string" ||
    typeof data.schema_version !== "number" ||
    typeof data.created_at !== "string"
  ) {
    return null;
  }
  return {
    id: data.id,
    name: data.name,
    schemaVersion: data.schema_version,
    updatedAt: typeof data.updated_at === "string" ? data.updated_at : null,
    since: typeof data.updated_at === "string" ? data.updated_at : data.created_at,
  };
}

/** What an import wrote and refused, when its answer says it left rows out. */
function importShortfall(call: ToolCall): { refused: number; total: number } | null {
  if (toolLookupName(call) !== "agenticos_import_virtual_table_records") return null;
  const data = answer(call);
  if (data?.outcome !== "partial" && data?.outcome !== "refused") return null;
  const count = (value: unknown) => (typeof value === "number" ? value : 0);
  const refused = Array.isArray(data.failed) ? data.failed.length : 0;
  return { refused, total: refused + count(data.created) + count(data.updated) };
}

/** A completed call that did not do what its step said: a refusal, or an import short of rows. */
function stepFailed(call: ToolCall): boolean {
  return platformCallError(call) !== null || importShortfall(call) !== null;
}

/**
 * Archiving a table the plan created, offered while nobody has changed it since.
 *
 * "Unchanged" is the table as the create call answered it: the same schema
 * version and the same last change. What the page last read can be stale, so the
 * server checks again under the table's lock that no record, view or schema
 * change came after it, and refuses naming who changed it (#3959 review); the
 * table's own page still archives it on purpose.
 */
function TableUndo({ created }: { created: CreatedTable }) {
  const t = useTranslations("chat.operatorPlan");
  const undoRefusal = (error: unknown) => {
    if (!(error instanceof ApiError) || error.status !== 409) return t("undoFailed");
    const by = error.details?.changed_by;
    return typeof by === "string" ? t("changedBy", { name: by }) : t("changedSince");
  };
  const { table, archive } = useTable(created.id);
  if (
    table === undefined ||
    table.archived_at !== null ||
    !table.can_manage ||
    table.schema_version !== created.schemaVersion ||
    table.updated_at !== created.updatedAt
  ) {
    return null;
  }
  return (
    <li className="flex flex-wrap items-center gap-x-2 text-xs">
      <span className="text-muted-foreground min-w-0 truncate">{created.name}</span>
      <Button
        size="sm"
        variant="ghost"
        disabled={archive.isPending}
        onClick={() => archive.mutate(created.since)}
      >
        {t("archiveTable")}
      </Button>
      {archive.isError && (
        <span className="text-destructive">
          {undoRefusal(archive.error)}{" "}
          <Link
            href={ROUTES.TABLE_DETAIL(created.id)}
            className="underline-offset-2 hover:underline"
          >
            {t("openTable")}
          </Link>
        </span>
      )}
    </li>
  );
}

/**
 * The plan a turn had approved, ticked off by the calls that carried it out.
 *
 * Drawn under the answer rather than inside the planning step, because it is
 * the turn's receipt: what changed, what was reused, and that the writes ran as
 * the person under the one approval. The objects themselves are linked by the
 * cards beside it.
 */
export function TurnOperatorPlan({ calls, live }: { calls: ToolCall[]; live: boolean }) {
  return (
    <>
      {turnPlans(calls).map((proposed) => (
        <PlanReceipt key={proposed.call.id} proposed={proposed} live={live} />
      ))}
    </>
  );
}

/** One approved plan's receipt: its steps ticked off by the calls that carried them out. */
function PlanReceipt({ proposed, live }: { proposed: TurnPlan; live: boolean }) {
  const t = useTranslations("chat.operatorPlan");
  const approvalId = proposed.call.approval_id ?? null;
  const progress = planProgress(proposed.plan, proposed.after, stepFailed, approvalId);
  /** Why a step stopped: its call's refusal, the rows an import left out, or its error. */
  const stopReason = ({ status, call }: PlanStepProgress): string | null => {
    if (status !== "blocked" || call === null) return null;
    const refusal = platformCallError(call);
    if (refusal !== null) return refusal;
    const shortfall = importShortfall(call);
    if (shortfall !== null) return t("rowsRefused", shortfall);
    return typeof call.result === "string" ? (call.result.trim().split("\n", 1)[0] ?? null) : null;
  };
  const created = progress.flatMap((item) => {
    const table = createdTable(item);
    return table === null ? [] : [table];
  });
  const stopped = progress.flatMap((item) => {
    const reason = stopReason(item);
    return reason === null ? [] : [{ name: item.step.name, reason }];
  });
  // How each finished write was let run, as the transcript records it (#3959
  // review): said for them all only when it is true of them all.
  const ran = progress.flatMap(({ status, call }) =>
    status === "completed" && call !== null ? [call] : [],
  );
  const underPlan = ran.filter(
    (call) =>
      approvalId !== null && call.decided_via === "plan" && call.plan_approval_id === approvalId,
  ).length;
  return (
    <section
      aria-label={t("receipt")}
      className="border-foreground/10 bg-muted/20 max-w-2xl space-y-2 rounded-xl border p-3"
    >
      <p className="text-foreground text-sm font-medium">{proposed.plan.title}</p>
      <PlanChecklist
        live={live}
        steps={progress.map(({ step, status }) => ({
          id: String(step.number),
          content:
            step.operation === "reuse"
              ? t("reused", { kind: step.kind, name: step.name })
              : t("step", {
                  operation: t(`operation.${step.operation}`),
                  kind: step.kind,
                  name: step.name,
                }),
          status,
        }))}
      />
      {stopped.map(({ name, reason }) => (
        <p key={name} role="status" className="text-warning-ink text-xs">
          {t("stopped", { name, reason })}
        </p>
      ))}
      {!live && created.length > 0 && (
        <ul aria-label={t("undo")} className="space-y-1">
          {created.map((table) => (
            <TableUndo key={table.id} created={table} />
          ))}
        </ul>
      )}
      {underPlan > 0 && (
        <p className="text-muted-foreground text-xs">
          {underPlan === ran.length
            ? t("actedAsYou")
            : t("partlyUnderPlan", { count: underPlan, total: ran.length })}
        </p>
      )}
      <WeeklyCost usd={proposed.plan.weeklyCostUsd} />
    </section>
  );
}
