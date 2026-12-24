"use client";

import { useId, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button, Input, Label, NativeSelect, Switch } from "@/components/ui";
import {
  GroupingActions,
  GroupingDialogFrame,
  GroupingProblem,
} from "@/components/rag/grouping-dialog-parts";
import { GroupingEditor } from "@/components/rag/grouping-editor";
import { useGroupingDraft } from "@/hooks/use-editions";
import type { GroupingDraft } from "@/lib/editions";
import type { EditionOrder, EditionPattern } from "@/types/editions";

const ORDERS: Record<EditionOrder, string> = {
  letters: "orderLetters",
  numbers: "orderNumbers",
  dates: "orderDates",
};
const EMPTY: GroupingDraft = { groups: [], takenOut: [] };
const NEW: EditionPattern = { kind: "simple", template: "", order: "letters", automatic: false };
const MAX_PATTERNS = 20;

/** The placeholders of a simple pattern, each with its part of the example file's name. */
const FIELDS = [
  // i18n-exempt: part of the example file name below, the same in every language.
  { field: "{name}", hint: "fieldName", example: "Booking terms" },
  { field: "{number}", hint: "fieldNumber", example: "4734" },
  { field: "{version}", hint: "fieldVersion", example: "B" },
  { field: "{any}", hint: "fieldAny", example: null },
] as const;
// i18n-exempt: an example file name, the same in every language.
const EXAMPLE = { file: "Booking terms 4734B.pdf", template: "{name} {number}{version}" };
const EXPRESSION = {
  file: "HB-Booking terms_v2.1 (approved).pdf",
  template: String.raw`HB-(?P<name>.+)_v(?P<version>[\d.]+).*`,
};

