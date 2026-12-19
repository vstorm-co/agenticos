"use client";

import { useTranslations } from "next-intl";
import {
  Archive,
  ArrowDown,
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  ArrowUp,
  ChevronDown,
  EyeOff,
  Pencil,
  Sparkles,
} from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui";
import {
  COLUMN_CONVERSIONS,
  FILLABLE_COLUMN_TYPES,
  UNSORTABLE_TYPES,
  type ColumnDef,
  type RecordSort,
} from "@/types/tables";
import { ColumnTypeIcon } from "./column-type-icon";

export interface ColumnActions {
  onSort: (sort: RecordSort) => void;
  /** Absent for a caller who may work on the table but not change its columns. */
  onRename?: (column: ColumnDef) => void;
  /** Absent with `onRename`; offered only for a column whose values read as another type. */
  onChangeType?: (column: ColumnDef) => void;
  /** Absent with `onRename`; offered only for a column of a type an agent can fill. */
  onFill?: (column: ColumnDef) => void;
  onHide: (column: ColumnDef) => void;
  onArchive?: (column: ColumnDef) => void;
  /** Move the column one place along the screen; the keyboard's and a phone's way to drag it. */
  onMove?: (column: ColumnDef, step: -1 | 1) => void;
  /** Whether there is a column on that side to move past. */
  canMove?: (column: ColumnDef, step: -1 | 1) => boolean;
}

/**
 * A column's header for someone who may change the table: its label, which way
 * the grid is sorted by it, and a menu of what can be done with it.
 *
 * Sorting and hiding change only what this screen shows, until the view is
 * saved. Renaming, changing the type and archiving change the table for
 * everyone, each as one new schema version - the same one the Columns dialog
 * would write. A type is offered only where the column's values can read as
 * another, and the change shows what it does to them before it is made.
 */
export function ColumnHeaderMenu({
  column,
  sort,
  actions,
}: {
  column: ColumnDef;
  sort: RecordSort;
  actions: ColumnActions;
}) {
  const t = useTranslations("tables.columnMenu");
  const sortedHere = sort.by === column.id ? sort.direction : null;
  const sortable = !UNSORTABLE_TYPES.has(column.type);

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className="group/header hover:text-foreground data-[state=open]:text-foreground inline-flex items-center gap-1.5 normal-case outline-none"
        aria-label={t("open", { column: column.label })}
      >
        <ColumnTypeIcon type={column.type} />
        {column.label}
        {column.fill && (
          <Sparkles
            aria-label={t("filledByAgent")}
            role="img"
            className="text-muted-foreground size-3"
          />
        )}
        {sortedHere === "asc" && <ArrowUp aria-hidden="true" className="size-3" />}
        {sortedHere === "desc" && <ArrowDown aria-hidden="true" className="size-3" />}
        {/* The menu's caret only where the pointer, focus or an open menu is: a
            caret on every heading at rest drowned the one sort arrow. */}
        <ChevronDown
          aria-hidden="true"
          className="touch:opacity-60 size-3 opacity-0 transition-opacity group-hover/header:opacity-60 group-focus-visible/header:opacity-60 group-data-[state=open]/header:opacity-60 motion-reduce:transition-none"
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-52 normal-case">
        {sortable && (
          <>
            <DropdownMenuItem onSelect={() => actions.onSort({ by: column.id, direction: "asc" })}>
              <ArrowUp className="size-4" /> {t("sortAsc")}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => actions.onSort({ by: column.id, direction: "desc" })}>
              <ArrowDown className="size-4" /> {t("sortDesc")}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
          </>
        )}
        {actions.onRename && (
          <DropdownMenuItem onSelect={() => actions.onRename?.(column)}>
            <Pencil className="size-4" /> {t("rename")}
          </DropdownMenuItem>
        )}
        {actions.onChangeType && COLUMN_CONVERSIONS[column.type].length > 0 && (
          <DropdownMenuItem onSelect={() => actions.onChangeType?.(column)}>
            <ArrowLeftRight className="size-4" /> {t("changeType")}
          </DropdownMenuItem>
        )}
        {actions.onFill && FILLABLE_COLUMN_TYPES.has(column.type) && (
          <DropdownMenuItem onSelect={() => actions.onFill?.(column)}>
            <Sparkles className="size-4" /> {column.fill ? t("fillSettings") : t("fill")}
          </DropdownMenuItem>
        )}
        {actions.onMove && (
          <>
            <DropdownMenuItem
              disabled={!actions.canMove?.(column, -1)}
              onSelect={() => actions.onMove?.(column, -1)}
            >
              <ArrowLeft className="size-4" /> {t("moveLeft")}
            </DropdownMenuItem>
            <DropdownMenuItem
              disabled={!actions.canMove?.(column, 1)}
              onSelect={() => actions.onMove?.(column, 1)}
            >
              <ArrowRight className="size-4" /> {t("moveRight")}
            </DropdownMenuItem>
          </>
        )}
        <DropdownMenuItem onSelect={() => actions.onHide(column)}>
          <EyeOff className="size-4" /> {t("hide")}
        </DropdownMenuItem>
        {actions.onArchive && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="text-destructive"
              onSelect={() => actions.onArchive?.(column)}
            >
              <Archive className="size-4" /> {t("archive")}
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
