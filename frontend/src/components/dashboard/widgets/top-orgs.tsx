"use client";

import { DataTable } from "@/components/ui/data-table";
import { useTranslations } from "next-intl";

import { useAdminOrganizations } from "@/hooks";
import { MemberIdentity } from "@/components/orgs/member-identity";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** The largest organizations, by people and agents. */
export function TopOrgsWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.top-orgs");
  const { organizations, isLoading, error, refetch } = useAdminOrganizations({ limit: 5 });

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton variant="table" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : organizations.length === 0 ? (
        <WidgetEmptyBody title={t("empty.title")} description={t("empty.description")} />
      ) : (
        // The owner says who to ask about a tenant, and one with no owner left says
        // so rather than showing an empty cell that reads as a rendering bug.
        <DataTable
          dense
          className="[&_table]:table-fixed"
          rows={organizations}
          getRowKey={(organization) => organization.id}
          columns={[
            {
              key: "organization",
              header: t("organization"),
              className: "w-[34%] truncate",
              cell: (organization) => organization.name,
            },
            {
              key: "owner",
              header: t("owner"),
              className: "truncate",
              cell: (organization) =>
                organization.owner_user_id && organization.owner_email ? (
                  <MemberIdentity
                    member={{
                      user_id: organization.owner_user_id,
                      email: organization.owner_email,
                      full_name: organization.owner_name,
                    }}
                  />
                ) : (
                  <span className="text-muted-foreground text-xs">{t("noOwner")}</span>
                ),
            },
            {
              key: "members",
              header: t("members"),
              align: "right",
              className: "w-[4.5rem]",
              cell: (organization) => organization.member_count,
            },
            {
              key: "agents",
              header: t("agents"),
              align: "right",
              className: "w-[4rem]",
              cell: (organization) => organization.agent_count,
            },
          ]}
        />
      )}
    </WidgetFrame>
  );
}
