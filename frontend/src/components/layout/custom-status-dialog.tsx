"use client";

import { ErrorNotice } from "@/components/states/error-notice";
import { useId, useState, type FormEvent } from "react";
import { Coffee, Focus } from "lucide-react";
import { useTranslations } from "next-intl";

import { endInput, endInstant } from "@/components/triggers/ends-at-field";
import {
  Button,
  ChoiceGroup,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  FormField,
  Input,
} from "@/components/ui";
import { useSetMyStatus } from "@/hooks/use-my-status";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import type { StatusState } from "@/lib/presence-api";
import { statusProblem, type StatusProblem } from "@/lib/status-presets";

/** The server's own bound on the line of text. */
const TEXT_LENGTH = 100;
const HOUR_MS = 60 * 60 * 1000;

/** Any status the presets do not cover: Focus or Away, until a chosen time, with a line of text. */
export function CustomStatusDialog({
  userId,
  open,
  onOpenChange,
}: {
  /** The signed-in person, whose status this sets. */
  userId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={DIALOG_CONFIRM}>
        {/* Mounted afresh each time it opens, so it starts on an hour from now. */}
        {open && <CustomStatusForm userId={userId} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function CustomStatusForm({ userId, onDone }: { userId: string; onDone: () => void }) {
  const t = useTranslations("myStatus");
  const errors = useTranslations("errors");
  const stateLabel = useId();
  const [state, setState] = useState<StatusState>("focus");
  const [until, setUntil] = useState(() => endInput(new Date(Date.now() + HOUR_MS).toISOString()));
  const [text, setText] = useState("");
  const [untilProblem, setUntilProblem] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const set = useSetMyStatus(userId);
  const problemText = (problem: StatusProblem) => {
    if (problem === "invalid") return t("problems.invalid");
    if (problem === "past") return t("problems.past");
    if (problem === "focusTooLong") return t("problems.focusTooLong");
    return t("problems.awayTooLong");
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setFailure(null);
    const instant = endInstant(until);
    const problem = instant ? statusProblem(state, new Date(instant), new Date()) : "invalid";
    setUntilProblem(problem && problemText(problem));
    if (!instant || problem) return;
    set.mutate(
      { state, until: instant, text: text.trim() || null },
      {
        onSuccess: onDone,
        onError: (error) => {
          const named = fieldProblems(error).find((field) => field.field === "until");
          if (named) setUntilProblem(named.message);
          else setFailure(getErrorMessage(error, errors));
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="space-y-6">
      <DialogHeader>
        <DialogTitle>{t("dialogTitle")}</DialogTitle>
        <DialogDescription>{t("dialogDescription")}</DialogDescription>
      </DialogHeader>
      <div className="space-y-2">
        <p id={stateLabel} className="text-sm font-medium">
          {t("state")}
        </p>
        <ChoiceGroup
          labelledBy={stateLabel}
          value={state}
          options={[
            { value: "focus", label: t("focus"), icon: Focus },
            { value: "away", label: t("away"), icon: Coffee },
          ]}
          onChange={setState}
        />
        <p className="text-muted-foreground text-xs">
          {state === "focus" ? t("focusMeans") : t("awayMeans")}
        </p>
      </div>
      <FormField
        label={t("until")}
        htmlFor="status-until"
        description={t("untilHint", { zone: Intl.DateTimeFormat().resolvedOptions().timeZone })}
        error={untilProblem ?? undefined}
      >
        <Input
          id="status-until"
          className="dark:scheme-dark"
          type="datetime-local"
          step="60"
          value={until}
          aria-invalid={untilProblem !== null}
          onChange={(event) => setUntil(event.target.value)}
        />
      </FormField>
      <FormField label={t("text")} htmlFor="status-text">
        <Input
          id="status-text"
          value={text}
          maxLength={TEXT_LENGTH}
          placeholder={t("textPlaceholder")}
          onChange={(event) => setText(event.target.value)}
        />
      </FormField>
      {failure && <ErrorNotice>{failure}</ErrorNotice>}
      <DialogFooter>
        <Button type="submit" disabled={set.isPending}>
          {t("submit")}
        </Button>
      </DialogFooter>
    </form>
  );
}
