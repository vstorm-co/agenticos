"use client";

import { useId, useState, useEffect, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Button, Checkbox, Label } from "@/components/ui";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { cn } from "@/lib/utils";
import { CONFIGURABLE_NAVIGATION_GROUPS, presentedNavigation } from "@/lib/nav-sections";

/**
 * A ready selection. `apply: null` is inheritance - the saved preference is
 * cleared, so the sidebar follows the default as it changes.
 */
export type NavigationPreset = {
  id: string;
  label: string;
  /** Says what the selection holds, under the switch while it is the current one. */
  hint?: string;
  apply: string[] | null;
};

const sameSelection = (left: readonly string[], right: readonly string[]) =>
  left.length === right.length && left.every((entry) => right.includes(entry));

/**
 * Draft a complete selection before replacing this one presentation field.
 *
 * The ready selections sit first as one switch - the default, the simple
 * assistant where the organization offers one, and everything, unless a
 * surface passes its own `presets` (My navigation's roles) - because most
 * people pick one of those and stop; the lists below are for the rest.
 * `previewAbove` stacks the preview over the list for a surface too narrow for
 * two columns.
 */
export function ConsoleNavigationControls({
  value,
  allowed,
  inherited,
  simple,
  disabled,
  onSave,
  presets: given,
  presetContext,
  preview,
  previewAbove = false,
  onDirtyChange,
  onCancel,
  showUnavailable = true,
  scrollable = false,
}: {
  value: readonly string[] | null | undefined;
  allowed: readonly string[];
  inherited?: readonly string[];
  simple?: readonly string[];
  disabled: boolean;
  onSave: (value: string[] | null, onSaved: () => void) => void;
  presets?: readonly NavigationPreset[];
  /** A scope selector to show alongside the navigation presets. */
  presetContext?: ReactNode;
  preview?: (selection: readonly string[]) => ReactNode;
  previewAbove?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  /** Closes the surface; offered as Cancel until something has changed. */
  onCancel?: () => void;
  showUnavailable?: boolean;
  scrollable?: boolean;
}) {
  const id = useId();
  const t = useTranslations("consoleExperience.presentation");
  const common = useTranslations("common");
  const [draft, setDraft] = useState<string[] | null | undefined>(undefined);
  const stored = draft === undefined ? value : draft;
  const selected = stored ?? inherited ?? allowed;
  const selection = allowed.filter((entry) => selected.includes(entry));
  const dirty = draft !== undefined;
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useUnsavedChanges(id, { dirty, discard: () => setDraft(undefined) });
  const simpleSelection = simple && allowed.filter((entry) => simple.includes(entry));
  const presets: readonly NavigationPreset[] = given ?? [
    { id: "default", label: t("presetDefault"), apply: null },
    ...(simpleSelection ? [{ id: "simple", label: t("simple"), apply: simpleSelection }] : []),
    { id: "all", label: t("presetAll"), apply: [...allowed] },
  ];
  // The first match wins, so where two ready selections hold the same pages
  // the earlier one is lit rather than both.
  const active = presets.find((preset) =>
    preset.apply === null
      ? stored == null
      : stored != null && sameSelection(selection, preset.apply),
  );
  return (
    <div className={cn("space-y-4", scrollable && "flex min-h-0 flex-1 flex-col space-y-0")}>
      <div
        className={cn(
          "space-y-4",
          scrollable && "min-h-0 flex-1 overflow-y-auto overscroll-contain pr-1",
        )}
      >
        <div className={presetContext ? "flex flex-wrap items-start gap-x-6 gap-y-3" : undefined}>
          {presetContext}
          <div className="min-w-0">
            <p
              id={`${id}-presets`}
              className={
                presetContext ? "text-muted-foreground mb-2 text-xs font-medium" : "sr-only"
              }
            >
              {t("presetsLabel")}
            </p>
            <div
              role="radiogroup"
              aria-labelledby={`${id}-presets`}
              className={cn(
                "bg-muted gap-1 rounded-lg p-1",
                presetContext ? "flex flex-wrap" : "grid auto-cols-fr grid-flow-col",
              )}
            >
              {presets.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  role="radio"
                  aria-checked={active?.id === preset.id}
                  disabled={disabled}
                  onClick={() => setDraft(preset.apply)}
                  className={cn(
                    "focus-visible:ring-ring min-h-8 min-w-0 rounded-md px-2 text-sm font-medium transition-colors focus-visible:ring-2 disabled:opacity-50",
                    presetContext && "touch:min-h-11 px-2.5",
                    active?.id === preset.id
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>
        </div>
        {active?.hint && <p className="text-muted-foreground text-xs leading-5">{active.hint}</p>}
        {previewAbove && preview?.(selection)}
        <div className={cn("grid gap-6", preview && !previewAbove && "lg:grid-cols-2")}>
          <ConsoleNavigationSelection
            value={selection}
            allowed={allowed}
            disabled={disabled}
            onChange={setDraft}
            showUnavailable={showUnavailable}
          />
          {!previewAbove && preview?.(selection)}
        </div>
        <p className="text-muted-foreground text-xs leading-5">{t("navigationHint")}</p>
      </div>
      <div
        className={cn(
          "flex flex-wrap justify-end gap-2 border-t pt-4",
          scrollable && "mt-4 shrink-0",
        )}
      >
        {/* Cancel while nothing has changed - a disabled "Discard changes"
            beside a disabled Save left no way out but the corner. */}
        {onCancel && !dirty ? (
          <Button type="button" variant="ghost" disabled={disabled} onClick={onCancel}>
            {common("cancel")}
          </Button>
        ) : (
          <Button
            type="button"
            variant="ghost"
            disabled={disabled || !dirty}
            onClick={() => setDraft(undefined)}
          >
            {t("discard")}
          </Button>
        )}
        <Button
          type="button"
          disabled={disabled || !dirty}
          onClick={() => {
            if (draft !== undefined) onSave(draft, () => setDraft(undefined));
          }}
        >
          {common("save")}
        </Button>
      </div>
    </div>
  );
}

export function ConsoleNavigationSelection({
  value,
  allowed,
  disabled,
  onChange,
  showUnavailable = true,
}: {
  value: readonly string[] | null | undefined;
  allowed: readonly string[];
  disabled: boolean;
  onChange: (selection: string[]) => void;
  showUnavailable?: boolean;
}) {
  const id = useId();
  const nav = useTranslations("nav");
  const selection = allowed.filter((entry) => value == null || value.includes(entry));
  return (
    // One column: the list is read top to bottom like the sidebar it edits.
    <div className="grid gap-y-4">
      {(showUnavailable
        ? CONFIGURABLE_NAVIGATION_GROUPS
        : presentedNavigation(CONFIGURABLE_NAVIGATION_GROUPS, allowed)
      ).map((group) => (
        // A heading and its rows, not a box around each group: the dialog is
        // the box, and eight bordered panels inside it read as eight cards.
        <fieldset key={group.labelKey ?? "main"} disabled={disabled} className="min-w-0">
          <legend className="text-muted-foreground mb-1 px-2 text-xs font-medium">
            {nav(group.labelKey ?? "navigate")}
          </legend>
          <div>
            {group.items.map((item) => (
              <div
                key={item.labelKey}
                // 44px on touch: the rows stack with no gap, and a shorter row
                // would let the next checkbox's touch ring take this row's taps.
                className="hover:bg-muted/40 touch:min-h-11 flex min-h-9 items-center gap-3 rounded-lg px-2"
              >
                <Checkbox
                  id={`${id}-${item.labelKey}`}
                  checked={selection.includes(item.labelKey)}
                  disabled={disabled || !allowed.includes(item.labelKey)}
                  onCheckedChange={(checked) =>
                    onChange(
                      checked === true
                        ? [...selection, item.labelKey]
                        : selection.filter((entry) => entry !== item.labelKey),
                    )
                  }
                />
                <Label
                  htmlFor={`${id}-${item.labelKey}`}
                  className="touch:min-h-11 flex min-h-9 flex-1 items-center gap-2 text-sm font-normal"
                >
                  <item.icon className="text-muted-foreground size-4" aria-hidden />
                  {nav(item.labelKey)}
                </Label>
              </div>
            ))}
          </div>
        </fieldset>
      ))}
    </div>
  );
}
