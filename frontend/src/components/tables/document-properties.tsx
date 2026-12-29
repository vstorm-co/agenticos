"use client";

import { useLocale, useTranslations } from "next-intl";
import { RecordSourceBadge } from "./record-source-badge";
import { formatDateTime } from "@/lib/utils";
import type { RecordRead } from "@/types/tables";

export type DocumentMetadata = Pick<
  RecordRead,
  "created_at" | "updated_at" | "created_by" | "updated_by" | "created_source" | "updated_source"
>;

/** System properties come from the record, never from editable Markdown. */
export function DocumentProperties({ metadata }: { metadata?: DocumentMetadata }) {
  const t = useTranslations("tables.markdown");
  const locale = useLocale();
  const dates = [
    ["createdAt", metadata?.created_at],
    ["updatedAt", metadata?.updated_at ?? metadata?.created_at],
  ] as const;
  return (
    <div className="shrink-0 space-y-3 border-b p-4">
      <dl className="grid gap-x-6 gap-y-2 text-xs sm:grid-cols-2">
        {dates.map(([label, date]) => (
          <div
            key={label}
            className="flex flex-wrap items-baseline justify-between gap-2 sm:flex-col sm:items-start sm:gap-1"
          >
            <dt className="text-muted-foreground">{t(label)}</dt>
            <dd>{date ? formatDateTime(date, locale) : t("onCreation")}</dd>
          </div>
        ))}
        <div className="flex min-w-0 items-baseline justify-between gap-2 sm:flex-col sm:items-start sm:gap-1">
          <dt className="text-muted-foreground shrink-0">{t("createdBy")}</dt>
          <dd className="truncate" title={metadata?.created_by ?? undefined}>
            <RecordSourceBadge
              card
              source={metadata?.created_source}
              principalId={metadata?.created_by}
              fallback={t("automatic")}
            />
          </dd>
        </div>
        <div className="flex min-w-0 items-baseline justify-between gap-2 sm:flex-col sm:items-start sm:gap-1">
          <dt className="text-muted-foreground shrink-0">{t("updatedBy")}</dt>
          <dd className="max-w-full min-w-0">
            <RecordSourceBadge
              card
              source={metadata?.updated_source ?? metadata?.created_source}
              principalId={metadata?.updated_by ?? metadata?.created_by}
              fallback={t("automatic")}
            />
          </dd>
        </div>
      </dl>
    </div>
  );
}

/**
 * Who made the record and who changed it last, with when, as two more cells of a
 * record page's properties: the same facts as `DocumentProperties`, read as
 * properties rather than a block of their own.
 */
export function RecordMetaRows({
  metadata,
  rowClassName,
  labelClassName,
}: {
  metadata: DocumentMetadata;
  rowClassName: string;
  labelClassName: string;
}) {
  const t = useTranslations("tables.markdown");
  const locale = useLocale();
  const rows = [
    {
      label: t("createdAt"),
      source: metadata.created_source,
      principal: metadata.created_by,
      at: metadata.created_at,
    },
    {
      label: t("updatedAt"),
      source: metadata.updated_source ?? metadata.created_source,
      principal: metadata.updated_by ?? metadata.created_by,
      at: metadata.updated_at ?? metadata.created_at,
    },
  ];
  return rows.map((row) => (
    <div key={row.label} className={rowClassName}>
      <span className={labelClassName}>{row.label}</span>
      <span className="flex min-h-9 min-w-0 flex-wrap items-center gap-x-2 px-3 text-sm">
        <RecordSourceBadge
          source={row.source}
          principalId={row.principal}
          fallback={t("automatic")}
        />
        <span className="text-muted-foreground text-xs">{formatDateTime(row.at, locale)}</span>
      </span>
    </div>
  ));
}
