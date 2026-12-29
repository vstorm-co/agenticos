import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui/skeleton";

/** The spend tab's own shape: the total over its bars, then the agents. */
export function SpendSkeleton() {
  const t = useTranslations("states");
  return (
    <div role="status" aria-label={t("loading")} className="space-y-4">
      <div className="bg-card space-y-5 rounded-2xl border p-5">
        <Skeleton className="h-9 w-32" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-4 w-48" />
      </div>
      <Skeleton className="h-9 w-72 max-w-full" />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {[0, 1, 2].map((card) => (
          <Skeleton key={card} className="h-24 rounded-2xl" />
        ))}
      </div>
    </div>
  );
}
