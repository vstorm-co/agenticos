"use client";

import { DataTable } from "@/components/ui/data-table";
import { useTranslations } from "next-intl";

import { useAdminOrganizations } from "@/hooks";
import { EntityAvatar } from "@/components/ui";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** The largest organizations, by people and agents. */
export function TopOrgsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.top-orgs");
  const { organizations, isLoading, error, refetch } = useAdminOrganizations({ limit: 5 });

  return (
    <WidgetFrame title={title} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton shape="table" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : organizations.length === 0 ? (
        <WidgetEmpty widget="top-orgs" />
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
              className: "w-[42%] font-medium",
              cell: (organization) => (
                <span className="flex min-w-0 items-center gap-3">
                  <EntityAvatar
                    seed={organization.id}
                    name={organization.name}
                    imageSrc={`/api/orgs/${organization.id}/avatar`}
                    hasImage={Boolean(organization.has_avatar)}
                    colorSlot={organization.avatar_color}
                    className="size-8 text-xs"
                    ariaHidden
                  />
                  <span className="truncate">{organization.name}</span>
                </span>
              ),
            },
            {
              key: "owner",
              header: t("owner"),
              className: "truncate",
              cell: (organization) =>
                organization.owner_user_id && organization.owner_email ? (
                  <span
                    className="flex min-w-0 items-center gap-2"
                    title={organization.owner_email}
                  >
                    <EntityAvatar
                      seed={organization.owner_user_id}
                      name={organization.owner_name || organization.owner_email}
                      imageSrc={`/api/users/avatar/${organization.owner_user_id}`}
                      className="size-6 text-[0.625rem]"
                      ariaHidden
                    />
                    <span className="truncate">
                      {organization.owner_name || organization.owner_email}
                    </span>
                  </span>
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
