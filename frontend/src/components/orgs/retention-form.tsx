"use client";

import { useId, useRef, useState } from "react";
import { toast } from "sonner";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { useSettingsDraft } from "@/components/settings/settings-drafts";
import { getErrorMessage } from "@/lib/api-error";
import { AlertTriangle } from "lucide-react";

import { Button, Input, NativeSelect } from "@/components/ui";
import {
  RETENTION_CLASSES,
  type RetentionClass,
  type RetentionDays,
  type RetentionPolicy,
} from "@/lib/retention-api";
import { useTranslations } from "next-intl";
import { SettingsRow } from "@/components/settings/settings-section";

interface RetentionFormProps {
  policy: RetentionPolicy;
  isSaving: boolean;
  saved: boolean;
  onSave: (days: RetentionDays) => Promise<void>;
}

/**
 * One row per class: what was asked for, and what the deployment makes of it.
 *
 * The line under each class is the reason this is not seven bare inputs. A
 * ceiling cuts a longer period and the audit floor raises a shorter one, so the
 * number that sweeps is frequently not the number in the box beside it - and a page that
 * showed only one of the two would be a page somebody argues with (#1420).
 *
 * Each class picks a period from a list - the deployment's default, for ever, or a
 * common length - and **Custom** opens a box for any number of days. The default
 * is offered only while the class has no period of its own: `null` (for ever) and
 * absent (the deployment's default) are different answers on the wire, and a row
 * nobody touched is left out of the request entirely, so opening the page and
 * saving one row never overrides the others (#1420).
 */
