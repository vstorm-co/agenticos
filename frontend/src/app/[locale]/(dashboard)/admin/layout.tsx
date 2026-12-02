"use client";

import type { ReactNode } from "react";

import { PageHeader } from "@/components/dashboard/page-header";
import { PageTabs } from "@/components/dashboard/page-tabs";

import { ADMIN_TABS } from "./admin-tabs";
import { useTranslations } from "next-intl";

export default function AdminLayout({ children }: { children: ReactNode }) {
  const t = useTranslations("pages.admin");
  const summaries = useTranslations("nav.settingsSummaries");
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <PageHeader title={t("workspaceAdministration")} />
      <PageTabs
        tabs={ADMIN_TABS.map((tab) => ({ ...tab, summary: summaries(tab.labelKey) }))}
        overflow="compact"
        ariaLabel={t("workspaceAdministration")}
      />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">{children}</div>
    </div>
  );
}
