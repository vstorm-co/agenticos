"use client";

import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";

import { Checkbox } from "@/components/ui";
import { Label } from "@/components/ui/label";
import type { SchemaUpdate, TypeChangePreview } from "@/types/tables";

/**
 * What the person agreed to empty: by column, the `losses` of the preview they
 * confirmed. A later preview with other losses - another type, another value
 * written meanwhile - no longer matches, so the agreement lapses with it.
 */
export type ClearConsent = ReadonlyMap<string, string>;

function agreed(preview: TypeChangePreview, cleared: ClearConsent): boolean {
  return cleared.get(preview.column_id) === preview.losses;
}

/**
 * Whether a type change still waits on the person: a column holds values that do
 * not convert, and they have not agreed to empty exactly these - or cannot, the
 * column being required.
 */
export function blockedBy(previews: TypeChangePreview[], cleared: ClearConsent): boolean {
  return previews.some(
    (preview) => preview.unconvertible > 0 && (!preview.can_clear || !agreed(preview, cleared)),
  );
}

/**
 * The agreement a save sends: only for the previews on screen now, each with the
 * losses it showed, so a stale or missing preview sends none and the server
 * refuses rather than emptying what the person did not see (#3959 review).
 */
export function clearing(
  previews: TypeChangePreview[],
  cleared: ClearConsent,
): Pick<SchemaUpdate, "clear_unconvertible" | "expected_losses"> {
  const kept = previews.filter((preview) => preview.unconvertible > 0 && agreed(preview, cleared));
  return {
    clear_unconvertible: kept.map((preview) => preview.column_id),
    expected_losses: Object.fromEntries(kept.map((preview) => [preview.column_id, preview.losses])),
  };
}

/**
 * What a type change does to one column's values: how many are rewritten and
 * stay as they are, a few examples, and - for values that do not read as the new
 * type - the choice to empty them, their old values kept in each record's history.
 */
export function TypeChangeSummary({
  preview,
  cleared,
  onClearedChange,
}: {
  preview: TypeChangePreview;
  cleared: boolean;
  onClearedChange: (cleared: boolean) => void;
}) {
  const t = useTranslations("tables.typeChange");
  const tTypes = useTranslations("tables.schema.types");
  const to = tTypes(preview.to_type);
  const clearId = `clear-${preview.column_id}`;

  return (
    <div className="bg-muted/40 space-y-2 rounded-md p-3 text-xs">
      <p>
        {t("counts", { rewritten: preview.rewritten, unchanged: preview.unchanged })}
        {preview.unconvertible > 0 && (
          <>
            {" "}
            <span className="font-medium text-amber-700 dark:text-amber-400">
              {t("unconvertible", { count: preview.unconvertible, to })}
            </span>
          </>
        )}
      </p>
      {preview.examples.length > 0 && (
        <ul className="space-y-1" aria-label={t("examples")}>
          {preview.examples.map((example, index) => (
            <li key={index} className="flex min-w-0 items-center gap-2">
              <span className="truncate font-mono">{example.before || t("blank")}</span>
              <ArrowRight className="text-muted-foreground size-3 shrink-0" aria-hidden />
              {example.after === null ? (
                <span className="text-amber-700 dark:text-amber-400">{t("noReading")}</span>
              ) : (
                <span className="truncate font-mono">{example.after || t("blank")}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {preview.unconvertible > 0 &&
        (preview.can_clear ? (
          <div className="flex items-start gap-2">
            <Checkbox
              id={clearId}
              checked={cleared}
              onCheckedChange={(checked) => onClearedChange(checked === true)}
            />
            <Label htmlFor={clearId} className="text-xs leading-snug font-normal">
              {t("clear", { count: preview.unconvertible })}
            </Label>
          </div>
        ) : (
          <p className="text-muted-foreground">{t("required")}</p>
        ))}
    </div>
  );
}
