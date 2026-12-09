"use client";

import { useState } from "react";
import { CalendarClock, Zap } from "lucide-react";
import { useTranslations } from "next-intl";

import { NewEventTriggerDialog } from "@/components/triggers/new-event-trigger-dialog";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { TriggerRow } from "@/components/triggers/trigger-row";
import { LoadingState } from "@/components/states";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui";
import { useTriggers } from "@/hooks/use-triggers";
import { useRoutinesReadiness } from "@/hooks/use-routine-readiness";
import { usePlannedPauses, useRowFindings } from "@/hooks/use-housekeeping-findings";
import { WatchesCard, useCanWatch } from "@/components/watches/watches-card";
import { WatchDialog } from "@/components/watches/watch-dialog";

const ROUTINE_TYPES = ["routine"] as const;

interface TriggersPanelProps {
  agentId: string;
  /**
   * Whether the caller may create a trigger on THIS agent - the agent's own
   * `can_run`, resolved per caller from role scope plus any run grant, so a
   * Viewer shared run on one agent sees the buttons there. Gates only the create
   * buttons; each existing row decides its own controls from its `can_manage`,
   * so this does not reach them.
   */
  canCreate: boolean;
  /**
   * Whether the agent binds something personal - memory, conversation search or
   * a personal MCP connection - which an unattended run reaches only when its
   * trigger acts as its creator (#2027).
   */
  reachesPersonal?: boolean;
}

/**
 * When one agent runs itself - its schedules and event triggers, on the agent's
 * availability tab.
 *
 * The empty state says what the absence means: an agent with no triggers is not
 * misconfigured, it simply answers only when someone messages it, which is the
 * default. The rows are the shared `TriggerRow`, so a pause here behaves exactly
 * as it does in the sidebar and on the Routines page; this panel adds only the
 * create buttons, which are hidden - not merely disabled - for a caller who may
 * not manage them. "New schedule" opens the cadence form; "New event trigger"
 * opens the portal grid, the default path to an event trigger.
 */
export function TriggersPanel({ agentId, canCreate, reachesPersonal = false }: TriggersPanelProps) {
  const t = useTranslations("triggers");
  const tw = useTranslations("watches");
  const canWatch = useCanWatch();
  const { triggers, archived, isLoading } = useTriggers(agentId);
  const readiness = useRoutinesReadiness(triggers);
  const findingOf = useRowFindings(ROUTINE_TYPES);
  const plannedPauseOf = usePlannedPauses("routine");
  const [showArchived, setShowArchived] = useState(false);
  const [creatingSchedule, setCreatingSchedule] = useState(false);
  const [creatingEvent, setCreatingEvent] = useState(false);
  const [creatingWatch, setCreatingWatch] = useState(false);

  if (isLoading) return <LoadingState variant="pending" />;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{t("panelTitle")}</CardTitle>
          <CardDescription>{t("panelDescription")}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {triggers.length === 0 && <p className="text-muted-foreground text-sm">{t("empty")}</p>}

          {reachesPersonal && triggers.length > 0 && (
            <p className="bg-muted/50 text-muted-foreground rounded-lg px-3 py-2 text-xs leading-relaxed">
              {t("personalReachHint")}
            </p>
          )}

          {triggers.map((trigger) => (
            <TriggerRow
              key={trigger.id}
              trigger={trigger}
              blockers={readiness(trigger)}
              finding={findingOf("routine", trigger)}
              plannedPause={plannedPauseOf(trigger.id)}
            />
          ))}

          {archived.length > 0 && (
            <Button variant="ghost" size="sm" onClick={() => setShowArchived((shown) => !shown)}>
              {showArchived ? t("hideArchived") : t("showArchived", { count: archived.length })}
            </Button>
          )}
          {showArchived &&
            archived.map((trigger) => (
              <TriggerRow
                key={trigger.id}
                trigger={trigger}
                finding={findingOf("routine", trigger)}
                plannedPause={plannedPauseOf(trigger.id)}
              />
            ))}

          {canCreate && (
            <div className="flex flex-wrap gap-2 border-t pt-3">
              <Button variant="outline" size="sm" onClick={() => setCreatingSchedule(true)}>
                <CalendarClock className="mr-2 h-4 w-4" />
                {t("newSchedule")}
              </Button>
              <Button variant="outline" size="sm" onClick={() => setCreatingEvent(true)}>
                <Zap className="mr-2 h-4 w-4" />
                {t("newEvent")}
              </Button>
              {canWatch && (
                <Button variant="outline" size="sm" onClick={() => setCreatingWatch(true)}>
                  {tw("watchAndInform")}
                </Button>
              )}
            </div>
          )}
        </CardContent>

        {creatingSchedule && (
          <TriggerFormDialog
            agentId={agentId}
            open
            initialType="schedule"
            onOpenChange={(next) => !next && setCreatingSchedule(false)}
          />
        )}

        {creatingEvent && (
          <NewEventTriggerDialog open onOpenChange={(next) => !next && setCreatingEvent(false)} />
        )}
      </Card>
      <WatchesCard
        agentId={agentId}
        onNew={canCreate && canWatch ? () => setCreatingWatch(true) : undefined}
      />
      {creatingWatch && (
        <WatchDialog
          agentId={agentId}
          open
          onOpenChange={(next) => !next && setCreatingWatch(false)}
        />
      )}
    </div>
  );
}