export function RetentionForm({ policy, isSaving, saved, onSave }: RetentionFormProps) {
  const t = useTranslations("pages.retention");
  const tErrors = useTranslations("errors");
  const form = useRef<HTMLFormElement>(null);
  const guardId = useId();
  const [draft, setDraft] = useState<Record<string, string>>(() => asText(policy.requested));
  const [shown, setShown] = useState(policy.requested);
  // Which rows the person actually touched. An empty box means two different
  // things - "nothing has been said about this class, take the deployment's
  // default" and "keep for ever, deliberately" - and only the typing tells them
  // apart. Sending `null` for every empty box turned opening the page and saving
  // one row into overriding every default with "for ever" (#1420 review).
  const [touched, setTouched] = useState<ReadonlySet<RetentionClass>>(new Set());
  // Rows showing the days box: chosen as Custom, or holding a period no preset names.
  const [custom, setCustom] = useState<ReadonlySet<RetentionClass>>(new Set());

  // A save answers with the resolved policy, so the boxes follow what the server
  // stored rather than what was typed at it. An identical background read must
  // not discard a draft. Adjusted during render rather than
  // in an effect, which is React's own answer for state derived from a prop: an
  // effect would render the stale boxes once first, and cascade.
  if (RETENTION_CLASSES.some((name) => shown[name] !== policy.requested[name])) {
    setShown(policy.requested);
    setDraft(asText(policy.requested));
    setTouched(new Set());
    setCustom(new Set());
  }

  const edit = (name: RetentionClass, value: string) => {
    setDraft((current) => ({ ...current, [name]: value }));
    setTouched((current) => new Set(current).add(name));
  };

  const choiceOf = (name: RetentionClass): string => {
    if (custom.has(name)) return CUSTOM;
    if (!touched.has(name) && policy.requested[name] === undefined) return DEFAULT;
    const raw = draft[name]?.trim() ?? "";
    if (raw === "") return FOREVER;
    return PRESETS.includes(Number(raw)) ? raw : CUSTOM;
  };

  const choose = (name: RetentionClass, choice: string) => {
    setCustom((current) => {
      const next = new Set(current);
      if (choice === CUSTOM) next.add(name);
      else next.delete(name);
      return next;
    });
    if (choice === DEFAULT) {
      // Back to "no opinion": only reachable while the class never had a period.
      setDraft((current) => ({ ...current, [name]: "" }));
      setTouched((current) => {
        const next = new Set(current);
        next.delete(name);
        return next;
      });
    } else if (choice === FOREVER) edit(name, "");
    else if (choice !== CUSTOM) edit(name, choice);
  };

  const dirty = [...touched].some((name) => {
    const raw = draft[name]?.trim() ?? "";
    return raw === "" ? policy.requested[name] !== null : Number(raw) !== policy.requested[name];
  });

  const submit = async (): Promise<boolean> => {
    if (isSaving || !dirty || !form.current?.reportValidity()) return false;
    const days: RetentionDays = {};
    for (const name of RETENTION_CLASSES) {
      if (!touched.has(name)) continue;
      const raw = draft[name]?.trim() ?? "";
      days[name] = raw === "" ? null : Number(raw);
    }
    try {
      await onSave(days);
      return true;
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
      return false;
    }
  };

  const discard = () => {
    setDraft(asText(policy.requested));
    setTouched(new Set());
    setCustom(new Set());
  };
  useUnsavedChanges(`org-retention:${guardId}`, { dirty, save: submit, discard });
  // The settings page's save bar saves it; Enter in a box still submits the form.
  const inBar = useSettingsDraft(`org-retention:${guardId}`, {
    dirty,
    saving: isSaving,
    save: submit,
    discard,
  });

  return (
    <form
      ref={form}
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      {policy.conflicts.length > 0 ? (
        <SettingsRow>
          <p className="border-destructive/40 text-destructive flex items-start gap-2 rounded-md border p-3 text-xs">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            {t("conflictingBounds", {
              classes: policy.conflicts.map((name) => t(`classes.${name}`)).join(", "),
            })}
          </p>
        </SettingsRow>
      ) : null}
      {RETENTION_CLASSES.map((name) => {
        const choice = choiceOf(name);
        const id = `retention-${guardId}-${name}`;
        return (
          <SettingsRow
            key={name}
            label={t(`classes.${name}`)}
            htmlFor={id}
            description={describe(policy, name, t)}
            descriptionId={`${id}-effective`}
            control={
              <div className="flex flex-wrap items-center justify-end gap-2">
                {choice === CUSTOM && (
                  <span className="flex items-center gap-2">
                    <Input
                      name={name}
                      aria-label={t("customDays", { class: t(`classes.${name}`) })}
                      disabled={isSaving}
                      type="number"
                      min={1}
                      required
                      inputMode="numeric"
                      className="h-10 w-24"
                      value={draft[name] ?? ""}
                      onChange={(event) => edit(name, event.target.value)}
                    />
                    <span className="text-muted-foreground text-sm">{t("daysUnit")}</span>
                  </span>
                )}
                <NativeSelect
                  id={id}
                  aria-describedby={`${id}-effective`}
                  disabled={isSaving}
                  className="max-w-full max-md:min-h-11 md:w-52"
                  value={choice}
                  onChange={(event) => choose(name, event.target.value)}
                >
                  {(choice === DEFAULT || policy.requested[name] === undefined) && (
                    <option value={DEFAULT}>{t("deploymentPeriod")}</option>
                  )}
                  <option value={FOREVER}>{t("keepForEver")}</option>
                  {PRESETS.map((days) => (
                    <option key={days} value={String(days)}>
                      {t(`preset.d${days}`)}
                    </option>
                  ))}
                  <option value={CUSTOM}>{t("customPeriod")}</option>
                </NativeSelect>
              </div>
            }
          />
        );
      })}
      <SettingsRow>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          {/* The settings page's bar says it was saved; without one the form does. */}
          {!inBar && (
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={isSaving || !dirty}>
                {isSaving ? t("saving") : t("save")}
              </Button>
              {saved && !dirty ? (
                <span role="status" className="text-muted-foreground text-sm">
                  {t("saved")}
                </span>
              ) : null}
            </div>
          )}
          <p className="text-muted-foreground max-w-2xl flex-1 basis-64 text-sm leading-5">
            {t("hardDeleteNotice")}
          </p>
        </div>
      </SettingsRow>
    </form>
  );
}

const DEFAULT = "default";
const FOREVER = "forever";
const CUSTOM = "custom";
/** The common periods, in days: a month, a quarter, half a year, one, two and five years. */
const PRESETS: readonly number[] = [30, 90, 180, 365, 730, 1825];

/** The stored periods as the text the inputs hold; for ever is an empty box. */
function asText(requested: RetentionDays): Record<string, string> {
  const text: Record<string, string> = {};
  for (const name of RETENTION_CLASSES) {
    const days = requested[name];
    text[name] = typeof days === "number" ? String(days) : "";
  }
  return text;
}

/** What actually sweeps for this class, and why it is not what was asked. */
function describe(
  policy: RetentionPolicy,
  name: RetentionClass,
  t: (key: string, values?: Record<string, string | number>) => string,
): string {
  const effective = policy.effective[name];
  if (effective === null || effective === undefined) return t("keptForEver");
  if (name === "audit") return t("atLeastDays", { days: effective });
  const ceiling = policy.ceilings[name];
  const requested = policy.requested[name];
  if (
    ceiling === effective &&
    (requested === null || (requested !== undefined && requested > effective))
  ) {
    return t("cappedByDeployment", { days: effective });
  }
  return t("afterDays", { days: effective });
}
