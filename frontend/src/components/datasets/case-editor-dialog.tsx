"use client";

import { useId, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import {
  ChevronDown,
  ChevronUp,
  Code2,
  MessagesSquare,
  Pencil,
  RotateCcw,
  Save,
} from "lucide-react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  IconButton,
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetClose,
} from "@/components/ui";
import { SidePanel, useStackedLayout } from "@/components/ui/side-panel";
import { ErrorState } from "@/components/states";
import { RemoteChangeBanner } from "@/components/live-updates/remote-change-banner";
import { CodeArea } from "@/components/ui/code-area";
import { useRemoteDraft } from "@/hooks/use-remote-draft";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { getErrorMessage, submitFailure } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_WIDE } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { DatasetCase, DatasetCaseContent } from "@/types/datasets";
import type { DatasetScoring } from "@/types/scoring";
import { CaseComposer } from "./case-composer";
import { KeyDraftPanel } from "./key-draft-panel";
import { CaseGradedBy } from "./case-graded-by";
import { CaseTwinNotice } from "./case-twin-notice";
import {
  CASE_FIELDS,
  caseContentFromJson,
  contentOf,
  draftOf,
  expectsSomething,
  withKeys,
  type CaseDraft,
  type CaseField,
} from "./case-form";
import { CaseView } from "./case-view";

interface CaseEditorDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The fields to start from: blank for a new case, the case's own for an edit. */
  initial: CaseDraft;
  /** Absent for a case that is only read - an older version, or no edit access. */
  onSave?: (content: DatasetCaseContent) => Promise<unknown>;
  /** A stored case, opened to be read first; absent for a new case, opened to be written. */
  viewing?: DatasetCaseContent;
  /** Read and written beside the list it was opened from, where there is room. */
  beside?: {
    /** What the agent answered last, under what it should say. */
    answer?: ReactNode;
    /** Where the case came from. */
    source?: ReactNode;
    onPrevious?: () => void;
    onNext?: () => void;
    /** Ask an agent this one question again. */
    onAskAgain?: () => void;
    /** The panel stands open on its own, so reading a case has no close. */
    resting?: boolean;
    /** Writing has begun: what stands beside the list is now this case. */
    onEdit?: () => void;
    className?: string;
  };
  /** Leaves the empty form to take the question from a conversation. */
  onFromConversation?: () => void;
  title: string;
  /** What saving does, when it is not "a new version of the dataset". */
  description?: string;
  /** The save button, when it is not "Save case". */
  saveLabel?: string;
  /** The version a save makes. */
  nextVersion?: number;
  /** The dataset's Grading, to say what would grade the case as written. */
  scoring?: DatasetScoring;
  /** Tool names the dataset's cases already expect. */
  knownTools?: string[];
  /** A stored case its editor may list the keys of, from its saved reference answer. */
  keyDraft?: { datasetId: string; caseId: string };
  /**
   * For a new case: `find` reads the case already asking its question, if one
   * does, and `open` shows that case in place of the new one.
   */
  twins?: {
    find: (input: string) => Promise<DatasetCase | null>;
    open: (twin: DatasetCase) => void;
  };
  /** An unsaved edit to pick up from, in place of `initial`, which stays what it changes. */
  startFrom?: CaseCopy;
  /** Where an unsaved edit is kept in this browser, and the version it is made on. */
  localCopy?: { key: string; base: number };
  /**
   * The stored case as its dataset is read now, for an edit to notice a change saved
   * elsewhere: adopted when nothing is edited here, asked about when something is.
   */
  remote?: {
    datasetId: string;
    stored: CaseDraft | undefined;
    fetchedAt: number;
    error?: Error | null;
    retry?: () => void;
  };
}

/** What a kept copy of an unsaved case edit holds. */
export interface CaseCopy {
  draft: CaseDraft;
  json: string | null;
}

/**
 * One case, read or written.
 *
 * A stored case opens as it reads; Edit turns it into the form. Saving an edit
 * is a new version of the dataset, and the dialog says so: the case a past eval
 * run answered is still there in the version it ran against.
 */
