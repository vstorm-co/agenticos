"use client";

import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { Check, Plus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { useDurableTasks } from "@/hooks/use-durable-tasks";
import { ROUTES } from "@/lib/constants";
import { getDurableTask, type TaskStatus } from "@/lib/tasks-api";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores";
import type { CalendarLayerItem } from "@/types/tables";

/** A date-only value names a day, not the UTC midnight `new Date` would read it as. */
export const dayOf = (start: string) =>
  new Date(/^\d{4}-\d{2}-\d{2}$/.test(start) ? `${start}T00:00` : start);
export const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();

/**
 * The person's tasks, ticked off in place.
 *
 * A ticked one stays, crossed out, until the page is left: the list the server
 * answers with has already dropped it, and a mistaken tick has to be undone.
 */
export function DayTasks({
  tasks,
  now,
  editable,
}: {
  tasks: CalendarLayerItem[];
  now: Date;
  editable: boolean;
}) {
  const [ticked, setTicked] = useState<{ task: CalendarLayerItem; was: TaskStatus; at: number }[]>(
    [],
  );
  const { update } = useDurableTasks();
  const tick = useMutation({
    // The agenda carries no revision, and a task somebody changed since must not be overwritten.
    mutationFn: async ({ task, at }: { task: CalendarLayerItem; at: number }) => {
      const id = task.record_id ?? task.id;
      const undone = ticked.find((entry) => entry.task.id === task.id);
      const current = await getDurableTask(id);
      await update.mutateAsync({ task: current, status: undone ? undone.was : "done" });
      return { task, was: current.status, at, undone: undone !== undefined };
    },
    onSuccess: ({ undone, ...entry }) =>
      setTicked((before) =>
        undone ? before.filter(({ task }) => task.id !== entry.task.id) : [...before, entry],
      ),
  });
  const done = new Set(ticked.map(({ task }) => task.id));
  const shown = tasks.filter((task) => !done.has(task.id));
  // Back in the place it was ticked in, so nothing under the pointer moves.
  for (const { task, at } of ticked) shown.splice(at, 0, task);

  return (
    <ul>
      {shown.map((task, index) => (
        <li key={task.id} className="flex min-h-11 items-center gap-3 py-1.5">
          <Tick
            title={task.title}
            done={done.has(task.id)}
            disabled={!editable || tick.isPending || task.table_id === null}
            onClick={() => tick.mutate({ task, at: index })}
          />
          <TaskLink task={task} now={now} done={done.has(task.id)} />
        </li>
      ))}
    </ul>
  );
}

function Tick({
  title,
  done,
  disabled,
  onClick,
}: {
  title: string;
  done: boolean;
  disabled: boolean;
  onClick: () => void;
}) {
  const t = useTranslations("dashboard.myDay");
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={done}
      aria-label={t("tick", { task: title })}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "touch-hit relative grid size-5 shrink-0 place-items-center rounded-full border transition-colors",
        done
          ? "bg-foreground text-background border-foreground"
          : "border-foreground/30 enabled:hover:border-foreground",
      )}
    >
      {done ? <Check className="size-3" aria-hidden /> : null}
    </button>
  );
}

function TaskLink({ task, now, done }: { task: CalendarLayerItem; now: Date; done: boolean }) {
  const t = useTranslations("dashboard.myDay");
  const locale = useLocale();
  const due = dayOf(task.start);
  return (
    <>
      <Link
        href={
          task.table_id && task.record_id
            ? ROUTES.TABLE_RECORD(task.table_id, task.record_id)
            : ROUTES.TABLES
        }
        className={cn(
          "min-w-0 flex-1 truncate text-sm font-medium hover:underline",
          done && "text-muted-foreground line-through",
        )}
      >
        {task.title}
      </Link>
      <span className="text-muted-foreground shrink-0 text-xs">
        {sameDay(due, now)
          ? t("dueToday")
          : new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(due)}
      </span>
    </>
  );
}

/** A line that becomes a field: a title and Enter make a task of one's own, due today. */
export function AddTask() {
  const t = useTranslations("dashboard.myDay");
  const user = useAuthStore((state) => state.user?.id ?? null);
  const { create } = useDurableTasks();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const field = useRef<HTMLInputElement>(null);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-muted-foreground hover:text-foreground flex min-h-11 w-full items-center gap-3 rounded-xl text-sm transition-colors"
      >
        <Plus className="size-5 p-0.5" aria-hidden />
        {t("addTask")}
      </button>
    );
  }
  return (
    <form
      className="flex min-h-11 items-center gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        const name = title.trim();
        if (!name || create.isPending) return;
        const today = new Date();
        today.setHours(23, 59, 0, 0);
        create.mutate(
          {
            title: name,
            description: "",
            status: "planned",
            next_actor: "user",
            scope: "private",
            assignee_user_id: user,
            assignee_agent_id: null,
            start_at: null,
            due_at: today.toISOString(),
          },
          {
            onSuccess: () => {
              setTitle("");
              field.current?.focus();
            },
          },
        );
      }}
    >
      <span className="border-foreground/30 size-5 shrink-0 rounded-full border border-dashed" />
      <input
        ref={field}
        autoFocus
        value={title}
        maxLength={160}
        aria-label={t("addTask")}
        aria-invalid={create.isError || undefined}
        placeholder={t("taskPlaceholder")}
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => event.key === "Escape" && setOpen(false)}
        onBlur={() => !title.trim() && setOpen(false)}
        className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-sm outline-none max-md:text-base"
      />
    </form>
  );
}
