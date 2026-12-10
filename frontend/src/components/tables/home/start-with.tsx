"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import {
  CalendarDays,
  ChartGantt,
  FileText,
  Handshake,
  ListTodo,
  MessagesSquare,
  SquareKanban,
  type LucideIcon,
} from "lucide-react";
import { toast } from "sonner";

import { TableIcon } from "@/components/icons/product-icons";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { ApiError, getErrorMessage } from "@/lib/api-error";
import { createTable } from "@/lib/tables-api";
import type { TableRead, TableTemplate, TableTemplateId } from "@/types/tables";

const TEMPLATE_ICON: Record<TableTemplateId, LucideIcon> = {
  note: FileText,
  calendar: CalendarDays,
  roadmap: ChartGantt,
  crm: Handshake,
  meeting_notes: MessagesSquare,
  sprint: SquareKanban,
};

/** Where the task board sits among the templates, as the issue's row orders them. */
const ORDER: readonly (TableTemplateId | "task_board")[] = [
  "note",
  "task_board",
  "calendar",
  "roadmap",
  "crm",
  "meeting_notes",
  "sprint",
];

/** How many numbered names to try before giving the name conflict to the person. */
const NAME_TRIES = 20;

/**
 * A table from a template, named after it. A name already taken gets the next
 * number ("Note 2"), the way a file manager names a second "Untitled".
 */
export async function createFromTemplate(
  template: TableTemplateId,
  name: string,
  companionName?: string,
): Promise<TableRead> {
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await createTable({
        name: attempt === 1 ? name : `${name} ${attempt}`,
        template,
        // The server numbers a taken companion name itself.
        ...(companionName ? { companion_name: companionName } : {}),
      });
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 409) || attempt >= NAME_TRIES)
        throw error;
    }
  }
}

function Tile({
  icon: Icon,
  name,
  hint,
  disabled,
  onClick,
}: {
  icon: LucideIcon;
  name: string;
  hint: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="bg-card hover:bg-muted/60 active:bg-muted focus-visible:ring-ring flex min-w-0 items-center gap-3 rounded-xl border p-3 text-left transition-colors outline-none focus-visible:ring-2 disabled:opacity-60"
    >
      <span className="bg-muted grid size-9 shrink-0 place-items-center rounded-lg">
        <Icon className="size-4.5" aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold">{name}</span>
        <span className="text-muted-foreground block truncate text-xs">{hint}</span>
      </span>
    </button>
  );
}

/**
 * What a new table starts from: a blank table, the person's task board and each
 * template. A template is made in one step and opened; the task board is the one
 * the person already has; a blank table opens the column dialog.
 */
export function StartWith({
  templates,
  onCreated,
  onTaskBoard,
  onBlank,
}: {
  templates: TableTemplate[];
  onCreated: (table: TableRead) => void;
  onTaskBoard: (() => void) | null;
  onBlank: () => void;
}) {
  const t = useTranslations("pages.tables.home");
  const tErrors = useTranslations("errors");
  const [busy, setBusy] = useState(false);
  const offered = new Set(templates.map((template) => template.id));

  const start = async (template: TableTemplateId) => {
    setBusy(true);
    try {
      onCreated(
        template === "sprint"
          ? await createFromTemplate(
              template,
              t("templates.sprint.tableName"),
              t("templates.sprint.sprintsName"),
            )
          : await createFromTemplate(template, t(`templates.${template}.name`)),
      );
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid gap-2 sm:grid-cols-2" data-tour="tables-start-with">
      <Tile
        icon={TableIcon}
        name={t("templates.blank.name")}
        hint={t("templates.blank.hint")}
        disabled={busy}
        onClick={onBlank}
      />
      {ORDER.map((id) => {
        if (id === "task_board") {
          return (
            onTaskBoard && (
              <Tile
                key={id}
                icon={ListTodo}
                name={t("templates.task_board.name")}
                hint={t("templates.task_board.hint")}
                disabled={busy}
                onClick={onTaskBoard}
              />
            )
          );
        }
        return (
          offered.has(id) && (
            <Tile
              key={id}
              icon={TEMPLATE_ICON[id]}
              name={t(`templates.${id}.name`)}
              hint={t(`templates.${id}.hint`)}
              disabled={busy}
              onClick={() => void start(id)}
            />
          )
        );
      })}
    </div>
  );
}

/**
 * The first step of New table: blank, the task board or a template, in a
 * dialog rather than a row of tiles above every visit's list of tables.
 */
export function NewTableDialog({
  open,
  onOpenChange,
  ...choices
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
} & Parameters<typeof StartWith>[0]) {
  const t = useTranslations("pages.tables.home");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t("chooseTitle")}</DialogTitle>
          <DialogDescription>{t("chooseDescription")}</DialogDescription>
        </DialogHeader>
        <StartWith {...choices} />
      </DialogContent>
    </Dialog>
  );
}
