import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui/skeleton";
import { ARRANGED_GRID_CLASS } from "@/lib/dashboard/layouts";

const CELLS = [
  "lg:col-span-8 lg:row-span-3",
  "lg:col-span-4 lg:row-span-3",
  "lg:col-span-4 lg:row-span-3",
  "lg:col-span-4 lg:row-span-3",
  "lg:col-span-4 lg:row-span-3",
];

/** The page's cards before anybody knows whose arrangement it is. */
export function DashboardLoading() {
  const t = useTranslations("states");
  return (
    <div role="status" aria-busy="true" aria-label={t("loading")} className={ARRANGED_GRID_CLASS}>
      {CELLS.map((cell, index) => (
        <Skeleton key={index} aria-hidden className={`h-56 rounded-2xl lg:h-auto ${cell}`} />
      ))}
    </div>
  );
}
