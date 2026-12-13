"use client";

import { useTranslations } from "next-intl";
import { AgentSelect } from "@/components/agents/agent-select";
import { Button, Label } from "@/components/ui";
import { useAgents } from "@/hooks";
import { useBriefingPreferences } from "@/hooks/use-your-day";
import { getErrorMessage } from "@/lib/api-error";

export function BriefingAgent() {
  const t = useTranslations("inbox.day");
  const errors = useTranslations("errors");
  const common = useTranslations("common");
  const { preferences, save, error: preferenceError, refetch } = useBriefingPreferences();
  const { agents, isLoading, error: listError } = useAgents();
  const error = preferenceError ?? listError;
  if (error)
    return (
      <p role="alert" className="text-muted-foreground text-sm">
        {getErrorMessage(error, errors)}
        {preferenceError && (
          <Button size="sm" variant="ghost" onClick={() => void refetch()}>
            {common("retry")}
          </Button>
        )}
      </p>
    );
  const available = agents.filter((agent) => agent.status === "published" && agent.can_run);
  return (
    <div className="mt-4 space-y-2 border-t pt-4">
      <Label htmlFor="briefing-agent">{t("agent")}</Label>
      <p className="text-muted-foreground text-sm">{t("agentHelp")}</p>
      <AgentSelect
        id="briefing-agent"
        agents={available}
        value={preferences?.agent_id ?? ""}
        placeholder={preferences?.agent_id ? t("missing") : "AgenticOS"}
        loading={isLoading || !preferences}
        disabled={save.isPending}
        onChange={(agentId) => save.mutate({ agentId })}
      />
      {preferences?.agent_id && (
        <Button
          size="sm"
          variant="ghost"
          disabled={save.isPending}
          onClick={() => save.mutate({ agentId: null })}
        >
          {t("reset")}
        </Button>
      )}
    </div>
  );
}
