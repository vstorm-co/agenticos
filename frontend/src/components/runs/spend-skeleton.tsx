import { useTranslations } from "next-intl";

import { Card, CardContent, CardDescription, CardHeader, CardTitle, Figure } from "@/components/ui";
import { Skeleton } from "@/components/ui/skeleton";
import { LoadingState } from "@/components/states";
import type { SpendFacet } from "@/lib/runs/filter-params";
import { cn } from "@/lib/utils";

const FIGURES = ["spendWindow", "monthToDate", "perRun", "dearestAgent"] as const;

export function SpendSkeleton({
  facet,
  oneGroup,
}: {
  facet: SpendFacet;
  /** A group's spend has no month to wait for. */
  oneGroup: boolean;
}) {
  const t = useTranslations("pages.runs");
  const figures = FIGURES.filter((label) => !oneGroup || label !== "monthToDate");
  return (
    <div className="space-y-4">
      <Card>
        <div className="border-b px-4 py-3 sm:px-5">
          <Skeleton className="h-9 w-36" />
        </div>
        <CardContent
          className={cn(
            "grid grid-cols-2 gap-5 p-5",
            oneGroup ? "lg:grid-cols-3" : "lg:grid-cols-4",
          )}
        >
          {figures.map((label) => (
            <Figure
              key={label}
              label={t(label)}
              value={
                <span
                  aria-hidden
                  className="bg-muted inline-block h-8 w-24 animate-pulse rounded-md"
                />
              }
              caption={
                <span
                  aria-hidden
                  className="bg-muted inline-block h-4 w-32 animate-pulse rounded-md"
                />
              }
            />
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="space-y-1 px-5 pt-4 pb-2">
          <CardTitle className="text-sm">{t("spendOverTime")}</CardTitle>
          <CardDescription className="text-xs">{t("spendOverTimeHint")}</CardDescription>
        </CardHeader>
        <CardContent className="px-3 pb-4">
          <Skeleton className="h-40 w-full" />
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="border-b px-5 py-4">
          <CardTitle className="text-sm">{t("whereTheMoneyWent")}</CardTitle>
          <Skeleton className="h-4 w-32" />
        </CardHeader>
        <CardContent className="p-0">
          <div className="border-b px-5 py-3">
            <Skeleton className="h-8 w-64 max-w-full" />
          </div>
          <LoadingState
            variant="skeleton-table"
            columns={facet === "agent" || facet === "person" ? 5 : 4}
            rows={6}
            className="px-5"
          />
        </CardContent>
      </Card>
    </div>
  );
}
