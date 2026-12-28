"use client";

import { useTranslations } from "next-intl";
import { PreviewBandLoading } from "@/components/ui/preview-band";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ResourceCard,
  ResourceCardHeader,
  ResourceCardFooter,
} from "@/components/ui/resource-card";

/** Loading reserves the selected resource-card layout, including its description and footer. */
export function CatalogLoading({
  kind,
  rows = 3,
}: {
  /**
   * `preview` is a card that opens with a page - an app - and `library` one
   * that opens with an icon - an agent, a skill, a context file.
   */
  kind: "preview" | "library";
  rows?: number;
}) {
  const t = useTranslations("states");
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label={t("loading")}
      className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3"
    >
      {Array.from({ length: rows }, (_, index) => (
        <ResourceCard key={index} aria-hidden="true">
          {kind === "preview" && <PreviewBandLoading />}
          <div className="flex flex-1 flex-col">
            <ResourceCardHeader>
              {kind === "library" && <Skeleton className="size-10 shrink-0 rounded-xl" />}
              <div className="min-w-0 flex-1 space-y-2">
                <Skeleton className="h-5 w-3/5" />
                <Skeleton className="h-3 w-2/5" />
              </div>
            </ResourceCardHeader>
            <div className="my-3 flex-1 space-y-2">
              <Skeleton className="h-3 w-full" />
              <Skeleton className="h-3 w-4/5" />
            </div>
            <ResourceCardFooter className="justify-between">
              <Skeleton className="h-4 w-24 rounded-full" />
              <Skeleton className="h-7 w-16 rounded-lg" />
            </ResourceCardFooter>
          </div>
        </ResourceCard>
      ))}
    </div>
  );
}