/** What can be written in a pattern, on one example. */
function PatternHelp({ kind }: { kind: EditionPattern["kind"] }) {
  const t = useTranslations("editions");
  const example = kind === "regex" ? EXPRESSION : EXAMPLE;
  return (
    <div className="bg-muted/40 space-y-2 rounded-xl border px-3 py-2.5 text-xs">
      <p>
        {t("exampleOf")} <code className="font-mono">{example.file}</code> →{" "}
        <code className="font-mono font-medium break-all">{example.template}</code>
      </p>
      {kind === "regex" ? (
        <p className="text-muted-foreground">{t("regexHelp")}</p>
      ) : (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
          {FIELDS.map(({ field, hint, example: part }) => (
            <div key={field} className="contents">
              <dt className="font-mono font-medium">{field}</dt>
              <dd className="text-muted-foreground">
                {t(hint)}
                {part && (
                  <>
                    {" "}
                    {t("hereItIs")} <span className="text-foreground font-medium">{part}</span>
                  </>
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {kind === "simple" && <p className="text-muted-foreground">{t("patternRest")}</p>}
    </div>
  );
}

function PatternFields({
  pattern,
  index,
  problem,
  disabled,
  onChange,
  onRemove,
  onSubmit,
}: {
  pattern: EditionPattern;
  index: number;
  problem: string | null;
  disabled: boolean;
  onChange: (change: Partial<EditionPattern>) => void;
  onRemove: () => void;
  onSubmit: () => void;
}) {
  const t = useTranslations("editions");
  const id = useId();
  const number = index + 1;
  return (
    <section
      className="space-y-3 rounded-xl border p-3"
      aria-label={t("patternNumber", { number })}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{t("patternNumber", { number })}</h3>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="touch:size-10 size-8"
          aria-label={t("removePattern", { number })}
          title={t("removePattern", { number })}
          disabled={disabled}
          onClick={onRemove}
        >
          <Trash2 className="size-4" aria-hidden />
        </Button>
      </div>
      <form
        className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_minmax(0,1fr)]"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <div className="space-y-1.5">
          <Label htmlFor={`${id}-kind`}>{t("patternKind")}</Label>
          <NativeSelect
            id={`${id}-kind`}
            value={pattern.kind}
            disabled={disabled}
            onChange={(event) =>
              onChange({ kind: event.target.value === "regex" ? "regex" : "simple" })
            }
          >
            <option value="simple">{t("kindPreset")}</option>
            <option value="regex">{t("kindRegex")}</option>
          </NativeSelect>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={`${id}-template`}>{t("template")}</Label>
          <Input
            id={`${id}-template`}
            className="font-mono"
            maxLength={500}
            placeholder={(pattern.kind === "regex" ? EXPRESSION : EXAMPLE).template}
            value={pattern.template}
            disabled={disabled}
            aria-invalid={problem !== null}
            aria-describedby={problem ? `${id}-problem` : undefined}
            onChange={(event) => onChange({ template: event.target.value })}
          />
          {problem && (
            <p id={`${id}-problem`} className="text-destructive text-xs">
              {problem}
            </p>
          )}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={`${id}-order`}>{t("order")}</Label>
          <NativeSelect
            id={`${id}-order`}
            value={pattern.order}
            disabled={disabled}
            onChange={(event) => {
              const order = Object.keys(ORDERS).find((key) => key === event.target.value);
              if (order) onChange({ order: order as EditionOrder });
            }}
          >
            {Object.entries(ORDERS).map(([order, label]) => (
              <option key={order} value={order}>
                {t(label)}
              </option>
            ))}
          </NativeSelect>
        </div>
      </form>
      <div className="flex items-start gap-3">
        <Switch
          id={`${id}-automatic`}
          checked={pattern.automatic}
          disabled={disabled}
          aria-describedby={`${id}-automatic-hint`}
          onCheckedChange={(automatic) => onChange({ automatic })}
        />
        <div className="min-w-0 space-y-0.5">
          <Label htmlFor={`${id}-automatic`}>{t("automatic")}</Label>
          <p id={`${id}-automatic-hint`} className="text-muted-foreground text-xs">
            {t("automaticHint")}
          </p>
        </div>
      </div>
    </section>
  );
}

/**
 * Group files by how they are named, and let new ones follow.
 *
 * A knowledge base can have several patterns; the first one a file fits decides. The
 * groups shown are saved whether or not new files are grouped automatically: that
 * switch is about what arrives later.
 */
export function GroupByNameDialog({
  kbId,
  patterns: stored,
  onClose,
  onOpenFile,
}: {
  kbId: string;
  /** The knowledge base's patterns, in the order they are asked. */
  patterns: EditionPattern[];
  onClose: () => void;
  onOpenFile: (documentId: string) => void;
}) {
  const t = useTranslations("editions");
  const [patterns, setPatterns] = useState(stored.length > 0 ? stored : [NEW]);
  const { draft, preview, current, checking, saving, error, fields, outdated, ...grouping } =
    useGroupingDraft(kbId, EMPTY, {
      patterns,
      live: false,
      ready: allWritten(patterns),
    });
  const { edit, check, reset, save } = grouping;
  /** Another pattern groups other files: what was edited under the last one is not kept. */
  const change = (next: EditionPattern[]) => {
    setPatterns(next);
    reset();
  };
  const problems = patterns.map(
    (_, at) => fields[`patterns.${at}.template`] ?? fields[`patterns.${at}`] ?? null,
  );
  const unwritten = !allWritten(patterns);
  const submit = () => {
    if (!unwritten && !checking && !saving) check();
  };

  return (
    <GroupingDialogFrame
      title={t("patternTitle")}
      description={t("patternDescription")}
      busy={saving}
      onClose={onClose}
      footer={
        <GroupingActions
          current={current}
          checking={checking}
          saving={saving}
          onClose={onClose}
          onCheck={preview === null ? check : undefined}
          checkDisabled={unwritten}
          onSave={() =>
            void save().then((saved) => {
              if (!saved) return;
              toast.success(t("saved"));
              onClose();
            })
          }
        />
      }
    >
      {/* Read before there is a result; afterwards it would only push the result down. */}
      {(["simple", "regex"] as const)
        .filter((kind) => preview === null && patterns.some((pattern) => pattern.kind === kind))
        .map((kind) => (
          <PatternHelp key={kind} kind={kind} />
        ))}
      {patterns.map((pattern, at) => (
        <PatternFields
          // Their place is all that tells two patterns apart.
          key={at}
          index={at}
          pattern={pattern}
          problem={problems[at] ?? null}
          disabled={saving}
          onChange={(next) => {
            const changed = patterns.map((held, index) =>
              index === at ? { ...held, ...next } : held,
            );
            if (Object.keys(next).every((key) => key === "automatic")) {
              // The same files fit, so the edits stay; it is saved, so it is checked too.
              setPatterns(changed);
              edit((from) => from);
            } else change(changed);
          }}
          onRemove={() => change(patterns.filter((_, index) => index !== at))}
          onSubmit={submit}
        />
      ))}
      {patterns.length === 0 && <p className="text-muted-foreground text-sm">{t("noPatterns")}</p>}
      {patterns.length > 1 && (
        <p className="text-muted-foreground text-xs">{t("patternsInOrder")}</p>
      )}
      {patterns.length < MAX_PATTERNS && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={saving}
          onClick={() => change([...patterns, NEW])}
        >
          <Plus className="size-3.5" aria-hidden />
          {t("addPattern")}
        </Button>
      )}
      <GroupingProblem
        error={problems.some((problem) => problem !== null) ? null : error}
        outdated={outdated}
        onRetry={check}
      />
      {current && patterns.length > 0 && !draft.groups.some((group) => group.files.length > 0) && (
        <p className="text-muted-foreground py-6 text-center text-sm">{t("nothingGrouped")}</p>
      )}
      <GroupingEditor
        draft={draft}
        preview={preview}
        previewed={current}
        disabled={saving}
        edit={edit}
        onOpen={onOpenFile}
      />
    </GroupingDialogFrame>
  );
}

/** Whether every pattern has something written in it. */
function allWritten(patterns: readonly EditionPattern[]): boolean {
  return patterns.every((pattern) => pattern.template.trim() !== "");
}
