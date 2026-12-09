"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Link2 } from "lucide-react";
import { ListCard, ListCardEmpty } from "@/components/ui";
import { useRecordLinkedFrom } from "@/hooks/use-record-page";
import { ROUTES } from "@/lib/constants";

/** Records of other tables that link here, and the projects holding this table. */
export function RecordLinkedFrom({ tableId, recordId }: { tableId: string; recordId: string }) {
  const t = useTranslations("pages.tables.record.linkedFrom");
  const { linkedFrom, isLoading, error, refetch } = useRecordLinkedFrom(tableId, recordId);
  const records = linkedFrom?.records ?? [];
  const projects = linkedFrom?.projects ?? [];
  const nothing = !isLoading && !error && records.length === 0 && projects.length === 0;
  return (
    <ListCard title={t("title")} empty={nothing || !!error}>
      {error ? (
        <ListCardEmpty error={error} onRetry={() => void refetch()} />
      ) : nothing ? (
        <ListCardEmpty icon={Link2} title={t("none")} />
      ) : (
        <ul className="divide-border divide-y text-sm">
          {records.map((linked) => (
            <li key={`${linked.table_id}:${linked.record_id}`} className="px-4 py-2.5">
              <Link
                href={ROUTES.TABLE_RECORD(linked.table_id, linked.record_id)}
                className="hover:text-primary block truncate font-medium"
              >
                {linked.title}
              </Link>
              <span className="text-muted-foreground block truncate text-xs">
                {t("through", { table: linked.table_name, column: linked.column_label })}
              </span>
            </li>
          ))}
          {projects.map((project) => (
            <li key={project.id} className="px-4 py-2.5">
              <Link
                href={ROUTES.PROJECT_DETAIL(project.id)}
                className="hover:text-primary block truncate font-medium"
              >
                {project.name}
              </Link>
              <span className="text-muted-foreground block text-xs">{t("project")}</span>
            </li>
          ))}
          {linkedFrom?.has_more && (
            <li className="text-muted-foreground px-4 py-2.5 text-xs">{t("more")}</li>
          )}
        </ul>
      )}
    </ListCard>
  );
}