export function CaseEditorDialog({
  open,
  onOpenChange,
  initial,
  onSave,
  viewing,
  beside,
  onFromConversation,
  title,
  description,
  saveLabel,
  nextVersion,
  scoring,
  knownTools,
  keyDraft,
  twins,
  startFrom,
  localCopy,
  remote,
}: CaseEditorDialogProps) {
  const t = useTranslations("datasets");
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const [draft, setDraft] = useState(startFrom?.draft ?? initial);
  const [baseline, setBaseline] = useState(initial);
  const [errors, setErrors] = useState<Partial<Record<CaseField, string>>>({});
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(viewing === undefined || startFrom !== undefined);
  const [json, setJson] = useState<string | null>(startFrom?.json ?? null);
  const [jsonProblem, setJsonProblem] = useState(false);
  const [twin, setTwin] = useState<{
    found: DatasetCase;
    open: () => void;
    addAnyway: () => void;
  } | null>(null);
  const [repeat, setRepeat] = useState(false);
  // An edit in the JSON view is compared as its text, so it always counts as an edit.
  const elsewhere = useRemoteDraft<CaseDraft>({
    resource: "dataset",
    id: remote?.datasetId ?? "",
    local: json ?? draft,
    stored: remote?.stored,
    fetchedAt: remote?.fetchedAt ?? 0,
    // `stored` is always the case's fields; only `local` can be the JSON text.
    adopt: (stored) => {
      setDraft(stored);
      setBaseline(stored);
      setJson(null);
    },
  });
  const remoteError = remote?.error;
  const held = elsewhere.held || remoteError != null;
  const remoteFailure = remoteError ? (
    <ErrorState
      description={getErrorMessage(remoteError, tErrors)}
      cta={remote?.retry ? { label: tc("retry"), onClick: remote.retry } : undefined}
    />
  ) : null;
  const readOnly = onSave === undefined || !editing;
  const stacked = useStackedLayout();
  const startEditing = () => {
    beside?.onEdit?.();
    setEditing(true);
  };
  const changed =
    !readOnly && (json !== null || JSON.stringify(draft) !== JSON.stringify(baseline));
  const missing =
    json !== null
      ? null
      : draft.input.trim() === ""
        ? "needsInput"
        : expectsSomething(draft)
          ? null
          : "needsExpectation";
  const source = useId();
  const { forget } = useUnsavedChanges(source, {
    dirty: changed,
    // Only a case that would save as it stands can be saved on the way out.
    save: onSave === undefined || missing !== null || held ? undefined : () => save(onSave),
    discard: () => onOpenChange(false),
    copy: localCopy && { ...localCopy, value: { draft, json } satisfies CaseCopy },
  });
  // Escape, a click outside and Cancel all close the dialog; with a change not
  // yet saved, each asks first.
  const close = () => {
    if (!saving) useUnsavedChangesStore.getState().leave(() => onOpenChange(false), [source]);
  };

  function parsed(): DatasetCaseContent | null {
    try {
      const decoded: unknown = JSON.parse(json ?? "");
      const content = caseContentFromJson(decoded);
      if (content === null) setJsonProblem(true);
      return content;
    } catch {
      setJsonProblem(true);
      return null;
    }
  }

  function toggleJson() {
    if (json !== null) {
      const content = parsed();
      if (content === null) return;
      setDraft(draftOf(content));
      setJson(null);
      return;
    }
    const read = contentOf(draft);
    if (read.content === null) {
      setErrors(Object.fromEntries(read.problems.map((p) => [p.field, t(p.key)])));
      return;
    }
    setJson(JSON.stringify(read.content, null, 2));
  }

  function edit<K extends keyof CaseDraft>(field: K, value: CaseDraft[K]) {
    if (field === "input") {
      setTwin(null);
      setRepeat(false);
    }
    setDraft((current) => ({ ...current, [field]: value }));
    setErrors(({ [field as CaseField]: _cleared, ...rest }) => rest);
  }

  /** Saves the case; true once it is saved, false when it is refused or waits on a twin. */
  async function save(
    onSave: (content: DatasetCaseContent) => Promise<unknown>,
    anyway: boolean = repeat,
  ): Promise<boolean> {
    if (saving || held) return false;
    let content: DatasetCaseContent | null;
    if (json !== null) {
      content = parsed();
    } else {
      const read = contentOf(draft);
      if (read.content === null) {
        setErrors(Object.fromEntries(read.problems.map((p) => [p.field, t(p.key)])));
      }
      content = read.content;
    }
    if (content === null) return false;
    setSaving(true);
    try {
      if (twins !== undefined && !anyway) {
        // The check only warns: when it cannot be made, the case is saved as asked.
        const found = await twins.find(content.input).catch(() => null);
        if (found !== null) {
          setTwin({
            found,
            open: () => twins.open(found),
            addAnyway: () => {
              setRepeat(true);
              void save(onSave, true);
            },
          });
          return false;
        }
      }
      await onSave(content);
      forget();
      onOpenChange(false);
      return true;
    } catch (error) {
      const failure = submitFailure(error, { fields: [...CASE_FIELDS] }, tErrors);
      setErrors(failure.fields);
      if (failure.toast) toast.error(failure.toast);
      return false;
    } finally {
      setSaving(false);
    }
  }

  if (!editing && viewing !== undefined && beside !== undefined) {
    return (
      <SidePanel
        title={title}
        subtitle={onSave === undefined ? t("caseReadOnly") : undefined}
        onClose={beside.resting && !stacked ? undefined : close}
        className={beside.className}
        actions={
          <>
            <IconButton
              aria-label={t("answer.previous")}
              disabled={beside.onPrevious === undefined}
              onClick={beside.onPrevious}
            >
              <ChevronUp />
            </IconButton>
            <IconButton
              aria-label={t("answer.next")}
              disabled={beside.onNext === undefined}
              onClick={beside.onNext}
            >
              <ChevronDown />
            </IconButton>
          </>
        }
        footer={
          (onSave !== undefined || beside.onAskAgain || beside.source) && (
            <>
              <div className="min-w-0 flex-1">{beside.source}</div>
              {onSave !== undefined && (
                <Button size="sm" variant="ghost" data-tour="case-edit" onClick={startEditing}>
                  <Pencil className="size-3.5" aria-hidden />
                  {t("editCase")}
                </Button>
              )}
              {beside.onAskAgain && (
                <Button size="sm" variant="outline" onClick={beside.onAskAgain}>
                  <RotateCcw className="size-3.5" aria-hidden />
                  {t("askAgain")}
                </Button>
              )}
            </>
          )
        }
      >
        {remoteFailure}
        <CaseView content={{ ...viewing, ...(contentOf(draft).content ?? {}) }} />
        {beside.answer}
      </SidePanel>
    );
  }
  if (!editing && viewing !== undefined) {
    return (
      <Sheet
        open={open}
        onOpenChange={(next) => {
          if (!next) close();
        }}
      >
        <SheetContent side="right" className="bg-background w-full sm:max-w-3xl">
          <SheetHeader className="shrink-0 py-4">
            <div className="min-w-0">
              <SheetTitle className="break-words">{title}</SheetTitle>
              {onSave === undefined && (
                <p className="text-muted-foreground text-xs">{t("caseReadOnly")}</p>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {onSave !== undefined && (
                <Button size="sm" variant="outline" data-tour="case-edit" onClick={startEditing}>
                  <Pencil className="size-3.5" />
                  {t("editCase")}
                </Button>
              )}
              <SheetClose onClick={close} />
            </div>
          </SheetHeader>
          <div className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto w-full max-w-2xl px-4 py-6 sm:px-8 sm:py-8">
              {remoteFailure}
              <CaseView content={{ ...viewing, ...(contentOf(draft).content ?? {}) }} />
            </div>
          </div>
        </SheetContent>
      </Sheet>
    );
  }
  const saves =
    description ??
    (onSave === undefined
      ? t("caseReadOnly")
      : nextVersion === undefined
        ? t("caseSavesVersion")
        : t("caseSavesVersionN", { number: nextVersion }));
  const body = (
    <>
      {onFromConversation && (
        <Button variant="outline" className="mb-4 w-full" onClick={onFromConversation}>
          <MessagesSquare className="size-4" aria-hidden />
          {t("fromConversations")}
        </Button>
      )}
      {remoteFailure}
      {!remoteError && elsewhere.conflict && (
        <RemoteChangeBanner
          change={elsewhere.conflict}
          onReload={elsewhere.reload}
          onKeepMine={elsewhere.keepMine}
        />
      )}
      <fieldset disabled={saving} className="min-w-0">
        <legend className="sr-only">{title}</legend>
        {json !== null ? (
          <FormField
            htmlFor="case-json"
            label={t("caseJson")}
            description={t("caseJsonHint")}
            error={jsonProblem ? t("caseJsonInvalid") : undefined}
          >
            <CodeArea
              id="case-json"
              name="case.json"
              aria-label={t("caseJson")}
              className="border-input h-96 rounded-md border max-sm:h-72"
              value={json}
              invalid={jsonProblem}
              describedBy={jsonProblem ? "case-json-err" : "case-json-desc"}
              onChange={(next) => {
                setJson(next);
                setJsonProblem(false);
              }}
            />
          </FormField>
        ) : (
          <CaseComposer
            draft={draft}
            errors={errors}
            edit={edit}
            readOnly={readOnly}
            knownTools={knownTools}
            keys={
              keyDraft && (
                <KeyDraftPanel
                  datasetId={keyDraft.datasetId}
                  caseId={keyDraft.caseId}
                  savedReference={viewing?.reference_answer ?? null}
                  editedReference={draft.reference_answer}
                  onUse={(keys) => edit("checks", withKeys(draft.checks, keys))}
                />
              )
            }
          />
        )}
        {json === null &&
          scoring !== undefined &&
          draft.input.trim() !== "" &&
          expectsSomething(draft) && (
            <div className="mt-4">
              <CaseGradedBy scoring={scoring} draft={draft} />
            </div>
          )}
        {twin !== null && (
          <CaseTwinNotice
            twin={twin.found}
            busy={saving}
            onOpen={twin.open}
            onAddAnyway={twin.addAnyway}
          />
        )}
      </fieldset>
    </>
  );
  const buttons = (
    <>
      {!readOnly && (
        <Button
          variant="ghost"
          size={beside && !stacked ? "icon-sm" : "sm"}
          className="text-muted-foreground mr-auto"
          aria-label={json === null ? t("editAsJson") : t("editAsForm")}
          title={json === null ? t("editAsJson") : t("editAsForm")}
          onClick={toggleJson}
          disabled={saving}
        >
          <Code2 className="size-4" aria-hidden />
          {!(beside && !stacked) && (json === null ? t("editAsJson") : t("editAsForm"))}
        </Button>
      )}
      {!readOnly && missing !== null && (
        <p
          className="text-muted-foreground min-w-0 text-xs max-md:basis-full max-md:text-center"
          role="status"
        >
          {t(missing)}
        </p>
      )}
      <Button
        variant={beside && !stacked ? "ghost" : "outline"}
        size={beside && !stacked ? "sm" : undefined}
        onClick={close}
        disabled={saving}
      >
        {t(readOnly ? "close" : "cancel")}
      </Button>
      {!readOnly && (
        <Button
          data-tour="case-save"
          size={beside && !stacked ? "sm" : undefined}
          loading={saving}
          onClick={() => void save(onSave)}
          disabled={saving || missing !== null || held}
        >
          <Save className="size-4" aria-hidden />
          {saveLabel ?? t("saveCase")}
        </Button>
      )}
    </>
  );
  if (beside !== undefined && !stacked)
    return (
      <SidePanel
        title={title}
        subtitle={saves}
        onClose={close}
        className={beside.className}
        footer={buttons}
      >
        {body}
      </SidePanel>
    );
  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent
        dismissible={!saving}
        className={cn(DIALOG_WIDE, DIALOG_COLUMN, "max-sm:h-[var(--dialog-available-height)]")}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{saves}</DialogDescription>
        </DialogHeader>
        <div className={DIALOG_BODY}>{body}</div>
        <DialogFooter className="items-center border-t">{buttons}</DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
