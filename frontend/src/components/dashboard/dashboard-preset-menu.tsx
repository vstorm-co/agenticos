"use client";

import { BookmarkPlus, Check, ChevronDown, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import type { DashboardPreset } from "@/lib/dashboard-preset-api";
import { cn } from "@/lib/utils";

interface DashboardPresetMenuProps {
  presets: DashboardPreset[];
  isDefault: boolean;
  /** The saved layout the page looks exactly like now, if there is one. */
  appliedId: string | null;
  canSave: boolean;
  onUseDefault: () => void;
  onApply: (preset: DashboardPreset) => void;
  onSaveCurrent: () => void;
  onStartEmpty: () => void;
  onDelete: (presetId: string) => Promise<void>;
}

const ROW =
  "hover:bg-accent focus-visible:ring-ring flex min-h-9 w-full min-w-0 items-center gap-2 rounded-lg px-2 text-left text-sm outline-none focus-visible:ring-2 disabled:opacity-50 max-md:min-h-11 [&_svg]:size-4 [&_svg]:shrink-0";

/** The layouts to arrange from: the default, the saved ones and an empty page. */
export function DashboardPresetMenu({
  presets,
  isDefault,
  appliedId,
  canSave,
  onUseDefault,
  onApply,
  onSaveCurrent,
  onStartEmpty,
  onDelete,
}: DashboardPresetMenuProps) {
  const t = useTranslations("dashboard");
  const [open, setOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const pick = (action: () => void) => () => {
    setOpen(false);
    action();
  };
  const remove = async (preset: DashboardPreset) => {
    setDeleting(true);
    try {
      await onDelete(preset.id);
      toast.success(t("presets.deleted", { name: preset.name }));
    } catch {
      toast.error(t("presets.deleteFailed"));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="secondary" size="sm" className="max-md:h-12 max-md:rounded-full">
          {t("presets.menu")}
          <ChevronDown aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64 p-1">
        <button type="button" className={ROW} aria-pressed={isDefault} onClick={pick(onUseDefault)}>
          <Check className={cn(!isDefault && "invisible")} aria-hidden />
          {t("presets.default")}
        </button>
        {presets.map((preset) => (
          <div key={preset.id} className="group/preset flex items-center">
            <button
              type="button"
              className={ROW}
              aria-pressed={preset.id === appliedId}
              onClick={pick(() => onApply(preset))}
            >
              <Check className={cn(preset.id !== appliedId && "invisible")} aria-hidden />
              <span className="truncate">{preset.name}</span>
            </button>
            <Button
              variant="destructive-ghost"
              size="icon"
              disabled={deleting}
              aria-label={t("presets.delete", { name: preset.name })}
              className="touch-hit touch:opacity-100 size-8 shrink-0 opacity-0 transition-opacity group-hover/preset:opacity-100 focus-visible:opacity-100"
              onClick={() => void remove(preset)}
            >
              <Trash2 aria-hidden />
            </Button>
          </div>
        ))}
        <div className="bg-border my-1 h-px" />
        <button type="button" className={ROW} disabled={!canSave} onClick={pick(onSaveCurrent)}>
          <BookmarkPlus aria-hidden />
          {t("presets.saveCurrent")}
        </button>
        <button type="button" className={ROW} onClick={pick(onStartEmpty)}>
          <Plus aria-hidden />
          {t("presets.newBlank")}
        </button>
      </PopoverContent>
    </Popover>
  );
}
