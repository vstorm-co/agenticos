"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Table2 } from "lucide-react";

import { useRecordText } from "@/components/chat/tool-results/table-call-data";
import { ShareResourceButton } from "@/components/sharing/share-resource-button";
import { ColumnTypeIcon } from "@/components/tables/column-type-icon";
import { selectChips } from "@/components/tables/option-chip";
import { Button } from "@/components/ui";
import { useTable } from "@/hooks";
import { useTableRecords } from "@/hooks/use-table-records";
import { ROUTES } from "@/lib/constants";
import type { TableRead } from "@/types/tables";
import { ResultCard, ResultFooter, ResultHeader, ResultMark } from "./result-card";
import { ResultGate } from "./result-gate";

const COLUMNS = 4;
const ROWS = 4;

/** A table the turn made or reshaped, opened at its first rows. */
export function TableResult({ id, title }: { id: string; title: string | null }) {
  const { table, isLoading, error, refetch } = useTable(id);
  return (
    <ResultGate
      data={table}
      isLoading={isLoading}
      error={error}
      retry={refetch}
      title={title}
      href={ROUTES.TABLE_DETAIL(id)}
    >
      {(loaded) => <TableCard table={loaded} />}
    </ResultGate>
  );
}

function TableCard({ table }: { table: TableRead }) {
  const t = useTranslations("chat.resultCards");
  const text = useRecordText();
  const live = table.columns.filter((column) => !column.archived);
  const shown = live.slice(0, COLUMNS);
  const { records, hasMore, isLoading, error, refetch } = useTableRecords(table.id, {
    columns: shown.map((column) => column.id),
    limit: ROWS,
  });
  const href = ROUTES.TABLE_DETAIL(table.id);

  return (
    <ResultCard label={table.name}>
      <ResultHeader
        mark={<ResultMark icon={Table2} />}
        title={table.name}
        subtitle={t("table.columns", { count: live.length })}
        action={
          <Button asChild size="sm" variant="secondary">
            <Link href={href}>{t("table.open")}</Link>
          </Button>
        }
      />
      <div className="overflow-x-auto border-t">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="bg-muted/40 border-b">
              {shown.map((column) => (
                <th key={column.id} scope="col" className="px-4 py-2 font-medium">
                  <span className="text-muted-foreground flex items-center gap-1.5 whitespace-nowrap">
                    <ColumnTypeIcon type={column.type} />
                    {column.label}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-border/70 divide-y">
            {records.map((record) => (
              <tr key={record.id}>
                {shown.map((column, index) => (
                  <td
                    key={column.id}
                    className={index === 0 ? "px-4 py-2.5 font-medium" : "px-4 py-2.5"}
                  >
                    <span className="block max-w-52 truncate">
                      {selectChips(column, record.values[column.id]) ?? text(column, record)}
                    </span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {records.length === 0 &&
          (error ? (
            <div className="text-muted-foreground flex items-center gap-3 px-4 py-2.5 text-sm">
              <span className="min-w-0 flex-1">{t("failed", { name: table.name })}</span>
              <Button size="sm" variant="ghost" onClick={() => void refetch()}>
                {t("retry")}
              </Button>
            </div>
          ) : (
            !isLoading && (
              <p className="text-muted-foreground px-4 py-4 text-sm">{t("table.empty")}</p>
            )
          ))}
      </div>
      <ResultFooter>
        <span className="text-muted-foreground min-w-0 flex-1 truncate text-[13px]">
          {hasMore ? t("table.more") : t(`audience.${table.visibility}`)}
        </span>
        <ShareResourceButton
          resourceType="table"
          resourceId={table.id}
          name={table.name}
          canManage={table.can_manage}
          className="h-8.5 text-[13px]"
        />
      </ResultFooter>
    </ResultCard>
  );
}
