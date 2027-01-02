"use client";

import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { Skeleton } from "@/components/ui";
import { ROUTES } from "@/lib/constants";

// Edge to edge from a tablet up: the canvas is the page, and its bars float over it.
export const WORKFLOW_EDITOR_LAYOUT =
  "relative flex min-h-0 flex-1 flex-col gap-3 max-md:pb-4 md:-mx-(--page-gutter) md:-mt-(--page-inset-top) md:gap-0";
export const WORKFLOW_EDITOR_CANVAS =
  "bg-background relative flex min-h-0 flex-1 overflow-hidden max-md:rounded-xl max-md:border";

/** The editor's bars and a few steps on its canvas; the real graph may be any size. */
export function WorkflowEditorLoading() {
  const t = useTranslations("pages.workflows");
  const states = useTranslations("states");

  return (
    <div className={WORKFLOW_EDITOR_LAYOUT}>
      <PageHeader
        className="mb-0 md:hidden"
        title={<Skeleton className="h-6 w-40 max-w-full sm:h-8 sm:w-64" />}
        icon={<Skeleton className="size-10 shrink-0 rounded-xl" />}
        breadcrumbs={[{ label: t("title"), href: ROUTES.WORKFLOWS }, { label: "…" }]}
        badges={<Skeleton className="h-6 w-28 rounded-full" />}
        actions={
          <div aria-hidden="true" className="flex flex-wrap items-center gap-2">
            <Skeleton className="touch:min-h-10 size-9 rounded-lg" />
            <Skeleton className="touch:min-h-10 h-9 w-20 rounded-lg" />
            <Skeleton className="touch:min-h-10 h-9 w-24 rounded-lg" />
          </div>
        }
      />
      <div data-workflow-editor className={WORKFLOW_EDITOR_CANVAS}>
        <div
          role="status"
          aria-busy="true"
          aria-label={states("loading")}
          className="relative min-h-[28rem] w-full flex-1"
        >
          <div
            aria-hidden="true"
            className="absolute inset-x-4 top-4 flex justify-between max-md:hidden"
          >
            <Skeleton className="h-14 w-96 rounded-2xl" />
            <Skeleton className="h-12 w-64 rounded-2xl" />
          </div>
          <div
            aria-hidden="true"
            className="absolute inset-0 flex items-center justify-center gap-8 overflow-hidden px-8"
          >
            {[0, 1, 2].map((step) => (
              <Skeleton key={step} className="h-20 w-56 shrink-0 rounded-xl" />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
