"use client";

import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { RunHistory } from "@/components/workflows/runs/run-history";
import { WorkflowRunDays } from "@/components/workflows/runs/workflow-run-days";
import { ROUTES } from "@/lib/constants";

/**
 * How each workflow ran this month, then every run the caller may see, newest first: one place to find
 * what failed overnight across all of them, filtered by state, version and what
 * started each run. A row opens the run on its own workflow's page.
 */
export default function AllWorkflowRunsPage() {
  const t = useTranslations("pages.workflows");
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <PageHeader
        title={t("allRunsTitle")}
        description={t("allRunsDescription")}
        breadcrumbs={[{ label: t("title"), href: ROUTES.WORKFLOWS }, { label: t("allRunsTitle") }]}
      />
      <WorkflowRunDays />
      <div className="flex min-h-[32rem] flex-1 flex-col">
        <RunHistory />
      </div>
    </div>
  );
}
