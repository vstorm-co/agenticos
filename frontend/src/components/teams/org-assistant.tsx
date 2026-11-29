"use client";

import { Bot } from "lucide-react";
import { useTranslations } from "next-intl";

import { SetupIndicator } from "@/components/settings/setup-indicator";
import { architectSetupHints } from "@/lib/setup-hints";
import { ServiceCard } from "@/components/settings/service-card";
import { ErrorState } from "@/components/states";
import { LoadingForm } from "@/components/states/loading-form";
import { getErrorMessage } from "@/lib/api-error";
import { Switch } from "@/components/ui";
import { useAssistant, useUpdateAssistant } from "@/hooks/use-assistant";
import { useOrgStore } from "@/stores";
import type { AssistantState } from "@/types/assistant";

/**
 * Whether this organization has its AI Architect (#2063).
 *
 * Only what the organization decides about it as its assistant. The Architect is
 * an agent like any other, so its name, model and knowledge are edited in the
 * Builder; this card controls only organization availability.
 *
 * `/assistant` answers for the active organization, so the card is drawn only on
 * that organization's page - and only for somebody who may change it, like the
 * spending limit beside it.
 */
export function OrgAssistant({ orgId }: { orgId: string }) {
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const { assistant, isLoading, error, retry } = useAssistant();
  if (orgId !== activeOrgId) return null;
  if (!isLoading && !error && (!assistant?.can_configure || !assistant.agent_id)) return null;
  return <AssistantCard assistant={assistant} loading={isLoading} error={error} retry={retry} />;
}

function AssistantCard({
  assistant,
  loading,
  error,
  retry,
}: {
  assistant: AssistantState | null;
  loading: boolean;
  error: unknown;
  retry: () => void;
}) {
  const t = useTranslations("orgAssistant");
  const update = useUpdateAssistant();
  const common = useTranslations("common");
  const errors = useTranslations("errors");

  return (
    <div data-tour="org-assistant">
      <LoadingForm loading={loading}>
        <ServiceCard
          icon={Bot}
          action={
            <Switch
              checked={!!assistant && assistant.status !== "disabled"}
              disabled={loading || !!error || !assistant || update.isPending}
              onCheckedChange={(on) => update.mutate({ enabled: on })}
              aria-label={t("enabled")}
            />
          }
          status={
            assistant && !error ? <SetupIndicator hints={architectSetupHints(assistant)} /> : null
          }
          title={t("title")}
          description={t("description")}
        >
          {error ? (
            <ErrorState
              description={getErrorMessage(error, errors)}
              cta={{ label: common("retry"), onClick: retry }}
            />
          ) : (
            assistant?.status === "needs_model" && (
              <p className="text-muted-foreground text-sm">{t("needsModel")}</p>
            )
          )}
        </ServiceCard>
      </LoadingForm>
    </div>
  );
}
