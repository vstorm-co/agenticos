"use client";

import { LoadingState } from "@/components/states";
import { ClipboardCheck, FlaskConical, ListChecks, SearchCheck, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { PageHeader } from "@/components/dashboard/page-header";
import { ListCard, Skeleton, Tabs, TabsList, TabsTrigger } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";

/** Keep the dataset header, workspace tabs and full-height cases surface while metadata loads. */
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
        <Tabs value="cases" className="flex flex-1 flex-col gap-4">
          <TabsList>
            <TabsTrigger disabled value="cases">
              <ListChecks className="size-4" />
              {t("cases")}
            </TabsTrigger>
            <TabsTrigger disabled value="evals">
              <FlaskConical className="size-4" />
              {t("workspace.testRuns")}
            </TabsTrigger>
            <TabsTrigger disabled value="review">
              <ClipboardCheck className="size-4" />
              {t("workspace.reviewAnswers")}
            </TabsTrigger>
            <TabsTrigger disabled value="coverage">
              <SearchCheck className="size-4" />
              {t("workspace.keyCoverage")}
            </TabsTrigger>
            <TabsTrigger disabled value="settings">
              <Settings2 className="size-4" />
              {t("settingsTab")}
            </TabsTrigger>
          </TabsList>
          <ListCard fill namedByPage title={t("cases")}>
            <LoadingState variant="skeleton-table" columns={3} rows={10} />
          </ListCard>
        </Tabs>
      </div>
    </div>
  );
}
