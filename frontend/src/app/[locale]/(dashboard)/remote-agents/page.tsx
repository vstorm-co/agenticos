"use client";

import { useState } from "react";
import { Network, Plus, Lock } from "lucide-react";
import { useTranslations } from "next-intl";

import { PageHeader } from "@/components/dashboard/page-header";
import { RegisterRemoteAgentDialog } from "@/components/remote-agents/register-remote-agent-dialog";
import { RemoteAgentList } from "@/components/remote-agents/remote-agent-list";
import { EmptyState, ErrorState } from "@/components/states";
import { Button, ListCard, ListCardEmpty, Skeleton } from "@/components/ui";
import { useExternalAgents, usePermissions } from "@/hooks";
import { getErrorMessage } from "@/lib/api-error";
import { Perm } from "@/types/permissions";

/**
 * Other vendors' agents this organization's agents may hand work to over A2A
 * (#2092). Registered once here, by the address of their agent card; picked per
 * agent in its delegation settings, beside the organization's own agents.
 *
 * Listing asks `agents:view` and registering `agents:edit`, as the API does.
 */
export default function RemoteAgentsPage() {
  const t = useTranslations("remoteAgents");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const {
    can,
    isLoading: permissionsLoading,
    error: permissionsError,
    refetch: retryPermissions,
  } = usePermissions();
  const canRead = can(Perm.agentsView);
  const { agents, isLoading, error, retry, register, refresh, remove } = useExternalAgents(canRead);
  const canManage = can(Perm.agentsCreate);
  const [registering, setRegistering] = useState(false);

  return (
    <div className="flex flex-1 flex-col space-y-4">
      <PageHeader
        title={t("title")}
        description={t("pageDescription")}
        actions={
          canManage ? (
            <Button
              data-phone-create
              data-tour="remote-agents-register"
              onClick={() => setRegistering(true)}
            >
              <Plus className="h-4 w-4" />
              <span className="max-md:sr-only">{t("register")}</span>
            </Button>
          ) : undefined
        }
      />

      <ListCard
        fill
        namedByPage
        layout={agents.length === 0 ? "grid" : "panel"}
        empty={!isLoading && error === null && agents.length === 0}
        data-tour="remote-agents-list"
        title={t("listTitle")}
        counted={
          isLoading || error !== null ? null : t("registeredCount", { count: agents.length })
        }
        contentClassName="p-0"
      >
        {permissionsLoading || isLoading ? (
          <div
            role="status"
            aria-busy="true"
            aria-label={t("listTitle")}
            className="divide-border divide-y"
          >
            {[0, 1, 2].map((row) => (
              <div key={row} aria-hidden="true" className="flex items-start gap-3 px-5 py-4">
                <Skeleton className="mt-0.5 size-8 shrink-0 rounded-lg" />
                <div className="min-w-0 flex-1 space-y-2">
                  <Skeleton className="h-5 w-40 max-w-full" />
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-3 w-1/2" />
                  <Skeleton className="h-5 w-24 rounded-full" />
                </div>
                <Skeleton className="h-8 w-16 shrink-0 rounded-lg" />
              </div>
            ))}
          </div>
        ) : permissionsError ? (
          <ErrorState
            description={getErrorMessage(permissionsError, errors)}
            cta={{ label: common("retry"), onClick: () => void retryPermissions() }}
            className="m-5"
          />
        ) : !canRead ? (
          <EmptyState icon={Lock} title={t("noAccess")} description={t("noAccessBody")} />
        ) : error !== null ? (
          <ErrorState
            description={error}
            cta={{ label: common("retry"), onClick: () => void retry() }}
            className="m-5"
          />
        ) : agents.length === 0 ? (
          <ListCardEmpty
            icon={Network}
            title={t("emptyTitle")}
            description={t("emptyDescription")}
          />
        ) : (
          <RemoteAgentList agents={agents} onRefresh={refresh} onRemove={remove} />
        )}
      </ListCard>

      {canManage && (
        <RegisterRemoteAgentDialog
          open={registering}
          onOpenChange={setRegistering}
          onSubmit={register}
        />
      )}
    </div>
  );
}
