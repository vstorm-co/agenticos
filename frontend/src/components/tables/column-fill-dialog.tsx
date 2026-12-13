"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { AgentSelect } from "@/components/agents/agent-select";
import { useMoney } from "@/components/providers/currency-provider";
import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
  Textarea,
} from "@/components/ui";
import { useFillControls, useFillEstimate } from "@/hooks/use-column-fill";
import { useEveryAgent } from "@/hooks/use-eval-runs";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import type { ColumnDef, ColumnFillInput, FillMode, TableRead } from "@/types/tables";

import { fillInput } from "./column-inputs";

const MAX_READS = 20;
const MAX_INSTRUCTION = 2000;

function blank(): ColumnFillInput {
  return {
    agent_id: "",
    instruction: "",
    reads: [],
    when_added: false,
    when_inputs_change: false,
    review_when_unsure: true,
  };
}

function sameFill(left: ColumnFillInput, right: ColumnFillInput): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

/**
 * Who fills a column and how: the agent, what it is asked, which of the record's
 * columns it reads, and whether it runs by itself when a record is added or what
 * it reads changes. Saved, the settings are one schema version and the fill runs
 * as whoever saved them.
 *
 * With the settings saved, the dialog estimates filling the column's empty cells,
 * or every cell again, from what the column or the agent has cost before, and
 * starts it. A person's edit to a cell always wins: only a refill writes over it.
 */
