"use client";

import { useState } from "react";
import { CalendarClock, Zap } from "lucide-react";
import { useTranslations } from "next-intl";

import { NewEventTriggerDialog } from "@/components/triggers/new-event-trigger-dialog";
import { TriggerFormDialog } from "@/components/triggers/trigger-form-dialog";
import { TriggerRow } from "@/components/triggers/trigger-row";
import { Button, ListCard, ListCardNote } from "@/components/ui";
import { useTriggers } from "@/hooks/use-triggers";
import { useRoutinesReadiness } from "@/hooks/use-routine-readiness";
import { WatchesCard, useCanWatch } from "@/components/watches/watches-card";
import { WatchDialog } from "@/components/watches/watch-dialog";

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
 * Background tab.
 *
 * The empty state says what the absence means: an agent with no triggers is not
 * misconfigured, it simply answers only when someone messages it, which is the
 * default. The rows are the shared `TriggerRow`, so a pause here behaves exactly
 * as it does in the sidebar and on the Routines page; this panel adds only the
 * create buttons, which are hidden - not merely disabled - for a caller who may
 * not manage them. Watching an account is offered on the watches' own card. "New schedule" opens the cadence form; "New event trigger"
 * opens the portal grid, the default path to an event trigger.
 */
export function TriggersPanel({ agentId, canCreate, reachesPersonal = false }: TriggersPanelProps) {
  const t = useTranslations("triggers");
  const canWatch = useCanWatch();
  const { triggers, isLoading } = useTriggers(agentId);
  const readiness = useRoutinesReadiness(triggers);
  const [creatingSchedule, setCreatingSchedule] = useState(false);
  const [creatingEvent, setCreatingEvent] = useState(false);
  const [creatingWatch, setCreatingWatch] = useState(false);

  return (
    <div className="space-y-4">
      <ListCard
        title={t("panelTitle")}
        className="overflow-hidden"
        contentClassName="p-0"
        action={
          canCreate && (
            <>
              <Button variant="outline" size="sm" onClick={() => setCreatingSchedule(true)}>
                <CalendarClock className="h-4 w-4" aria-hidden />
                {t("newSchedule")}
              </Button>
              <Button variant="outline" size="sm" onClick={() => setCreatingEvent(true)}>
                <Zap className="h-4 w-4" aria-hidden />
                {t("newEvent")}
              </Button>
            </>
          )
        }
      >
        {isLoading ? (
          <ListCardNote />
        ) : triggers.length === 0 ? (
          <ListCardNote>{t("empty")}</ListCardNote>
        ) : (
          <>
            {reachesPersonal && (
              <p className="text-muted-foreground border-b px-4 py-3 text-xs leading-relaxed sm:px-6">
                {t("personalReachHint")}
              </p>
            )}
            {/* A routine draws its own card on the Routines page; inside this one
                it is a row, not a box in a box. */}
            <ul className="divide-border divide-y">
              {triggers.map((trigger) => (
                <li
                  key={trigger.id}
                  className="[&>article]:rounded-none [&>article]:border-0 [&>article]:px-4 sm:[&>article]:px-6"
                >
                  <TriggerRow trigger={trigger} blockers={readiness(trigger)} />
                </li>
              ))}
            </ul>
          </>
        )}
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
      </ListCard>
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
