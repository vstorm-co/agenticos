"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Broom } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  FindingActions,
  FindingBadge,
  HiddenByYou,
  HousekeepingBanner,
  HousekeepingNoticeRow,
} from "@/components/housekeeping";
import { EmptyState } from "@/components/states";
import { ConfirmDialog } from "@/components/ui";
import { useHiddenByYou, useHousekeepingFindings } from "@/hooks/use-housekeeping-findings";
import { useModelProviders } from "@/hooks";
import { useTenantId } from "@/hooks/use-organizations";
import type { HousekeepingFinding, HousekeepingResourceType } from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

const MODEL_TYPES = ["model_profile"] as const satisfies readonly HousekeepingResourceType[];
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
 * The models nothing uses, on AI & services: one banner saying how many wait since when, with
 * a row per model inside it, since the console has no list of every model to send the review
 * to; then the ones the caller hid, once they have hidden any. `alone` where nothing else is on
 * the tab, so an empty review says so rather than leaving the tab blank.
 */
export function ModelsToReview({ alone = false }: { alone?: boolean }) {
  const t = useTranslations("pages.agents");
  const { findings, isLoading, error } = useUnusedModels(true);
  const hidden = useHiddenByYou(MODEL_TYPES);
  const hiding = hidden.snoozed.length > 0 || hidden.muted.length > 0;
  if (alone && !isLoading && error === null && findings.length === 0 && !hiding)
    return <EmptyState icon={Broom} title={t("nothingToReview")} />;
  return (
    <>
      {findings.length > 0 && (
        <HousekeepingBanner list="models" resourceTypes={MODEL_TYPES}>
          <ul className="space-y-1 pt-1">
            {findings.map((finding) => (
              <li key={finding.id}>
                <HousekeepingNoticeRow actions={<ModelFindingActions finding={finding} />}>
                  <span className="min-w-0 truncate">{finding.resource_name}</span>
                  <FindingBadge finding={finding} />
                </HousekeepingNoticeRow>
              </li>
            ))}
          </ul>
        </HousekeepingBanner>
      )}
      {hiding && <HiddenByYou resourceTypes={MODEL_TYPES} />}
    </>
  );
}
