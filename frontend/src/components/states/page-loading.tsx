"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { PageHeader, type Crumb } from "@/components/dashboard/page-header";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * One thing's page while it loads: its real header, with bars for what is not
 * known yet, over the shape of what comes. The header's rows keep their height,
 * so the page fills in without moving.
 */
export function PageLoading({
  section,
  name,
  icon,
  badge = false,
  summary = false,
  actions = 2,
  tabs = 0,
  className,
  children,
}: {
  /** The list the thing belongs to: the first crumb. */
  section: Crumb;
  /** What it is called, where a list on the way here already said so. */
  name?: string;
  icon?: "square" | "round";
  badge?: boolean;
  /** The line under the title, on pages that always have one. */
  summary?: boolean;
  actions?: number;
  tabs?: number;
  className?: string;
  children: ReactNode;
}) {
  const t = useTranslations("states");
  return (
    <div role="status" aria-busy="true" aria-label={t("loading")} className={className}>
      <div aria-hidden="true" inert className="contents">
        <PageHeader
          breadcrumbs={[section, { label: name ?? "…" }]}
          icon={
            icon && (
              <Skeleton
                className={cn("size-10 shrink-0", icon === "round" ? "rounded-full" : "rounded-xl")}
              />
            )
          }
          title={name ?? <Skeleton className="h-7 w-52 max-w-full" />}
          badges={badge ? <Skeleton className="h-6 w-24 rounded-full" /> : undefined}
          description={summary ? <Skeleton className="h-4 w-96 max-w-full" /> : undefined}
          descriptionMode="summary"
          actions={range(actions).map((key) => (
            <Skeleton
              key={key}
              className={cn("h-9 w-24 rounded-lg", key < actions - 1 && "max-md:hidden")}
            />
          ))}
        />
        {tabs > 0 && <TabsLoading count={tabs} />}
        {children}
      </div>
    </div>
  );
}

const TAB_WIDTHS = ["w-16", "w-20", "w-24", "w-16", "w-24"];

function TabsLoading({ count }: { count: number }) {
  return (
    <div className="flex h-9 items-center gap-6 overflow-hidden px-2 max-md:h-11">
      {range(count).map((key) => (
        <Skeleton key={key} className={cn("h-4 shrink-0", TAB_WIDTHS[key % TAB_WIDTHS.length])} />
      ))}
    </div>
  );
}

/** A text and the narrow column of facts beside it: a skill, a context file. */
export function DocumentLoading() {
  return (
    <div className="grid gap-x-12 gap-y-10 pt-2 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <TextLoading />
      <div className="space-y-4 max-lg:hidden">
        <Skeleton className="h-4 w-20" />
        <Skeleton className="h-8 w-36 rounded-lg" />
        <Skeleton className="mt-8 h-4 w-14" />
        {range(6).map((file) => (
          <Skeleton key={file} className={cn("h-3.5", file % 2 ? "w-44" : "w-52")} />
        ))}
      </div>
    </div>
  );
}

/** A heading and its paragraphs. */
export function TextLoading() {
  return (
    <div className="space-y-7">
      <Skeleton className="h-6 w-2/5" />
      {range(4).map((paragraph) => (
        <div key={paragraph} className="space-y-2.5">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-11/12" />
          <Skeleton className={cn("h-4", paragraph % 2 ? "w-3/5" : "w-4/5")} />
        </div>
      ))}
    </div>
  );
}

/** A form's first card: a label over a field, as many as are asked for. */
export function FieldsLoading({ fields = 3 }: { fields?: number }) {
  return (
    <Card className="space-y-5 p-(--card-pad)">
      {range(fields).map((field) => (
        <div key={field} className="space-y-2">
          <Skeleton className="h-4 w-28" />
          <Skeleton className="h-10 w-full rounded-lg" />
        </div>
      ))}
    </Card>
  );
}

/** Keys for a fixed-length placeholder run. */
export function range(count: number): number[] {
  return Array.from({ length: count }, (_, index) => index);
}
