"use client";

import type { ReactNode } from "react";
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

/** The longest value a question quotes; a longer one is read below it instead. */
const QUOTED = 60;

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
  const cell = call?.tool === "update" && call.values !== null ? Object.keys(call.values) : [];
  return (
    <div className="flex gap-3">
      {marked && <ToolMark toolName={action.tool_name} className="size-9" />}
      {call !== null && table !== null && cell.length === 1 ? (
        <CellQuestion action={action} call={call} table={table} columnId={cell[0]!} meta={meta} />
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
 * "Change State of Lumena from New to In progress?": the cell as it is now, read
 * by the person deciding, beside the one the call would write.
 */
function CellQuestion({
  action,
  call,
  table,
  columnId,
  meta,
}: {
  action: ActionRequest;
  meta?: ReactNode;
  call: TableCall;
  table: TableRead;
  columnId: string;
}) {
  const t = useTranslations("chat.approvals");
  const text = useCellText();
  const recordText = useRecordText();
  const record = useCallRecord(call);
  const column = table.columns.find((candidate) => candidate.id === columnId);
  const title = titleColumn(table.columns);
  if (record === null || column === undefined) return <PlainQuestion action={action} meta={meta} />;
  const name = title === null ? "" : recordText(title, record);
  const from = recordText(column, record);
  const to = text(column, call.values?.[columnId] ?? null);
  // A question quotes what fits in it: a paragraph, or a record without a
  // title, reads better as the labelled lines of the general card.
  if (name === "" || [name, from, to].some((value) => value.length > QUOTED))
    return <PlainQuestion action={action} meta={meta} />;
  return (
    <div className="min-w-0 flex-1 space-y-0.5">
      <p className={cn(QUESTION, meta ? "text-sm font-medium" : "text-[15px] font-semibold")}>
        {t("cell.ask", {
          column: column.label,
          record: writtenOut(name),
          hadValue: from === "" ? "no" : "yes",
          from: writtenOut(from),
          hasValue: to === "" ? "no" : "yes",
          to: writtenOut(to),
        })}
      </p>
      {meta}
      <p className="text-muted-foreground text-[13px]">{t("cell.where", { table: table.name })}</p>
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
      <p className={cn(QUESTION, meta ? "text-sm font-medium" : "text-[15px] font-semibold")}>
        {t("approvalAsk", { action: phrase(action.tool_name) })}
      </p>
      {meta ?? <AccountBadge account={action.account} />}
      <CallReason action={action} />
      {summary !== null && (
        <p className="text-muted-foreground line-clamp-2 text-[13px] break-words" title={summary}>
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
