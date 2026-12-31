"use client";

import { useState, type ReactNode } from "react";
import { Check, Plus } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  FormField,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea,
} from "@/components/ui";
import { cn } from "@/lib/utils";
import type { ToolOrderMode } from "@/types/datasets";
import { CaseCallsEditor } from "./case-calls-editor";
import { CaseChecksEditor } from "./case-checks-editor";
import type { CaseDraft, CaseField } from "./case-form";
import { CaseHistoryEditor } from "./case-history-editor";

const ORDER_MODES: ToolOrderMode[] = ["any", "in_order", "exact"];

/** What a case may also say, each a chip under the answer until it is wanted. */
const EXTRAS = ["tools", "counter", "history", "checks", "labels"] as const;
type Extra = (typeof EXTRAS)[number];

const FIELDS: Record<Extra, CaseField[]> = {
  tools: ["expected_tool_calls"],
  counter: ["counter_example"],
  history: ["history"],
  checks: ["checks"],
  labels: ["tags", "note"],
};

type Errors = Partial<Record<CaseField, string>>;
type Edit = <K extends keyof CaseDraft>(field: K, value: CaseDraft[K]) => void;

/** A structured field, edited as a list of rows under its label. */
function ListField({
  field,
  error,
  children,
}: {
  field: "history" | "expected_tool_calls" | "checks";
  error?: string;
  children: ReactNode;
}) {
  const t = useTranslations("datasets");
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{t(`field.${field}`)}</legend>
      <p className="text-muted-foreground text-xs">{t(`hint.${field}`)}</p>
      {children}
      {error && <p className="text-destructive-ink text-xs">{error}</p>}
    </fieldset>
  );
}

/**
 * A case written the way it will be asked: what a person writes, on their side of
 * the conversation, and under it what the agent should say. The rest is added
 * only when it is wanted.
 */
export function CaseComposer({
  draft,
  errors,
  edit,
  readOnly,
  knownTools,
  keys,
}: {
  draft: CaseDraft;
  errors: Errors;
  edit: Edit;
  readOnly: boolean;
  /** Tool names the dataset's cases already expect. */
  knownTools?: string[];
  /** Lists the keys of the saved reference answer, above the checks. */
  keys?: ReactNode;
}) {
  const t = useTranslations("datasets");
  const [toggled, setToggled] = useState<Partial<Record<Extra, boolean>>>({});
  const isOpen = (extra: Extra) =>
    FIELDS[extra].some((field) => errors[field] !== undefined) ||
    (toggled[extra] ?? FIELDS[extra].some((field) => draft[field].length > 0));
  const text = (field: "counter_example" | "note", rows: number) => (
    <FormField
      htmlFor={`case-${field}`}
      label={t(`field.${field}`)}
      description={t(`hint.${field}`)}
      error={errors[field]}
    >
      <Textarea
        rows={rows}
        placeholder={t(`placeholder.${field}`)}
        readOnly={readOnly}
        value={draft[field]}
        onChange={(event) => edit(field, event.target.value)}
      />
    </FormField>
  );
  const sections: Record<Extra, ReactNode> = {
    history: (
      <ListField field="history" error={errors.history}>
        <CaseHistoryEditor turns={draft.history} onChange={(turns) => edit("history", turns)} />
      </ListField>
    ),
    counter: text("counter_example", 3),
    tools: (
      <>
        <ListField field="expected_tool_calls" error={errors.expected_tool_calls}>
          <CaseCallsEditor
            calls={draft.expected_tool_calls}
            onChange={(calls) => edit("expected_tool_calls", calls)}
            knownTools={knownTools}
          />
        </ListField>
        <FormField
          htmlFor="case-order-mode"
          label={t("field.order_mode")}
          description={t(`orderMode.${draft.order_mode}Hint`)}
        >
          <Select
            disabled={readOnly}
            value={draft.order_mode}
            onValueChange={(next) => edit("order_mode", next as ToolOrderMode)}
          >
            <SelectTrigger id="case-order-mode">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {ORDER_MODES.map((mode) => (
                <SelectItem key={mode} value={mode}>
                  {t(`orderMode.${mode}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FormField>
      </>
    ),
    checks: (
      <ListField field="checks" error={errors.checks}>
        {keys}
        <CaseChecksEditor checks={draft.checks} onChange={(checks) => edit("checks", checks)} />
      </ListField>
    ),
    labels: (
      <>
        <FormField
          htmlFor="case-tags"
          label={t("field.tags")}
          description={t("hint.tags")}
          error={errors.tags}
        >
          <Input
            readOnly={readOnly}
            placeholder={t("tagsPlaceholder")}
            value={draft.tags}
            onChange={(event) => edit("tags", event.target.value)}
          />
        </FormField>
        {text("note", 2)}
      </>
    ),
  };
  const open = EXTRAS.filter(isOpen);
  return (
    <div className="space-y-5">
      <section data-tour="case-group-question" className="flex justify-end">
        <FormField
          className="bg-foreground/[0.07] focus-within:bg-foreground/[0.1] w-full max-w-[92%] space-y-1 rounded-2xl rounded-ee-md px-4 py-3 transition-colors"
          htmlFor="case-input"
          label={<span className="text-muted-foreground font-normal">{t("someoneWrites")}</span>}
          error={errors.input}
        >
          <Textarea
            rows={2}
            className="field-sizing-content max-h-60 min-h-12 resize-none border-0 bg-transparent p-0 shadow-none focus-visible:ring-0 dark:bg-transparent"
            placeholder={t("placeholder.input")}
            aria-label={t("field.input")}
            aria-required
            readOnly={readOnly}
            value={draft.input}
            onChange={(event) => edit("input", event.target.value)}
          />
        </FormField>
      </section>
      <section data-tour="case-group-answers">
        <FormField htmlFor="case-reference_answer" error={errors.reference_answer}>
          <Textarea
            rows={4}
            className="field-sizing-content max-h-96 min-h-24 resize-none rounded-2xl border-dashed px-4 py-3"
            placeholder={t("whatShouldItSay")}
            aria-label={t("field.reference_answer")}
            readOnly={readOnly}
            value={draft.reference_answer}
            onChange={(event) => edit("reference_answer", event.target.value)}
          />
        </FormField>
      </section>
      <div className="flex flex-wrap gap-2">
        {EXTRAS.map((extra) => {
          const shown = isOpen(extra);
          const Icon = shown ? Check : Plus;
          return (
            <button
              key={extra}
              type="button"
              data-tour={`case-group-${extra}`}
              aria-expanded={shown}
              onClick={() => setToggled((current) => ({ ...current, [extra]: !shown }))}
              className={cn(
                "focus-visible:ring-ring touch:min-h-11 inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3 text-sm transition-colors outline-none focus-visible:ring-2",
                shown
                  ? "bg-foreground/[0.07] text-foreground border-transparent"
                  : "text-muted-foreground hover:text-foreground hover:border-foreground/30",
              )}
            >
              <Icon className="size-3.5" aria-hidden />
              {t(`caseSection.${extra}`)}
            </button>
          );
        })}
      </div>
      {open.map((extra) => (
        <section
          key={extra}
          aria-label={t(`caseSection.${extra}`)}
          className="fade-in animate-in space-y-4 duration-200"
        >
          {sections[extra]}
        </section>
      ))}
    </div>
  );
}
