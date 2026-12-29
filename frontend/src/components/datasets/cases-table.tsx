"use client";

import { RowActions } from "@/components/ui/row-actions";
import { PanelRightOpen, Pencil, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, DataTable, type Column } from "@/components/ui";
import type { LatestAnswer } from "@/hooks/use-latest-answers";
import type { DatasetCase } from "@/types/datasets";
import { AnswerMark } from "./case-answer";
import { CaseSourceChip, CaseTag } from "./dataset-chip";

export function CasesTable({
  cases,
  onOpen,
  onRemove,
  offset = 0,
  activeCaseId,
  loading = false,
  answers,
  compact = false,
}: {
  cases: DatasetCase[];
  loading?: boolean;
  onOpen: (item: DatasetCase) => void;
  onRemove?: (item: DatasetCase) => void;
  offset?: number;
  activeCaseId?: string;
  /** How the newest run answered each case, by case; nothing is marked without one. */
  answers?: ReadonlyMap<string, LatestAnswer>;
  /** Beside an open case only the questions are listed. */
  compact?: boolean;
}) {
  const t = useTranslations("datasets");
  const tc = useTranslations("common");
  const positions = new Map(cases.map((item, index) => [item.id, offset + index + 1]));
  const question = (item: DatasetCase) =>
    item.masked ? t("maskedConversation") : item.anonymised_at ? t("anonymisedInput") : item.input;
  /** What an answer is held against, in one quiet line under the answer itself. */
  const judgedBy = (item: DatasetCase) =>
    [
      item.reference_answer !== null && t("field.reference_answer"),
      item.counter_example !== null && t("field.counter_example"),
      item.checks.length > 0 && t("checkCount", { count: item.checks.length }),
      item.expected_tool_calls.length > 0 &&
        t("expectedCalls", { count: item.expected_tool_calls.length }),
    ]
      .filter(Boolean)
      .join(" · ");
  const columns: Column<DatasetCase>[] = [
    {
      key: "number",
      kind: "number",
      header: <span aria-label={t("table.number")}>#</span>,
      stackedLabel: t("table.number"),
      className: "w-12 text-muted-foreground tabular-nums",
      hideBelow: "sm",
      cell: (item) => {
        const answer = answers?.get(item.case_id);
        return answer ? <AnswerMark passed={answer.passed} /> : positions.get(item.id);
      },
    },
    {
      key: "input",
      kind: "text",
      header: t("table.question"),
      className: compact ? "min-w-0" : "min-w-0 md:w-[34%]",
      cell: (item) => (
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            onOpen(item);
          }}
          className="focus-visible:ring-ring group w-full min-w-0 rounded-sm text-left outline-none focus-visible:ring-2"
        >
          <span className="line-clamp-2 text-sm font-medium break-words">{question(item)}</span>
          <span className="mt-1.5 flex flex-wrap gap-1 md:hidden">
            {!item.masked && <CaseSourceChip source={item.source} />}
          </span>
        </button>
      ),
    },
    {
      key: "expectations",
      kind: "text",
      header: t("table.expectations"),
      hideBelow: "md",
      className: "min-w-0 md:w-[36%]",
      cell: (item) =>
        item.masked ? (
          <span className="text-muted-foreground text-xs">{t("maskedConversation")}</span>
        ) : (
          <div className="max-w-md space-y-0.5">
            <p className="line-clamp-1 text-sm break-words">
              {item.reference_answer ??
                item.counter_example ??
                (item.checks.length + item.expected_tool_calls.length === 0 ? "—" : null)}
            </p>
            <p className="text-muted-foreground text-xs">{judgedBy(item)}</p>
          </div>
        ),
    },
    {
      key: "source",
      kind: "choice",
      header: t("table.source"),
      hideBelow: "lg",
      className: "w-32",
      cell: (item) => <CaseSourceChip source={item.source} />,
    },
    {
      key: "tags",
      kind: "text",
      header: t("table.tags"),
      hideBelow: "lg",
      className: "w-28",
      cell: (item) => (
        <div className="flex max-w-48 flex-wrap gap-1">
          {item.masked || item.tags.length === 0 ? (
            <span className="text-muted-foreground">—</span>
          ) : (
            item.tags.map((tag) => <CaseTag key={tag} tag={tag} />)
          )}
        </div>
      ),
    },
    {
      key: "actions",
      header: <span className="sr-only">{t("table.actions")}</span>,
      align: "right",
      className: "md:touch:w-32 w-20",
      cell: (item) => (
        <div className="flex items-center justify-end gap-1">
          <Button
            variant="ghost"
            size="icon"
            className="text-muted-foreground md:touch:size-12 md:touch:shrink-0 size-7 max-md:sr-only"
            aria-label={t("openCase")}
            onClick={(event) => {
              event.stopPropagation();
              onOpen(item);
            }}
          >
            <PanelRightOpen className="size-3.5" aria-hidden />
          </Button>
          {onRemove && (
            <RowActions
              name={question(item)}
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
        </div>
      ),
    },
  ];
  return (
    <DataTable
      fillHeight
      columns={
        compact
          ? columns.filter(({ key }) => ["number", "input", "actions"].includes(key))
          : columns
      }
      rows={cases}
      loading={loading}
      getRowKey={(item) => item.id}
      onRowClick={onOpen}
      isRowActive={(item) => item.case_id === activeCaseId}
    />
  );
}
