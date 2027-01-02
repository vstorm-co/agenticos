"use client";

import { useTranslations } from "next-intl";
import { PageHeader } from "@/components/dashboard/page-header";
import { ListCard, Skeleton } from "@/components/ui";
import { SidePanel, SplitView, useStackedLayout } from "@/components/ui/side-panel";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { CaseList } from "./case-list";

/** The open question while the list beside it is still being read. */
export function CaseLoading({ className }: { className?: string }) {
  const t = useTranslations("datasets");
  return (
    <SidePanel title={t("case")} className={className}>
      <div aria-hidden className="space-y-7 py-2">
        <Skeleton className="ms-auto h-11 w-3/5 rounded-2xl" />
        <Skeleton className="h-20 w-full rounded-2xl" />
        <Skeleton className="h-28 w-11/12 rounded-2xl" />
      </div>
    </SidePanel>
  );
}

/** Keep the dataset header and the full-height cases surface while metadata loads. */
export function DatasetLoading() {
  const t = useTranslations("datasets");
  const states = useTranslations("states");
  const stacked = useStackedLayout();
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
          <SplitView panel={!stacked && <CaseLoading className="w-[55%] xl:w-[58%] 2xl:w-[58%]" />}>
            <CaseList cases={[]} loading onOpen={() => undefined} />
          </SplitView>
        </ListCard>
      </div>
    </div>
  );
}