export function ColumnFillDialog({
  table,
  column,
  onOpenChange,
  onSave,
  isSaving,
  error,
}: {
  table: TableRead;
  /** The column being set up; `null` keeps the dialog closed. */
  column: ColumnDef | null;
  onOpenChange: (open: boolean) => void;
  /** Save the column's fill, or `null` to stop an agent filling it. */
  onSave: (column: ColumnDef, fill: ColumnFillInput | null) => void;
  isSaving: boolean;
  error: unknown;
}) {
  const t = useTranslations("tables.agentFill.dialog");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const money = useMoney();
  const saved = column?.fill ? fillInput(column.fill) : null;
  const [draft, setDraft] = useState<ColumnFillInput>(saved ?? blank());
  const [seen, setSeen] = useState(column);
  const [mode, setMode] = useState<FillMode>({ refill: false, rest: false });
  if (column !== seen) {
    setSeen(column);
    setDraft(column?.fill ? fillInput(column.fill) : blank());
    setMode({ refill: false, rest: false });
  }

  const { agents, isLoading: agentsLoading } = useEveryAgent({ enabled: column !== null });
  const runnable = agents.filter(
    (agent) => agent.can_run && agent.status === "published" && agent.kind !== "judge",
  );
  const readable = table.columns.filter(
    (candidate) => !candidate.archived && !candidate.system && candidate.id !== column?.id,
  );
  const changed = saved === null || !sameFill(saved, draft);
  const ready = draft.agent_id !== "" && draft.instruction.trim() !== "" && draft.reads.length > 0;

  const tableId = table.id;
  const columnId = column?.id ?? "";
  const estimate = useFillEstimate(tableId, columnId, mode, column !== null && !changed);
  const { start } = useFillControls(tableId, columnId);
  const update = (patch: Partial<ColumnFillInput>) => setDraft({ ...draft, ...patch });

  const toggleRead = (id: string, on: boolean) =>
    update({
      reads: on
        ? readable
            .map((candidate) => candidate.id)
            .filter((candidate) => candidate === id || draft.reads.includes(candidate))
        : draft.reads.filter((read) => read !== id),
    });

  const cost = estimate.data?.total_usd;
  return (
    <Dialog open={column !== null} onOpenChange={onOpenChange}>
      <DialogContent className={`${DIALOG_SCROLL} ${DIALOG_FORM}`}>
        <DialogHeader>
          <DialogTitle>{t("title", { column: column?.label ?? "" })}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (column === null || !ready || !changed) return;
            onSave(column, { ...draft, instruction: draft.instruction.trim() });
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="fill-agent">{t("agent")}</Label>
            <AgentSelect
              id="fill-agent"
              agents={runnable}
              value={draft.agent_id}
              onChange={(agentId) => update({ agent_id: agentId })}
              placeholder={t("agentPick")}
              loading={agentsLoading}
            />
            <p className="text-muted-foreground text-xs">{t("agentHint")}</p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="fill-instruction">{t("instruction")}</Label>
            <Textarea
              id="fill-instruction"
              rows={4}
              maxLength={MAX_INSTRUCTION}
              value={draft.instruction}
              placeholder={t("instructionPlaceholder")}
              onChange={(event) => update({ instruction: event.target.value })}
            />
          </div>
          <fieldset className="space-y-1.5">
            <legend className="mb-1 text-sm font-medium">{t("reads")}</legend>
            <p className="text-muted-foreground text-xs">{t("readsHint")}</p>
            <div className="grid gap-1.5 sm:grid-cols-2">
              {readable.map((candidate) => {
                const chosen = draft.reads.includes(candidate.id);
                return (
                  <label key={candidate.id} className="flex min-w-0 items-center gap-2 text-sm">
                    <Checkbox
                      checked={chosen}
                      disabled={!chosen && draft.reads.length >= MAX_READS}
                      onCheckedChange={(checked) => toggleRead(candidate.id, checked === true)}
                    />
                    <span className="truncate">{candidate.label}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>
          <fieldset className="space-y-1.5">
            <legend className="mb-1 text-sm font-medium">{t("when")}</legend>
            {(
              [
                ["when_added", t("whenAdded")],
                ["when_inputs_change", t("whenInputsChange")],
                ["review_when_unsure", t("reviewWhenUnsure")],
              ] as const
            ).map(([key, label]) => (
              <label key={key} className="flex items-center gap-2 text-sm">
                <Checkbox
                  checked={draft[key] ?? false}
                  onCheckedChange={(checked) => update({ [key]: checked === true })}
                />
                {label}
              </label>
            ))}
          </fieldset>
          {error != null && (
            <p className="text-destructive text-xs">{getErrorMessage(error, tErrors)}</p>
          )}
          <DialogFooter className="gap-2">
            {saved !== null && (
              <Button
                type="button"
                variant="outline"
                className="sm:mr-auto"
                disabled={isSaving}
                onClick={() => column && onSave(column, null)}
              >
                {t("remove")}
              </Button>
            )}
            <Button type="submit" disabled={isSaving || !ready || !changed}>
              {t("save")}
            </Button>
          </DialogFooter>
        </form>
        {saved !== null && !changed && (
          <section className="space-y-3 border-t pt-4" aria-label={t("runTitle")}>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox
                checked={mode.refill}
                onCheckedChange={(checked) => setMode({ refill: checked === true, rest: false })}
              />
              {t("refill")}
            </label>
            {mode.refill && (
              // A refill of more records than one fill takes goes on where the last
              // one stopped, instead of starting again at the records it reached.
              <label className="flex items-center gap-2 pl-6 text-sm">
                <Checkbox
                  checked={mode.rest}
                  onCheckedChange={(checked) => setMode({ refill: true, rest: checked === true })}
                />
                {t("rest")}
              </label>
            )}
            {estimate.isLoading && (
              <p className="text-muted-foreground text-xs">{t("estimating")}</p>
            )}
            {estimate.data && (
              <p className="text-sm">
                {t("estimate", {
                  cells: estimate.data.cells,
                  cost: cost == null ? t("costUnknown") : money.cost(cost, locale),
                })}
                {estimate.data.more > 0 && (
                  <span className="text-muted-foreground">
                    {" "}
                    {t("more", { more: estimate.data.more })}
                  </span>
                )}
              </p>
            )}
            {(estimate.error ?? start.error) != null && (
              <p className="text-destructive text-xs">
                {getErrorMessage(estimate.error ?? start.error, tErrors)}
              </p>
            )}
            <Button
              type="button"
              disabled={start.isPending || !estimate.data || estimate.data.cells === 0}
              onClick={() => start.mutate(mode, { onSuccess: () => onOpenChange(false) })}
            >
              {t("start")}
            </Button>
          </section>
        )}
      </DialogContent>
    </Dialog>
  );
}
