"use client";

import type { ReactNode } from "react";
import { ArrowRight } from "lucide-react";
import { useTranslations } from "next-intl";

import { AccountBadge, ApprovalDetails, ToolMark } from "@/components/runs/approval-request";
import { useActionPhrase } from "@/hooks/use-approval-action";
import { approvalSummary } from "@/lib/agent-step-captions";
import { callSummary } from "@/lib/approval-view";
import { writtenOut } from "@/lib/hidden-characters";
import { parseTableCall, titleColumn, type TableCall } from "@/lib/table-tool-calls";
import { cn } from "@/lib/utils";
import type { ActionRequest } from "@/types";
import type { TableRead } from "@/types/tables";

import {
  useCallRecord,
  useCallTable,
  useCellText,
  useRecordText,
} from "./tool-results/table-call-data";

/** More changed cells than this are read in the details instead. */
const CHANGES = 5;

const QUESTION = "leading-5 wrap-anywhere";

/** One write a person can take back: the question and where it lands, with the rest folded. */
export function SmallRequest({
  action,
  meta,
  marked = true,
}: {
  action: ActionRequest;
  /** Who asks and when, where the card is a row of a list. */
  meta?: ReactNode;
  /** Whether the tool's mark leads; a row that starts with the agent's face has one already. */
  marked?: boolean;
}) {
  const call = parseTableCall(action.tool_name, action.args);
  const table = useCallTable(call);
  const cells = call?.tool === "update" && call.values !== null ? Object.keys(call.values) : [];
  return (
    <div className="flex gap-3">
      {marked && <ToolMark toolName={action.tool_name} className="size-9" />}
      {call !== null && table !== null && cells.length > 0 && cells.length <= CHANGES ? (
        <CellQuestion action={action} call={call} table={table} columnIds={cells} meta={meta} />
      ) : (
        <PlainQuestion action={action} meta={meta} />
      )}
    </div>
  );
}

/** The arguments without the agent's reason, which a card shows as the agent's words. */
export function callArgs(action: ActionRequest): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(action.args ?? {}).filter(([name]) => name !== "reason"),
  );
}

/** Why the agent asks, in its own words and marked as such: it is the model's claim. */
export function CallReason({ action }: { action: ActionRequest }) {
  const t = useTranslations("chat");
  const reason = action.args?.reason;
  if (typeof reason !== "string" || reason === "") return null;
  return (
    <p className="text-sm leading-relaxed">
      <span className="text-muted-foreground text-xs font-medium">{t("approvalAgentSays")} </span>
      <bdi dir="auto" className="[unicode-bidi:plaintext]">
        {writtenOut(reason)}
      </bdi>
    </p>
  );
}

/**
 * "Change Lumena?" and each cell as it is now, read by the person deciding,
 * beside the one the call would write.
 */
function CellQuestion({
  action,
  call,
  table,
  columnIds,
  meta,
}: {
  action: ActionRequest;
  meta?: ReactNode;
  call: TableCall;
  table: TableRead;
  columnIds: string[];
}) {
  const t = useTranslations("chat.approvals");
  const text = useCellText();
  const recordText = useRecordText();
  const record = useCallRecord(call);
  const title = titleColumn(table.columns);
  const columns = table.columns.filter((column) => columnIds.includes(column.id));
  if (record === null || columns.length !== columnIds.length)
    return <PlainQuestion action={action} meta={meta} />;
  const name = title === null ? "" : recordText(title, record);
  if (name === "") return <PlainQuestion action={action} meta={meta} />;
  return (
    <div className="min-w-0 flex-1 space-y-1.5">
      <p className={cn(QUESTION, meta ? "text-sm font-medium" : "text-base font-semibold")}>
        {t("cell.change", { record: writtenOut(name) })}
      </p>
      {meta}
      <dl className="space-y-1 text-sm">
        {columns.map((column) => (
          <CellChange
            key={column.id}
            label={column.label}
            from={writtenOut(recordText(column, record))}
            to={writtenOut(text(column, call.values?.[column.id] ?? null))}
          />
        ))}
      </dl>
      <p className="text-muted-foreground text-sm">{t("cell.where", { table: table.name })}</p>
      <CallReason action={action} />
      <ApprovalDetails
        toolName={action.tool_name}
        args={callArgs(action)}
        platformCall={action.platform_call}
        named
      />
    </div>
  );
}

/** One cell before and after: the value that goes, struck through, and the one that comes. */
export function CellChange({ label, from, to }: { label: string; from: string; to: string }) {
  const t = useTranslations("chat.approvals.cell");
  return (
    <div className="flex min-w-0 flex-wrap items-baseline gap-x-2">
      <dt className="text-muted-foreground w-28 shrink-0 truncate" title={label}>
        {label}
      </dt>
      <dd className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2 wrap-anywhere">
        {from !== "" && (
          <>
            <del className="text-muted-foreground line-clamp-3">
              <span className="sr-only">{t("before")} </span>
              {from}
            </del>
            <ArrowRight
              className="text-muted-foreground size-3.5 shrink-0 self-center"
              aria-hidden
            />
          </>
        )}
        <ins className="line-clamp-3 font-medium no-underline">
          <span className="sr-only">{t("after")} </span>
          {to === "" ? t("empty") : to}
        </ins>
      </dd>
    </div>
  );
}

function PlainQuestion({ action, meta }: { action: ActionRequest; meta?: ReactNode }) {
  const t = useTranslations("chat");
  const tTools = useTranslations("chat.tools");
  const phrase = useActionPhrase();
  const args = callArgs(action);
  const summary =
    approvalSummary(action.capability_tool_id, action.context, tTools, action.tool_name) ??
    callSummary(args);
  return (
    <div className="min-w-0 flex-1 space-y-0.5">
      <p className={cn(QUESTION, meta ? "text-sm font-medium" : "text-base font-semibold")}>
        {t("approvalAsk", { action: phrase(action.tool_name) })}
      </p>
      {meta ?? <AccountBadge account={action.account} />}
      <CallReason action={action} />
      {summary !== null && (
        <p className="text-muted-foreground line-clamp-2 text-sm break-words" title={summary}>
          {summary}
        </p>
      )}
      <ApprovalDetails
        toolName={action.tool_name}
        args={args}
        platformCall={action.platform_call}
      />
    </div>
  );
}
