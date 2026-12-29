"use client";

import { useTranslations } from "next-intl";

import { PreviewBandLoading } from "@/components/ui/preview-band";
import { ResourceCard, ResourceCardHeader } from "@/components/ui/resource-card";
import { Skeleton } from "@/components/ui/skeleton";
import { useListSize } from "@/hooks/use-list-size";
import { cn } from "@/lib/utils";

interface Shape {
  /** The card's own height from a tablet up, as its gallery draws it. */
  height: string;
  /** An icon beside the name. */
  mark?: boolean;
  /** Lines of description. */
  lines: 0 | 1 | 2;
  /** A line over the card's foot. */
  rule?: boolean;
  /** The band, where it is taller than the shared one. */
  band?: string;
  grid?: string;
  /** Still cards on a phone, where most lists become rows. */
  phoneCards?: boolean;
}

const SHAPES = {
  agent: { height: "md:h-[337px]", lines: 2, rule: true },
  explore: { height: "md:h-[354px]", lines: 2, grid: "gap-2 md:gap-4" },
  project: { height: "h-[305px] md:h-[293px]", lines: 1, phoneCards: true },
  workflow: { height: "md:h-[337px]", lines: 2, rule: true },
  app: { height: "md:h-[331px]", lines: 0, rule: true, band: "md:h-48" },
  table: { height: "md:h-[335px]", mark: true, lines: 2, rule: true, grid: "gap-2 md:gap-4" },
  skill: { height: "md:h-[367px]", mark: true, lines: 2 },
  context: { height: "md:h-[367px]", mark: true, lines: 2 },
  knowledge: {
    height: "md:h-[313px]",
    lines: 1,
    grid: "gap-2 md:gap-4 sm:grid-cols-2 lg:grid-cols-3",
  },
  dataset: { height: "md:h-[295px]", lines: 1 },
  group: { height: "md:h-[267px]", lines: 0, rule: true },
  organization: { height: "md:h-[210px]", lines: 0 },
  remote: { height: "md:h-[310px]", lines: 2 },
  document: {
    height: "md:h-[260px]",
    lines: 0,
    grid: "sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4",
  },
  work: {
    height: "h-[219px] md:h-[219px]",
    lines: 0,
    grid: "gap-3 sm:grid-cols-2 xl:grid-cols-4",
    phoneCards: true,
  },
} satisfies Record<string, Shape>;

export type CatalogKind = keyof typeof SHAPES;

/** A gallery before it is read: as many cards as it held last time, each in its real size. */
export function CatalogLoading({ kind, count }: { kind: CatalogKind; count?: number }) {
  const t = useTranslations("states");
  const seen = useListSize(kind, undefined);
  const shape: Shape = SHAPES[kind];
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label={t("loading")}
      className={cn("grid grid-cols-1 gap-2 md:grid-cols-2 md:gap-3 xl:grid-cols-3", shape.grid)}
    >
      {Array.from({ length: count ?? seen }, (_, index) => (
        <CardLoading key={index} shape={shape} />
      ))}
    </div>
  );
}

function CardLoading({ shape }: { shape: Shape }) {
  return (
    <>
      {!shape.phoneCards && (
        <div
          aria-hidden="true"
          className="bg-card flex h-18 items-center gap-3 rounded-2xl px-4 md:hidden"
        >
          <Skeleton className="size-10 shrink-0 rounded-xl" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3.5 w-2/5" />
            <Skeleton className="h-3 w-1/4" />
          </div>
        </div>
      )}
      <ResourceCard
        aria-hidden="true"
        className={cn("min-h-0", shape.height, !shape.phoneCards && "max-md:hidden")}
      >
        <PreviewBandLoading className={shape.band} />
        <ResourceCardHeader>
          {shape.mark && <Skeleton className="size-10 shrink-0 rounded-xl" />}
          <div className="min-w-0 flex-1 space-y-2.5 py-1">
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-3 w-1/4" />
          </div>
        </ResourceCardHeader>
        {shape.lines > 0 && (
          <div className="mt-5 space-y-2.5">
            <Skeleton className="h-3.5 w-full" />
            {shape.lines > 1 && <Skeleton className="h-3.5 w-3/5" />}
          </div>
        )}
        <div
          className={cn("mt-auto flex h-11 items-end justify-between", shape.rule && "border-t")}
        >
          <Skeleton className="mb-1.5 h-3.5 w-28" />
          <Skeleton className="mb-1 size-5 rounded-full" />
        </div>
      </ResourceCard>
    </>
  );
}
