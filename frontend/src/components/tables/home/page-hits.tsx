"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { ListCard } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { searchTablePages } from "@/lib/tables-api";

/**
 * Pages whose title matches a Tables home search, above the matching tables.
 *
 * Shown only when something matched: a search that finds tables alone reads as
 * it did before pages existed.
 */
export function PageHits({ search }: { search: string }) {
  const t = useTranslations("pages.tables.home.pages");
  const { data } = useQuery({
    queryKey: qk.tables.pages(search),
    queryFn: () => searchTablePages(search),
  });
  const hits = data?.items ?? [];
  if (hits.length === 0) return null;
  return (
    <ListCard title={t("title")} aria-label={t("title")}>
      <ul className="divide-border divide-y text-sm">
        {hits.map((hit) => (
          <li key={hit.record_id} className="px-4 py-2.5">
            <Link
              href={ROUTES.TABLE_RECORD(hit.table_id, hit.record_id)}
              className="hover:text-primary block truncate font-medium"
            >
              {hit.title}
            </Link>
            <span className="text-muted-foreground block truncate text-xs">{hit.table_name}</span>
          </li>
        ))}
        {data?.has_more && (
          <li className="text-muted-foreground px-4 py-2.5 text-xs">{t("more")}</li>
        )}
      </ul>
    </ListCard>
  );
}
