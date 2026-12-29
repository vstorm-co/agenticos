"use client";

import {
  ArrowDown,
  ArrowDownAZ,
  ArrowDownZA,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Columns3,
  EyeOff,
  Flag,
  ListFilter,
  RotateCcw,
  Rows3,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";
import { CONTROL_FOCUS } from "./control-styles";
import type { Column, TableSort } from "./data-table-model";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./dropdown-menu";
import type { TableView } from "./use-table-view";

interface MenuProps<T> {
  view: TableView<T>;
  column: Column<T>;
}

/** A sheet's rows are the height of a thumb, whatever role they carry. */
const PHONE_ITEM = "max-md:min-h-12 max-md:rounded-2xl max-md:px-3.5 max-md:text-base";

function sortIcon(kind: Column<unknown>["kind"], dir: TableSort["dir"]) {
  if (kind === "status") return Flag;
  if (kind === "text" || kind === "choice") return dir === "asc" ? ArrowDownAZ : ArrowDownZA;
  return dir === "desc" ? ArrowDown : ArrowUp;
}

/** One menu for a heading, a chip and the columns icon: a sheet from the bottom edge on a phone. */
function MenuPanel({
  label,
  align = "start",
  children,
}: {
  label: string;
  align?: "start" | "end";
  children: ReactNode;
}) {
  const phone = usePhoneLayout();
  return (
    <DropdownMenuContent
      align={align}
      aria-label={label}
      data-phone-actions={phone || undefined}
      className={cn("scrollbar-thin", !phone && "w-60")}
      onClick={(event) => event.stopPropagation()}
    >
      {children}
    </DropdownMenuContent>
  );
}

/** A value to tick. The menu stays open: people tick more than one. */
function TickItem({
  checked,
  onToggle,
  icon,
  children,
}: {
  checked: boolean;
  onToggle: () => void;
  icon?: ReactNode;
  children: ReactNode;
}) {
  return (
    <DropdownMenuItem
      role="menuitemcheckbox"
      aria-checked={checked}
      className={PHONE_ITEM}
      onSelect={(event) => {
        event.preventDefault();
        onToggle();
      }}
    >
      <span
        aria-hidden
        className={cn(
          "grid size-4 shrink-0 place-items-center rounded-[5px] border",
          checked ? "bg-foreground text-background border-transparent" : "border-foreground/30",
        )}
      >
        {checked && <Check className="size-3" strokeWidth={3} />}
      </span>
      {icon}
      <span className="min-w-0 truncate">{children}</span>
    </DropdownMenuItem>
  );
}

/** Text to look for in the column. An item of the menu, so the arrow keys reach it. */
function ContainsItem<T>({ view, column }: MenuProps<T>) {
  const t = useTranslations("ui.table");
  const input = useRef<HTMLInputElement>(null);
  const filter = view.filterOf(column);
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") return;
    // Letters are the search here, not the menu's own jump to an item.
    event.stopPropagation();
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const own = event.currentTarget.closest("[data-contains]");
    const items = [
      ...(own?.closest('[role="menu"]')?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? []),
    ];
    const step = event.key === "ArrowDown" ? 1 : -1;
    items[items.findIndex((item) => item === own) + step]?.focus();
  };
  return (
    <DropdownMenuItem
      data-contains
      className={cn(PHONE_ITEM, "focus:bg-transparent data-[highlighted]:bg-transparent")}
      onFocus={() => input.current?.focus()}
      onPointerMove={(event) => event.preventDefault()}
      onPointerLeave={(event) => event.preventDefault()}
      onSelect={(event) => event.preventDefault()}
    >
      <Search className="text-muted-foreground" aria-hidden />
      <input
        ref={input}
        value={typeof filter === "string" ? filter : ""}
        onChange={(event) => view.setFilter(column, event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={t("contains")}
        aria-label={t("containsIn", { column: view.label(column) })}
        className="placeholder:text-muted-foreground w-full min-w-0 bg-transparent outline-none"
      />
    </DropdownMenuItem>
  );
}

/** Everything one column can do, in the same order for every column. */
function ColumnItems<T>({ view, column }: MenuProps<T>) {
  const t = useTranslations("ui.table");
  const options = view.optionsOf(column);
  const chosen = view.filterOf(column);
  const total = view.totalOf(column);
  const sections: ReactNode[] = [];

  if (view.canSort(column))
    sections.push(
      view.sortDirections(column).map((dir) => {
        const Icon = sortIcon(column.kind, dir);
        return (
          <DropdownMenuCheckboxItem
            key={dir}
            className={PHONE_ITEM}
            checked={view.sort?.by === column.key && view.sort.dir === dir}
            onCheckedChange={() => view.toggleSort(column, dir)}
          >
            <Icon aria-hidden />
            {view.sortWord(column, dir)}
          </DropdownMenuCheckboxItem>
        );
      }),
    );
  if (view.canContain(column)) sections.push(<ContainsItem view={view} column={column} />);
  if (options.length > 0)
    sections.push(
      <div className="max-h-72 scrollbar-thin overflow-y-auto max-md:max-h-none">
        {options.map((option) => (
          <TickItem
            key={option.value}
            checked={chosen.includes(option.value)}
            onToggle={() => view.toggleOption(column, option.value)}
            icon={option.icon}
          >
            {option.label}
          </TickItem>
        ))}
      </div>,
    );
  if (view.canGroup(column) || view.canHide(column))
    sections.push(
      <>
        {view.canGroup(column) && (
          <DropdownMenuCheckboxItem
            className={PHONE_ITEM}
            checked={view.group?.key === column.key}
            onCheckedChange={(on) => view.setGroup(on ? column : null)}
          >
            <Rows3 aria-hidden />
            {t("group")}
          </DropdownMenuCheckboxItem>
        )}
        {view.canHide(column) && (
          <DropdownMenuItem className={PHONE_ITEM} onSelect={() => view.show(column, false)}>
            <EyeOff aria-hidden />
            {t("hide")}
          </DropdownMenuItem>
        )}
      </>,
    );
  if (total !== null)
    sections.push(
      <div className="flex justify-between gap-4 px-2.5 py-2 text-sm">
        <span className="text-muted-foreground">{t("total")}</span>
        <span className="font-medium tabular-nums">{total}</span>
      </div>,
    );

  return sections.map((section, index) => (
    <div key={index} role="none">
      {index > 0 && <DropdownMenuSeparator />}
      {section}
    </div>
  ));
}

/** Whether opening the heading would show anything at all. */
function hasMenu<T>(view: TableView<T>, column: Column<T>): boolean {
  return (
    column.kind !== undefined &&
    (view.canSort(column) ||
      view.canContain(column) ||
      view.optionsOf(column).length > 0 ||
      view.canHide(column))
  );
}

/**
 * A heading that is one button over its whole cell. The arrow and the filter mark
 * stay while they are true; the chevron only answers the pointer or the focus.
 */
export function HeadingMenu<T>({ view, column }: MenuProps<T>) {
  if (!hasMenu(view, column)) return column.header;
  const sorted = view.sort?.by === column.key ? view.sort.dir : null;
  const filtered = view.filterOf(column).length > 0;
  const Arrow = sorted === "asc" ? ArrowUp : ArrowDown;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className={cn(
            CONTROL_FOCUS,
            "group/heading hover:bg-foreground/[0.05] data-[state=open]:bg-foreground/[0.07] -mx-2 flex min-h-9 w-[calc(100%+1rem)] touch-manipulation items-center gap-1.5 rounded-[10px] px-2 focus-visible:-outline-offset-2 max-md:min-h-11",
            // The marks stand before a right-aligned heading, so it stays over its figures.
            column.align === "right" && "flex-row-reverse",
          )}
        >
          <span className="truncate">{column.header}</span>
          {filtered && <ListFilter className="size-3.5 shrink-0" aria-hidden />}
          {sorted ? (
            <Arrow className="size-3.5 shrink-0" aria-hidden />
          ) : (
            !filtered && (
              <ChevronDown
                className="text-muted-foreground size-3.5 shrink-0 opacity-0 transition-opacity group-hover/heading:opacity-100 group-focus-visible/heading:opacity-100 group-data-[state=open]/heading:opacity-100 motion-reduce:transition-none max-md:hidden"
                aria-hidden
              />
            )
          )}
        </button>
      </DropdownMenuTrigger>
      <MenuPanel label={view.label(column)} align={column.align === "right" ? "end" : "start"}>
        <ColumnItems view={view} column={column} />
      </MenuPanel>
    </DropdownMenu>
  );
}

function ResetItem<T>({ view }: { view: TableView<T> }) {
  const t = useTranslations("ui.table");
  if (!view.changed) return null;
  return (
    <>
      <DropdownMenuSeparator />
      <DropdownMenuItem className={PHONE_ITEM} onSelect={view.reset}>
        <RotateCcw aria-hidden />
        {t("reset")}
      </DropdownMenuItem>
    </>
  );
}

/** Which columns are on screen, at the end of the heading row. */
export function ColumnsMenu<T>({ view }: { view: TableView<T> }) {
  const t = useTranslations("ui.table");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={t("columns")}
          title={t("columns")}
          className={cn(
            CONTROL_FOCUS,
            "text-muted-foreground hover:bg-foreground/[0.05] hover:text-foreground data-[state=open]:bg-foreground/[0.07] touch:size-11 ms-auto grid size-9 shrink-0 place-items-center rounded-[10px]",
          )}
        >
          <Columns3 className="size-4" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <MenuPanel label={t("columns")} align="end">
        {view.named.filter(view.canHide).map((column) => (
          <TickItem
            key={column.key}
            checked={view.isShown(column)}
            onToggle={() => view.show(column, !view.isShown(column))}
          >
            {view.label(column)}
          </TickItem>
        ))}
        <ResetItem view={view} />
      </MenuPanel>
    </DropdownMenu>
  );
}

