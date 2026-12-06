"use client";

import { PageHeader } from "@/components/dashboard/page-header";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { useMcpOAuthOutcome, usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";

export default function McpServersPage() {
  const t = useTranslations("pages.mcp-servers");
  const { can } = usePermissions();
  useMcpOAuthOutcome();

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader title={t("integrations")} description={t("integrationsDescription")} />
      <McpServerList
        includeBuiltIn
        allowMcpServers={can(Perm.agentsView)}
        canManageOrganization={can(Perm.mcpManage)}
        retryOrganizationOnMount={false}
      />
    </div>
  );
}
