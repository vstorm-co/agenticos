"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { RowActions } from "@/components/ui/row-actions";
import { Skeleton } from "@/components/ui";
import type { LatestAnswer } from "@/hooks/use-latest-answers";
import { cn } from "@/lib/utils";
import type { DatasetCase } from "@/types/datasets";
import { AnswerMark } from "./case-answer";

/** What a case is called wherever it is listed; a masked one never shows its question. */
export function useQuestion() {
  const t = useTranslations("datasets");
  return (item: DatasetCase) =>
    item.masked ? t("maskedConversation") : item.anonymised_at ? t("anonymisedInput") : item.input;
}

/** The dashed place at the end of the questions where the next one goes. */
export function AddQuestion({ onAdd, className }: { onAdd: () => void; className?: string }) {
  const t = useTranslations("datasets");
  return (
    <button
      type="button"
      onClick={onAdd}
      className={cn(
        "text-muted-foreground hover:text-foreground hover:border-foreground/30 focus-visible:ring-ring flex min-h-12 w-full shrink-0 items-center justify-center gap-2 rounded-xl border border-dashed px-3 text-sm transition-colors outline-none focus-visible:ring-2",
        className,
      )}
    >
      <Plus className="size-4" aria-hidden />
      {t("addAnother")}
    </button>
  );
}

/** The list's rows while they are being read, at the size the questions take. */
export function CaseListLoading() {
  const t = useTranslations("datasets");
  return (
    <ul aria-label={t("cases")} aria-busy className="min-h-0 flex-1 space-y-0.5">
      {Array.from({ length: 6 }, (_, index) => (
        <li key={index} className="flex min-h-14 items-center gap-3 px-3">
          <Skeleton className="size-5 shrink-0 rounded-full" />
          <Skeleton className={cn("h-4", index % 2 ? "w-2/5" : "w-3/5")} />
        </li>
      ))}
    </ul>
  );
}

/** A dataset's questions, each with how it was answered last; one of them stands open beside. */
export function CaseList({
  cases,
  offset = 0,
  activeCaseId,
  answers,
  onOpen,
  onRemove,
  onAdd,
}: {
  cases: DatasetCase[];
  offset?: number;
  activeCaseId?: string;
  /** How each case was answered last, by case; one without an answer keeps its number. */
  answers?: ReadonlyMap<string, LatestAnswer>;
  onOpen: (item: DatasetCase) => void;
  /** Absent for a reader who may not change the dataset, who gets no menu. */
  onRemove?: (item: DatasetCase) => void;
  onAdd?: () => void;
}) {
  const t = useTranslations("datasets");
  const tc = useTranslations("common");
  const question = useQuestion();
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 md:overflow-y-auto">
      <ul aria-label={t("cases")} className="space-y-0.5">
        {cases.map((item, index) => {
          const answer = answers?.get(item.case_id);
          const active = item.case_id === activeCaseId;
          return (
            <li
              key={item.id}
              className={cn(
                "group/case hover:bg-foreground/5 flex min-h-14 items-center gap-1 rounded-xl pe-2 transition-colors",
                active && "bg-foreground/[0.07] hover:bg-foreground/[0.07]",
              )}
            >
              <button
                type="button"
                aria-current={active || undefined}
                onClick={() => onOpen(item)}
                className="focus-visible:ring-ring flex min-w-0 flex-1 items-center gap-3 self-stretch rounded-xl px-3 py-2.5 text-start outline-none focus-visible:ring-2"
              >
                {answer ? (
                  <AnswerMark passed={answer.passed} />
                ) : (
                  <span
                    aria-hidden
                    className="text-muted-foreground w-5 shrink-0 text-center text-xs tabular-nums"
                  >
                    {offset + index + 1}
                  </span>
                )}
                <span className="min-w-0">
                  <span className="line-clamp-2 text-sm font-medium wrap-anywhere">
                    {question(item)}
                  </span>
                  {item.anonymised_at && !item.masked && (
                    <span className="text-muted-foreground mt-0.5 block text-xs">
                      {t("anonymisedHint")}
                    </span>
                  )}
                </span>
              </button>
              {onRemove && (
                <RowActions
                  name={question(item)}
                  className="md:opacity-0 md:group-focus-within/case:opacity-100 md:group-hover/case:opacity-100 md:aria-expanded:opacity-100"
                  actions={[
                    { key: "edit", label: t("edit"), icon: Pencil, onSelect: () => onOpen(item) },
                    {
                      key: "delete",
                      label: tc("delete"),
                      icon: Trash2,
                      destructive: true,
                      onSelect: () => onRemove(item),
                    },
                  ]}
                />
              )}
            </li>
          );
        })}
      </ul>
      {onAdd && <AddQuestion onAdd={onAdd} />}
    </div>
  );
}