/** What a filter narrows to, short enough for a chip. */
function filterWords<T>(view: TableView<T>, column: Column<T>): string {
  const filter = view.filterOf(column);
  if (typeof filter === "string") return filter && `“${filter}”`;
  const options = view.optionsOf(column);
  const words = filter.map(
    (value) => options.find((option) => option.value === value)?.label ?? value,
  );
  const rest = words.length - 2;
  return words.slice(0, 2).join(", ") + (rest > 0 ? ` +${rest}` : "");
}

/** A phone has no row of headings to press: one button lists the columns, each opening its own menu. */
export function TableSheet<T>({ view, className }: { view: TableView<T>; className?: string }) {
  const t = useTranslations("ui.table");
  const [key, setKey] = useState<string | null>(null);
  const column = view.named.find((entry) => entry.key === key);
  const offered = view.named.filter((entry) => hasMenu(view, entry));
  if (offered.length === 0) return null;
  const now = (entry: Column<T>) =>
    [
      view.sort?.by === entry.key && view.sortWord(entry, view.sort.dir),
      filterWords(view, entry),
      view.group?.key === entry.key && t("grouped"),
    ]
      .filter(Boolean)
      .join(", ");
  return (
    <DropdownMenu onOpenChange={(open) => open && setKey(null)}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          data-table-sheet
          aria-label={t("sortAndFilter")}
          className={cn(
            CONTROL_FOCUS,
            "bg-control grid size-11! shrink-0 touch-manipulation place-items-center rounded-full",
            className,
          )}
        >
          <SlidersHorizontal className="size-4" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <MenuPanel label={column ? view.label(column) : t("sortAndFilter")} align="end">
        {column ? (
          <>
            <DropdownMenuItem
              className={cn(PHONE_ITEM, "font-semibold")}
              aria-label={t("allColumns")}
              onSelect={(event) => {
                event.preventDefault();
                setKey(null);
              }}
            >
              <ChevronLeft className="rtl:rotate-180" aria-hidden />
              {view.label(column)}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <ColumnItems view={view} column={column} />
          </>
        ) : (
          <>
            {offered.map((entry) =>
              view.isShown(entry) ? (
                <DropdownMenuItem
                  key={entry.key}
                  className={PHONE_ITEM}
                  onSelect={(event) => {
                    event.preventDefault();
                    setKey(entry.key);
                  }}
                >
                  <span className="shrink-0">{view.label(entry)}</span>
                  <span className="text-muted-foreground ms-auto min-w-0 truncate text-sm">
                    {now(entry)}
                  </span>
                  <ChevronRight
                    className="text-muted-foreground shrink-0 rtl:rotate-180"
                    aria-hidden
                  />
                </DropdownMenuItem>
              ) : (
                <TickItem key={entry.key} checked={false} onToggle={() => view.show(entry, true)}>
                  {view.label(entry)}
                </TickItem>
              ),
            )}
            <ResetItem view={view} />
          </>
        )}
      </MenuPanel>
    </DropdownMenu>
  );
}

