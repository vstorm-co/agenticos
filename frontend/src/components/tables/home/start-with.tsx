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
      className="bg-card hover:bg-muted/50 focus-visible:ring-ring flex min-w-0 flex-col items-start gap-1 rounded-xl border p-4 text-left transition-colors outline-none focus-visible:ring-2 disabled:opacity-60"
    >
      <Icon className="mb-2 size-5" aria-hidden />
      <span className="w-full truncate font-semibold">{name}</span>
      <span className="text-muted-foreground w-full truncate text-sm">{hint}</span>
    </button>
  );
}

/**
 * The row a new table starts from: each template, the person's task board, and a
 * blank table. A template is made in one step and opened; the task board is the one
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
    <section
      aria-labelledby="tables-start-with"
      className="space-y-3"
      data-tour="tables-start-with"
    >
      <h2
        id="tables-start-with"
        className="text-muted-foreground text-xs font-medium tracking-wide uppercase"
      >
        {t("startWith")}
      </h2>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-8">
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
        <Tile
          icon={TableIcon}
          name={t("templates.blank.name")}
          hint={t("templates.blank.hint")}
          disabled={busy}
          onClick={onBlank}
        />
      </div>
    </section>
  );
}
