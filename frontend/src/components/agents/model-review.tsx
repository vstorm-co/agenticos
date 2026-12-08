"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Broom } from "lucide-react";
import { useTranslations } from "next-intl";

import { FindingActions, FindingBadge, FindingDetail } from "@/components/housekeeping";
import { ConfirmDialog } from "@/components/ui";
import { useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useModelProviders } from "@/hooks";
import { useTenantId } from "@/hooks/use-organizations";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

const MODEL_TYPES = ["model_profile"] as const satisfies readonly HousekeepingResourceType[];
const AGENT_TYPES = ["agent"] as const satisfies readonly HousekeepingResourceType[];
const NO_TYPES: readonly HousekeepingResourceType[] = [];

/**
 * The models housekeeping suggests deleting because nothing ever used them, read
 * only where models are managed.
 */
export function useUnusedModels(enabled: boolean) {
  return useHousekeepingFindings(enabled ? MODEL_TYPES : NO_TYPES);
}

/** The review menu of a model nothing used: Delete behind its typed name, Keep, Remind me later. */
export function ModelFindingActions({ finding }: { finding: HousekeepingFinding }) {
  const t = useTranslations("housekeeping");
  const queryClient = useQueryClient();
  const orgId = useTenantId();
  const { deleteProfile } = useModelProviders();
  const [deleting, setDeleting] = useState(false);
  return (
    <>
      <FindingActions
        finding={finding}
        actions={[
          {
            key: "delete",
            label: t("actions.delete"),
            destructive: true,
            onSelect: () => setDeleting(true),
          },
        ]}
      />
      {deleting && (
        <ConfirmDialog
          open
          onOpenChange={(open) => !open && setDeleting(false)}
          title={t("delete.title", { name: finding.resource_name })}
          description={t("delete.modelDescription")}
          confirmLabel={t("delete.confirm")}
          confirmText={finding.resource_name}
          destructive
          loading={deleteProfile.isPending}
          onConfirm={() =>
            deleteProfile.mutate(finding.resource_id, {
              onSuccess: () =>
                void queryClient.invalidateQueries({ queryKey: qk.housekeeping.all(orgId) }),
              onSettled: () => setDeleting(false),
            })
          }
        />
      )}
    </>
  );
}

/**
 * The agents list's review view of models nothing used: only the suggested ones,
 * since the console has no list of every model.
 */
export function UnusedModelsCard({ findings }: { findings: HousekeepingFinding[] }) {
  const t = useTranslations("pages.agents");
  if (findings.length === 0) return null;
  return (
    <section
      aria-labelledby="unused-models-title"
      className="border-warning/40 bg-warning/5 space-y-2 rounded-xl border p-3"
    >
      <h2 id="unused-models-title" className="text-sm font-medium">
        {t("unusedModels")}
      </h2>
      <ul className="space-y-1">
        {findings.map((finding) => (
          <li key={finding.id} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="min-w-0 truncate font-medium">{finding.resource_name}</span>
            <FindingBadge finding={finding} />
            <span className="ml-auto">
              <ModelFindingActions finding={finding} />
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The suggestion that a rarely used agent runs on a costlier model than another
 * agent's, in its Model panel. Nothing here switches the model.
 */
export function ExpensiveModelNotice({ agentId }: { agentId: string }) {
  const { findings } = useHousekeepingFindings(AGENT_TYPES);
  const finding = findings.find(
    (candidate) => candidate.resource_id === agentId && candidate.rule === "agent_expensive_model",
  );
  if (!finding) return null;
  return (
    <div
      role="note"
      className="border-warning/40 bg-warning/5 flex items-start gap-3 rounded-lg border p-3 text-sm"
    >
      <Broom aria-hidden className="text-warning mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1">
        <FindingDetail finding={finding} />
      </div>
      <FindingActions finding={finding} actions={[]} />
    </div>
  );
}