function Chip({
  name,
  value,
  clearLabel,
  onClear,
  onOpenChange,
  children,
}: {
  name: string;
  value: string;
  clearLabel: string;
  onClear: () => void;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <span className="border-border inline-flex h-8 max-w-full min-w-0 items-center rounded-full border text-sm max-md:h-11">
      <DropdownMenu onOpenChange={onOpenChange}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            className={cn(
              CONTROL_FOCUS,
              "hover:bg-foreground/[0.05] flex h-full min-w-0 items-center gap-1.5 rounded-s-full ps-3 pe-1",
            )}
          >
            <span className="text-muted-foreground shrink-0">{name}</span>
            <span className="truncate font-medium">{value}</span>
          </button>
        </DropdownMenuTrigger>
        <MenuPanel label={name}>{children}</MenuPanel>
      </DropdownMenu>
      <button
        type="button"
        aria-label={clearLabel}
        onClick={onClear}
        className={cn(
          CONTROL_FOCUS,
          "text-muted-foreground hover:text-foreground grid h-full w-8 shrink-0 place-items-center rounded-e-full max-md:w-10",
        )}
      >
        <X className="size-3.5" aria-hidden />
      </button>
    </span>
  );
}

/** What narrows or groups the rows, on one line that exists only while something does. */
export function TableChips<T>({ view }: { view: TableView<T> }) {
  const t = useTranslations("ui.table");
  // Its last value unticked, a chip stays until its menu closes, which hangs from it.
  const [open, setOpen] = useState<string | null>(null);
  const chips = view.named.filter(
    (column) => column.key === open || view.filtered.includes(column),
  );
  const { group } = view;
  if (chips.length === 0 && !group) return null;
  return (
    <>
      {chips.map((column) => (
        <Chip
          key={column.key}
          name={view.label(column)}
          value={filterWords(view, column) || t("any")}
          clearLabel={t("clearOne", { column: view.label(column) })}
          onClear={() => view.setFilter(column, [])}
          onOpenChange={(next) => setOpen(next ? column.key : null)}
        >
          <ColumnItems view={view} column={column} />
        </Chip>
      ))}
      {group && (
        <Chip
          name={t("grouped")}
          value={view.label(group)}
          clearLabel={t("ungroup")}
          onClear={() => view.setGroup(null)}
          onOpenChange={() => undefined}
        >
          <ColumnItems view={view} column={group} />
        </Chip>
      )}
      {chips.length + Number(group !== null) > 1 && (
        <button
          type="button"
          onClick={view.clear}
          className={cn(
            CONTROL_FOCUS,
            "text-muted-foreground hover:text-foreground h-8 rounded-full px-2 text-sm max-md:h-11",
          )}
        >
          {t("clear")}
        </button>
      )}
    </>
  );
}
