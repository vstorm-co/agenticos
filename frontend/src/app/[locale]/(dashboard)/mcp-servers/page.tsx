"use client";

import { PageHeader } from "@/components/dashboard/page-header";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { useMcpOAuthOutcome, usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useTranslations } from "next-intl";
import { useState } from "react";

export default function McpServersPage() {
  const t = useTranslations("pages.mcp-servers");
  const { can } = usePermissions();
  const phone = usePhoneLayout();
  const [actionSlot, setActionSlot] = useState<HTMLElement | null>(null);
  useMcpOAuthOutcome();

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("integrations")}
        description={t("integrationsDescription")}
        actions={phone && <div ref={setActionSlot} className="flex items-center gap-2" />}
      />
      <McpServerList
        includeBuiltIn
        actionSlot={actionSlot}
        allowMcpServers={can(Perm.agentsView)}
        canManageOrganization={can(Perm.mcpManage)}
        retryOrganizationOnMount={false}
      />
    </div>
  );
}
