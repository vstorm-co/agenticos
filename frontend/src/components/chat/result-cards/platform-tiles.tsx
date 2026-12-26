"use client";

import Link from "next/link";
import {
  ArrowUpRight,
  BookOpen,
  Bot,
  CheckCheck,
  FileText,
  FolderKanban,
  GitBranch,
  Library,
  Table2,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { isTaskStatus, type DurableTask } from "@/lib/tasks-api";

export type PlatformObjectKind =
  | "project"
  | "table"
  | "task"
  | "record"
  | "agent"
  | "workflow"
  | "skill"
  | "context"
  | "knowledge";

export interface PlatformObject {
  id: string;
  kind: PlatformObjectKind;
  title: string | null;
  href: string;
  status?: string;
  /** The table a task or a record belongs to. */
  tableId?: string;
  /** The first and last revision of a record this turn wrote. */
  revisions?: { from: number; to: number };
  /** A task as the call answered it, until the board itself is read. */
  task?: DurableTask;
}

/** Each object by its name and kind, for a reader with no session to read it with. */
export function PlatformTiles({ items }: { items: PlatformObject[] }) {
  const t = useTranslations("chat.platformObjects");
  const tasks = useTranslations("durableTasks");
  if (!items.length) return null;
  return (
    <div className="grid max-w-2xl gap-2 sm:grid-cols-2">
      {items.map((item) => {
        const icons = {
          project: FolderKanban,
          table: Table2,
          task: CheckCheck,
          record: CheckCheck,
          agent: Bot,
          workflow: GitBranch,
          skill: BookOpen,
          context: FileText,
          knowledge: Library,
        };
        const Icon = icons[item.kind];
        const knownStatus = isTaskStatus(item.status);
        return (
          <Link
            key={`${item.kind}:${item.id}`}
            href={item.href}
            className="group border-foreground/10 bg-muted/20 hover:border-foreground/20 hover:bg-muted/40 focus-visible:ring-ring step-in flex min-w-0 items-start gap-3 rounded-xl border p-3 transition-colors focus-visible:ring-2 motion-reduce:animate-none"
          >
            <span className="bg-foreground/5 text-muted-foreground grid size-9 shrink-0 place-items-center rounded-lg">
              <Icon className="size-4" aria-hidden />
            </span>
            <span className="min-w-0 flex-1">
              <span className="text-muted-foreground block text-[11px]">{t(item.kind)}</span>
              <span className="text-foreground mt-0.5 block truncate text-sm font-medium">
                {item.title ?? t(item.kind)}
              </span>
              {knownStatus && (
                <span className="text-muted-foreground mt-1 block text-xs">
                  {tasks(`status.${item.status}`)}
                </span>
              )}
            </span>
            <ArrowUpRight
              className="text-muted-foreground mt-1 size-3.5 shrink-0 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 motion-reduce:transform-none"
              aria-hidden
            />
          </Link>
        );
      })}
    </div>
  );
}
