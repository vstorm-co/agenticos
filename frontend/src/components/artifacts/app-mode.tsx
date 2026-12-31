"use client";

import { Eye, Pencil } from "lucide-react";
import { useTranslations } from "next-intl";
import { SEGMENTED_CLASS, segment } from "@/components/dashboard/segmented";
import { cn } from "@/lib/utils";

/** Preview or Edit: the one switch between the two, in the same place in both. */
export function AppMode({
  preview,
  change,
}: {
  preview: boolean;
  change: (preview: boolean) => void;
}) {
  const t = useTranslations("appWorkspace");
  const tc = useTranslations("common");
  return (
    <div className={SEGMENTED_CLASS} data-view-switch>
      {([true, false] as const).map((value) => (
        <button
          key={String(value)}
          type="button"
          aria-label={value ? t("preview") : tc("edit")}
          aria-pressed={preview === value}
          className={cn(segment(preview === value), "min-h-8 max-md:min-w-10 max-md:px-0")}
          onClick={() => {
            if (preview !== value) change(value);
          }}
        >
          {value ? (
            <Eye className="size-3.5" aria-hidden />
          ) : (
            <Pencil className="size-3.5" aria-hidden />
          )}
          <span className="max-md:hidden">{value ? t("preview") : tc("edit")}</span>
        </button>
      ))}
    </div>
  );
}
