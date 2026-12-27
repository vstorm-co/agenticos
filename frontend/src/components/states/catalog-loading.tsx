"use client";

import { useTranslations } from "next-intl";
import { PreviewBandLoading } from "@/components/ui/preview-band";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ResourceCard,
  ResourceCardHeader,
  ResourceCardFooter,
} from "@/components/ui/resource-card";
import { cn } from "@/lib/utils";

/** Loading reserves the selected resource-card layout, including its description and footer. */
export function CatalogLoading({
  kind,
  rows = 3,
}: {
  /**
   * `preview` is a card that opens with a band - an agent, a workflow - and
   * `library` one with an icon under it - a skill, a context file.
   */
  kind: "document" | "resource" | "project" | "preview" | "library";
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
        <ResourceCard
          key={index}
          aria-hidden="true"
          className={cn(kind === "document" && "overflow-hidden p-0")}
        >
          {kind === "document" && <Skeleton className="h-32 w-full rounded-none max-sm:hidden" />}
          {(kind === "preview" || kind === "library") && <PreviewBandLoading />}
          <div className={cn("flex flex-1 flex-col", kind === "document" && "p-5")}>
            <ResourceCardHeader>
              {(kind === "resource" || kind === "project" || kind === "library") && (
                <Skeleton className="size-10 shrink-0 rounded-xl" />
              )}
              <div className="min-w-0 flex-1 space-y-2">
                <Skeleton className="h-5 w-3/5" />
                <Skeleton className="h-3 w-2/5" />
              </div>
            </ResourceCardHeader>
            <div className="my-5 flex-1 space-y-2">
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
