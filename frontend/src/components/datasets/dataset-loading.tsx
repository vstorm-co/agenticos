"use client";

import { LoadingState } from "@/components/states";
import { useTranslations } from "next-intl";
import { PageHeader } from "@/components/dashboard/page-header";
import { ListCard, Skeleton } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";

/** Keep the dataset header and the full-height cases surface while metadata loads. */
export function DatasetLoading() {
  const t = useTranslations("datasets");
  const states = useTranslations("states");
  return (
    <div
      className="flex flex-1 flex-col gap-4"
      role="status"
      aria-busy="true"
      aria-label={states("loading")}
    >
      <div inert aria-hidden="true" className="flex flex-1 flex-col gap-4">
        <PageHeader
          title={<Skeleton className="h-7 w-56 max-w-full" />}
          breadcrumbs={[{ label: t("title"), href: ROUTES.DATASETS }, { label: states("loading") }]}
          actions={["w-28", "w-8", "w-28", "w-9"].map((width, index) => (
            <Skeleton key={index} className={cn("h-8 rounded-lg max-md:hidden", width)} />
          ))}
        />
        <ListCard fill namedByPage title={t("cases")}>
          <LoadingState variant="skeleton-table" columns={3} rows={10} />
        </ListCard>
      </div>
    </div>
  );
}
