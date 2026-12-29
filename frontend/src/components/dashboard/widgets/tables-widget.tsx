"use client";

import { useLocale, useTranslations } from "next-intl";

import { TableCorner } from "@/components/tables/home/table-preview";
import { useTables } from "@/hooks";
import { seedPastel } from "@/lib/avatar-blob";
import { ROUTES } from "@/lib/constants";
import { timeAgo } from "@/lib/utils";
import { ThumbGrid } from "../primitives/thumb-grid";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** The caller's tables changed last - a record written counts - by their first rows. */
export function TablesWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.tables");
  const tTime = useTranslations("time");
  const locale = useLocale();
  // Sorted by the server: a page of three ordered by name could never contain a
  // table that only happens to sort late.
  const { tables, isLoading, error, refetch } = useTables({
    sort: "last_change",
    limit: 3,
    previews: true,
  });

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("all")} options={options} bare>
      {isLoading ? (
        <WidgetSkeleton shape="thumb" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : tables.length === 0 ? (
        <WidgetEmpty widget="tables" />
      ) : (
        <ThumbGrid
          next="tables"
          thumbs={tables.map((table) => ({
            id: table.id,
            href: ROUTES.TABLE_DETAIL(table.id),
            title: table.name,
            sub: timeAgo(table.updated_at ?? table.created_at, tTime, locale),
            tint: seedPastel(table.id),
            picture: <TableCorner preview={table.preview} />,
          }))}
        />
      )}
    </WidgetFrame>
  );
}
