"use client";

import { Plug } from "lucide-react";

import { getErrorMessage } from "@/lib/api-error";
import { PageHeader } from "@/components/dashboard/page-header";
import { BuiltInIntegrations } from "@/components/mcp/built-in-integrations";
import { McpServerList } from "@/components/mcp/mcp-server-list";
import { ErrorState } from "@/components/states";
import { ListCard, ListCardEmpty, Skeleton } from "@/components/ui";
import { useMcpOAuthOutcome, useMcpServers, usePermissions } from "@/hooks";
import { Perm } from "@/types/permissions";
import { useTranslations } from "next-intl";

export default function McpServersPage() {
  const t = useTranslations("pages.mcp-servers");
  const { can } = usePermissions();
  useMcpOAuthOutcome();

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader title={t("integrations")} description={t("integrationsDescription")} />
      <BuiltInIntegrations />
      {can(Perm.agentsView) && (
        <section aria-labelledby="external-mcp-servers" className="space-y-3">
          <h2 id="external-mcp-servers" className="console-section-title">
            {t("mcpServers")}
          </h2>
          <McpCatalog canManageOrganization={can(Perm.mcpManage)} />
        </section>
      )}
    </div>
  );
}

function McpCatalog({ canManageOrganization }: { canManageOrganization: boolean }) {
  const t = useTranslations("pages.mcp-servers");
  const tMcp = useTranslations("mcp");
  const tErrors = useTranslations("errors");
  const common = useTranslations("common");
  const { rows, isLoading, error, retry } = useMcpServers();
  return isLoading ? (
    // The same card frame the list draws, with card-shaped skeletons in the
    // same columns - a skeleton that draws a different shape is a layout
    // jump on every load.
    <ListCard fill namedByPage title={tMcp("servers")} counted={null} contentClassName="p-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {Array.from({ length: 8 }, (_, tile) => (
          <div key={tile} className="border-border rounded-xl border p-4">
            <div className="flex items-start gap-2.5">
              <Skeleton className="mt-0.5 h-6 w-6 shrink-0 rounded-md" />
              <div className="min-w-0 flex-1 space-y-2">
                <Skeleton className="h-4 w-24" />
                <Skeleton className="h-3 w-full" />
              </div>
            </div>
            <div className="border-border mt-4 border-t pt-3">
              <Skeleton className="h-8 w-24" />
            </div>
          </div>
        ))}
      </div>
    </ListCard>
  ) : error ? (
    // `counted` stays null while refused: the count was never answered,
    // and "0 servers" over a failure would state it as fact.
    <ListCard fill namedByPage title={tMcp("servers")} counted={null}>
      <ErrorState
        description={getErrorMessage(error, tErrors)}
        cta={{ label: common("retry"), onClick: () => void retry() }}
      />
    </ListCard>
  ) : rows.length === 0 ? (
    <ListCard
      fill
      namedByPage
      headerTour="mcp-catalog"
      title={tMcp("servers")}
      counted={tMcp("serverCount", { count: 0 })}
    >
      <ListCardEmpty
        icon={Plug}
        title={t("noServersConnect")}
        description={t("catalogCompiledIntoBackend")}
      />
    </ListCard>
  ) : (
    <McpServerList canManageOrganization={canManageOrganization} retryOrganizationOnMount={false} />
  );
}
