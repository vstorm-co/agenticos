"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import {
  FindingActions,
  FindingBadge,
  PlannedPauseBadge,
  PlannedPauseMenu,
  UsageCard,
  type FindingAction,
} from "@/components/housekeeping";
import { scheduleName } from "@/components/housekeeping/finding-badge";
import { ConfirmDialog } from "@/components/ui";
import { usePlannedPauses, useRowFindings } from "@/hooks/use-housekeeping-findings";
import { getErrorMessage } from "@/lib/api-error";
import type { SyncSourceRead, SyncSourceUpdate } from "@/lib/rag-api";
import type { KnowledgeBase } from "@/types";

const KB_TYPES = ["knowledge_base"] as const;

interface KBReviewProps {
  kb: KnowledgeBase;
  sources: SyncSourceRead[];
  onArchive: () => void;
  onDelete: () => void;
  onUpdateSource: (sourceId: string, data: SyncSourceUpdate) => Promise<unknown>;
}

/**
 * The base's usage and, when housekeeping suggests reviewing it, what to do: sync
 * less often, pause its scheduled syncs, archive it, or delete it once archived long.
 * For somebody who may manage the base; the caller decides that before mounting it.
 */
export function KBReview({ kb, sources, onArchive, onDelete, onUpdateSource }: KBReviewProps) {
  const t = useTranslations("housekeeping");
  const tErrors = useTranslations("errors");
  const findingFor = useRowFindings(KB_TYPES);
  const plannedPause = usePlannedPauses("knowledge_base")(kb.id);
  const [confirming, setConfirming] = useState<"schedule" | "pause" | null>(null);
  const [busy, setBusy] = useState(false);

  const finding = findingFor("knowledge_base", {
    id: kb.id,
    is_active: true,
    archived_at: kb.archived_at,
  });
  const scheduled = sources.filter((source) => source.is_active && source.schedule_minutes);
  const proposed = finding?.params.proposed_schedule_minutes;
  const source = scheduled.find((candidate) => candidate.id === finding?.params.source_id);
  const reason = finding?.reason_key;
  const pending = plannedPause?.done_at === null && scheduled.length > 0 ? plannedPause : undefined;
  const pauseSyncs: FindingAction = {
    key: "pause",
    label: t("actions.pauseSync"),
    onSelect: () => setConfirming("pause"),
  };

  const suggested: FindingAction[] =
    reason === "archived_long"
      ? [{ key: "delete", label: t("actions.delete"), destructive: true, onSelect: onDelete }]
      : reason === "not_searched"
        ? [
            ...(scheduled.length > 0 ? [pauseSyncs] : []),
            ...(kb.is_default
              ? []
              : [{ key: "archive", label: t("actions.archive"), onSelect: onArchive }]),
          ]
        : source && typeof proposed === "number"
          ? [
              {
                key: "schedule",
                label: t("actions.changeSchedule"),
                onSelect: () => setConfirming("schedule"),
              },
            ]
          : [];
  const actions =
    pending && !suggested.some((action) => action.key === "pause")
      ? [pauseSyncs, ...suggested]
      : suggested;

  async function apply(changes: [string, SyncSourceUpdate][]) {
    setBusy(true);
    try {
      for (const [sourceId, data] of changes) await onUpdateSource(sourceId, data);
      setConfirming(null);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mb-4 flex max-w-xl flex-col gap-2">
      {(finding || pending) && (
        <div className="flex flex-wrap items-center gap-2">
          {finding && <FindingBadge finding={finding} />}
          {finding && pending && <PlannedPauseBadge pause={pending} />}
          {finding && <FindingActions finding={finding} actions={actions} plannedPause={pending} />}
          {!finding && pending && (
            <PlannedPauseMenu pause={pending} onPauseNow={() => setConfirming("pause")} />
          )}
        </div>
      )}
      <UsageCard resourceType="knowledge_base" resourceId={kb.id} />
      {source && typeof proposed === "number" && (
        <ConfirmDialog
          open={confirming === "schedule"}
          onOpenChange={() => setConfirming(null)}
          title={t("kb.scheduleTitle", { source: source.name })}
          description={t("kb.scheduleDescription", {
            current: scheduleName(source.schedule_minutes),
            proposed: scheduleName(proposed),
          })}
          confirmLabel={t("kb.scheduleConfirm")}
          loading={busy}
          onConfirm={() => apply([[source.id, { schedule_minutes: proposed }]])}
        />
      )}
      <ConfirmDialog
        open={confirming === "pause"}
        onOpenChange={() => setConfirming(null)}
        title={t("kb.pauseTitle", { name: kb.name })}
        description={t("kb.pauseDescription", { count: scheduled.length })}
        confirmLabel={t("kb.pauseConfirm")}
        loading={busy}
        onConfirm={() => apply(scheduled.map((each) => [each.id, { is_active: false }]))}
      />
    </div>
  );
}
