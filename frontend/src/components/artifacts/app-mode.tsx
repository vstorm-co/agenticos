"use client";

import { Eye, Pencil } from "lucide-react";
import { useTranslations } from "next-intl";
import { IconButton } from "@/components/ui";

export function AppMode({
  preview,
  change,
}: {
  preview: boolean;
  change: (preview: boolean) => void;
}) {
  const t = useTranslations("appWorkspace");
  return (
    <div
      className="bg-muted/70 inline-flex shrink-0 items-center rounded-full p-0.5"
      data-view-switch
    >
      {([false, true] as const).map((value) => (
        <IconButton
          key={String(value)}
          aria-label={t(value ? "preview" : "edit")}
          aria-pressed={preview === value}
          className="text-muted-foreground aria-pressed:bg-background aria-pressed:text-foreground size-8 rounded-full aria-pressed:shadow-sm max-md:size-10"
          onClick={() => change(value)}
        >
          {value ? <Eye /> : <Pencil />}
        </IconButton>
      ))}
    </div>
  );
}
