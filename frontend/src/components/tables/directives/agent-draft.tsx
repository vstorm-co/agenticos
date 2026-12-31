"use client";

import { Spinner } from "@/components/ui/spinner";
import { createContext, useId, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { MarkdownContent } from "@/components/chat/markdown-content";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
  NativeSelect,
  Textarea,
} from "@/components/ui";
import { useAgents } from "@/hooks/use-agents";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { askForRecordDraft, getRunRequest } from "@/lib/tables-api";
import type { Agent } from "@/types/agents";
import type { RunRequestRead } from "@/types/tables";

const MAX_INSTRUCTION = 2000;
const POLL_MS = 1500;
const PENDING: ReadonlySet<RunRequestRead["status"]> = new Set(["queued", "running"]);

/**
 * The record whose document an agent may be asked to write into, and how a
 * person's acceptance is written: provided only where the person may edit it.
 */
export interface RecordDraftTargetValue {
  tableId: string;
  recordId: string;
  accept: (columnId: string, value: string, runId: string) => void;
}

export const RecordDraftTarget = createContext<RecordDraftTargetValue | null>(null);

/**
 * An agent the reader may ask to write in a record: a published working agent
 * they may run. One shown that they cannot run is refused only once asked
 * (#3959 review), so the draft and a comment's ask offer the same agents.
 */
export function writesInTables(agent: Agent): boolean {
  return agent.status === "published" && (agent.kind ?? "agent") === "agent" && agent.can_run;
}

/**
 * Ask an agent to write into a record's document, then insert or discard what it wrote.
 *
 * The run is the person's own, with the record given to the agent as data; its
 * answer is shown here and nothing reaches the document until it is inserted.
 */
export function AgentDraftDialog({
  tableId,
  recordId,
  onAccept,
  onClose,
  editorId,
}: {
  tableId: string;
  recordId: string;
  onAccept: (markdown: string, runId: string) => void;
  onClose: () => void;
  /** The editor that opened it: focus moving here stays within its edit. */
  editorId?: string;
}) {
  const t = useTranslations("tables.directives.draft");
  const tErrors = useTranslations("errors");
  const tCommon = useTranslations("common");
  const id = useId();
  const { agents, isLoading } = useAgents();
  const runnable = agents.filter(writesInTables);
  const [agentId, setAgentId] = useState("");
  const [instruction, setInstruction] = useState("");
  const [requestId, setRequestId] = useState<string | null>(null);
  const chosen = runnable.find((agent) => agent.id === agentId) ?? runnable[0];
  const ask = useMutation({
    mutationFn: () =>
      askForRecordDraft(tableId, recordId, {
        agent_id: chosen?.id ?? "",
        instruction: instruction.trim(),
      }),
    onSuccess: (queued) => setRequestId(queued.id),
  });
  const run = useQuery({
    queryKey: qk.tables.agentRun(tableId, recordId, requestId ?? ""),
    queryFn: () => getRunRequest(requestId ?? ""),
    enabled: requestId !== null,
    refetchInterval: (query) =>
      query.state.status === "error" || (query.state.data && !PENDING.has(query.state.data.status))
        ? false
        : POLL_MS,
  });
  const answer = run.data;
  // The request was taken but its status could not be read: not a run still
  // writing, and not one that failed - the read is offered again, the ask is not.
  const readFailed = requestId !== null && run.isError;
  const pending =
    ask.isPending || (requestId !== null && !readFailed && (!answer || PENDING.has(answer.status)));
  // A run stopped by its budget or a guardrail completes its request, not its answer.
  const output =
    answer?.status === "completed" && answer.result?.status === "completed"
      ? answer.result.output.trim()
      : undefined;
  const ready = output !== undefined && output !== "" && answer?.result != null;
  const failed =
    ask.isError || run.isError || (answer !== undefined && !PENDING.has(answer.status) && !ready);
  const problem = ask.isError
    ? getErrorMessage(ask.error, tErrors)
    : run.isError
      ? getErrorMessage(run.error, tErrors)
      : answer?.result?.status === "completed"
        ? t("empty")
        : (answer?.error ?? t("failed"));
  const again = () => {
    setRequestId(null);
    ask.reset();
  };
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-xl" data-editor-for={editorId}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("note")}</DialogDescription>
        </DialogHeader>
        {ready && answer.result ? (
          <section
            aria-label={t("suggestion", { agent: chosen?.name ?? "" })}
            className="space-y-2"
          >
            <p className="text-muted-foreground text-xs">
              {t("suggestion", { agent: chosen?.name ?? "" })}
            </p>
            <div className="bg-muted/40 max-h-96 overflow-auto rounded-lg border px-4 py-3">
              <MarkdownContent content={output} />
            </div>
          </section>
        ) : pending ? (
          <p role="status" className="text-muted-foreground flex items-center gap-2 py-6 text-sm">
            <Spinner className="size-4" aria-hidden />
            {t("writing", { agent: chosen?.name ?? "" })}
          </p>
        ) : readFailed ? (
          <p role="alert" className="text-destructive-ink py-6 text-sm">
            {problem}
          </p>
        ) : (
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor={`${id}-agent`}>{t("agent")}</Label>
              {runnable.length || isLoading ? (
                <NativeSelect
                  id={`${id}-agent`}
                  value={chosen?.id ?? ""}
                  disabled={isLoading}
                  onChange={(event) => setAgentId(event.target.value)}
                >
                  {runnable.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}
                    </option>
                  ))}
                </NativeSelect>
              ) : (
                <p id={`${id}-agent`} className="text-muted-foreground text-sm">
                  {t("noAgents")}
                </p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor={`${id}-instruction`}>{t("instruction")}</Label>
              <Textarea
                id={`${id}-instruction`}
                value={instruction}
                maxLength={MAX_INSTRUCTION}
                rows={4}
                placeholder={t("instructionPlaceholder")}
                onChange={(event) => setInstruction(event.target.value)}
              />
            </div>
            {failed && (
              <p role="alert" className="text-destructive-ink text-sm">
                {problem}
              </p>
            )}
          </div>
        )}
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            {t("discard")}
          </Button>
          {ready && answer.result ? (
            <>
              <Button variant="outline" onClick={again}>
                {t("again")}
              </Button>
              <Button onClick={() => answer.result && onAccept(output, answer.result.run_id)}>
                {t("accept")}
              </Button>
            </>
          ) : readFailed ? (
            <Button disabled={run.isFetching} onClick={() => void run.refetch()}>
              {tCommon("retry")}
            </Button>
          ) : (
            !pending && (
              <Button
                disabled={!chosen || !instruction.trim()}
                onClick={() => {
                  if (failed) again();
                  ask.mutate();
                }}
              >
                {t("ask")}
              </Button>
            )
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
