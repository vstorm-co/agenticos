"use client";

import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  GripVertical,
  MoreHorizontal,
  Trash2,
} from "lucide-react";
import { useTranslations } from "next-intl";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Input,
} from "@/components/ui";
import type { DividerEntry } from "@/lib/dashboard/layouts";
import { cn } from "@/lib/utils";

interface SectionDividerCardProps {
  entry: DividerEntry;
  dragging: boolean;
  onLabelChange: (label: string) => void;
  onMove: (direction: -1 | 1) => void;
  onToggleCollapse: () => void;
  /** Removing a section keeps its cards; they join the section above. */
  onRemove: () => void;
}

/** A section's heading while its page is being arranged: a grip, its name and a menu. */
export function SectionDividerCard({
  entry,
  dragging,
  onLabelChange,
  onMove,
  onToggleCollapse,
  onRemove,
}: SectionDividerCardProps) {
  const t = useTranslations("dashboard");
  const title = entry.label.trim() || t("edit.untitledSection");
  const Fold = entry.collapsed ? ChevronRight : ChevronDown;
  return (
    <div className={cn("flex items-center gap-1 rounded-xl", dragging && "dash-dragging")}>
      <span
        data-section-grip
        data-grip
        role="presentation"
        aria-hidden
        className="text-muted-foreground grid size-8 shrink-0 cursor-grab touch-none place-items-center active:cursor-grabbing max-md:size-11"
      >
        <GripVertical className="size-4" />
      </span>
      <Input
        data-no-drag
        value={entry.label}
        maxLength={60}
        aria-label={t("edit.sectionLabel")}
        placeholder={t("edit.sectionPlaceholder")}
        className="h-9 min-w-0 flex-1 border-transparent bg-transparent font-semibold shadow-none max-md:h-11"
        onChange={(event) => onLabelChange(event.target.value)}
      />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            data-no-drag
            className="text-muted-foreground hover:text-foreground size-8 max-md:size-11"
            aria-label={t("edit.optionsFor", { title })}
          >
            <MoreHorizontal aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={onToggleCollapse}>
            <Fold aria-hidden />
            {t(entry.collapsed ? "edit.expandSection" : "edit.collapseSection")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => onMove(-1)}>
            <ArrowUp aria-hidden />
            {t("edit.moveUp")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => onMove(1)}>
            <ArrowDown aria-hidden />
            {t("edit.moveDown")}
          </DropdownMenuItem>
          <DropdownMenuItem className="text-destructive focus:text-destructive" onSelect={onRemove}>
            <Trash2 aria-hidden />
            {t("edit.removeSection")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
