"use client";

import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  Button,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";

/** One tool a budget may name: its stable id, and how a person reads it. */
export interface ToolChoice {
  id: string;
  label: string;
}

interface ToolBudgetsEditorProps {
  id: string;
  value: Record<string, number> | undefined;
  /** The agent's tools. A budget on a tool no longer in this list is still shown, by its id. */
  choices: readonly ToolChoice[];
  disabled?: boolean;
  /** `undefined` when the last budget is removed, so an empty map is never stored. */
  onChange: (value: Record<string, number> | undefined) => void;
}

/** A whole number of at least one, or null: what the server accepts for a budget. */
function parseBudget(raw: string): number | null {
  if (!/^\d+$/.test(raw.trim())) return null;
  const parsed = Number(raw);
  return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : null;
}

/**
 * The most calls one run may make to each tool, as rows of tool and number.
 *
 * The map is keyed by the tool's stable id so a rename in the Builder does not
 * orphan a budget; the label is only what is shown. A budget for a tool the agent
 * no longer has stays listed under its raw id rather than vanishing, because a
 * silent drop would change what the agent is held to without anybody choosing it.
 */
export function ToolBudgetsEditor({
  id,
  value,
  choices,
  disabled,
  onChange,
}: ToolBudgetsEditorProps) {
  const t = useTranslations("agents.toolBudgets");
  const budgets = value ?? {};
  const labelOf = (toolId: string) =>
    choices.find((choice) => choice.id === toolId)?.label ?? toolId;
  // What was typed in each row, kept as text: a number input being cleared to type
  // another is empty for a moment, and deriving it from the stored number would
  // put the old one straight back.
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [tool, setTool] = useState<string | null>(null);
  const [newCalls, setNewCalls] = useState("");

  const parsedNew = parseBudget(newCalls);

  // An entry being typed that is not a valid number is taken out of the value, so
  // the form can never save a limit its field no longer shows, and stays listed
  // here with the error until it is fixed or removed.
  const invalidIds = Object.keys(typed).filter((toolId) => parseBudget(typed[toolId]!) === null);
  const rows = [...Object.keys(budgets), ...invalidIds.filter((toolId) => !(toolId in budgets))];

  const free = choices.filter((choice) => !rows.includes(choice.id));

  const without = (toolId: string) => {
    const { [toolId]: _removed, ...rest } = budgets;
    onChange(Object.keys(rest).length === 0 ? undefined : rest);
  };
  const edit = (toolId: string, raw: string) => {
    setTyped((current) => ({ ...current, [toolId]: raw }));
    const parsed = parseBudget(raw);
    if (parsed === null) without(toolId);
    else onChange({ ...budgets, [toolId]: parsed });
  };
  const remove = (toolId: string) => {
    setTyped(({ [toolId]: _typed, ...rest }) => rest);
    without(toolId);
  };
  const addition = tool !== null && parsedNew !== null ? { tool, calls: parsedNew } : null;

  return (
    <div className="space-y-3">
      {rows.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <ul className="space-y-2">
          {rows.map((toolId) => (
            <li key={toolId} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-sm" title={toolId}>
                {labelOf(toolId)}
              </span>
              <Input
                type="number"
                min="1"
                step="1"
                className="w-24"
                aria-label={t("callsFor", { tool: labelOf(toolId) })}
                aria-invalid={invalidIds.includes(toolId)}
                value={typed[toolId] ?? String(budgets[toolId])}
                disabled={disabled}
                onChange={(event) => edit(toolId, event.target.value)}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={t("remove", { tool: labelOf(toolId) })}
                disabled={disabled}
                onClick={() => remove(toolId)}
              >
                <X className="h-4 w-4" aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {invalidIds.length > 0 && (
        <p role="alert" className="text-destructive text-xs">
          {t("invalid")}
        </p>
      )}
      <div className="flex items-center gap-2">
        <Select value={tool ?? ""} onValueChange={setTool} disabled={disabled || free.length === 0}>
          <SelectTrigger id={id} aria-label={t("tool")} className="min-w-0 flex-1">
            <SelectValue placeholder={t("choose")} />
          </SelectTrigger>
          <SelectContent>
            {free.map((choice) => (
              <SelectItem key={choice.id} value={choice.id}>
                {choice.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {tool !== null && (
          <Input
            type="number"
            min="1"
            step="1"
            className="w-24"
            aria-label={t("calls")}
            value={newCalls}
            disabled={disabled}
            onChange={(event) => setNewCalls(event.target.value)}
          />
        )}
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled || addition === null}
          onClick={
            addition === null
              ? undefined
              : () => {
                  onChange({ ...budgets, [addition.tool]: addition.calls });
                  setTool(null);
                  setNewCalls("");
                }
          }
        >
          {t("add")}
        </Button>
      </div>
    </div>
  );
}
