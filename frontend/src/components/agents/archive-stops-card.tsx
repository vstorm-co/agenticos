"use client";

import { useState } from "react";
import Link from "next/link";
import { PowerOff } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button, Checkbox } from "@/components/ui";
import { useArchiveStops } from "@/hooks/use-agent-archive";

/**
 * What the agent's archive turned off and is still off, after it was restored.
 *
 * One row per routine, watch, eval suite, binding, embed or cancelled task, with a
 * checkbox for each the viewer may turn on and, for one they may not, who can. A
 * cancelled task is not turned on here: its row links to its board to schedule it
 * again. Tasks on boards the viewer cannot see are counted, never named. Other members'
 * watches are their owners' alone, so they are counted, never named. Turning on goes
 * through each item's own checks on the server; the card disappears once nothing
 * it turned off is still off.
 */
export function ArchiveStopsCard({ agentId, enabled }: { agentId: string; enabled: boolean }) {
  const t = useTranslations("agents.archiveStops");
  const { stops, othersWatches, hiddenTasks, turnOn } = useArchiveStops(agentId, enabled);
  const [selected, setSelected] = useState<string[]>([]);
  if (!enabled || (stops.length === 0 && othersWatches === 0 && hiddenTasks === 0)) return null;
  const allowed = stops.filter((stop) => stop.can_enable);
  const toggle = (id: string, on: boolean) =>
    setSelected((current) => (on ? [...current, id] : current.filter((one) => one !== id)));
  const chosen = selected.filter((id) => allowed.some((stop) => stop.id === id));

  return (
    <section
      data-tour="agent-archive-stops"
      aria-labelledby="archive-stops-title"
      className="border-foreground/10 bg-muted/30 space-y-3 rounded-xl border px-4 py-3 text-sm"
    >
      <div className="flex items-start gap-3">
        <PowerOff className="text-muted-foreground mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <div className="min-w-0 flex-1 space-y-0.5">
          <h2 id="archive-stops-title" className="font-medium">
            {t("title")}
          </h2>
          <p className="text-muted-foreground text-xs">{t("description")}</p>
        </div>
      </div>
      <ul className="space-y-1.5">
        {stops.map((stop) => (
          <li key={`${stop.kind}:${stop.id}`} className="flex min-w-0 items-center gap-2">
            {stop.can_enable ? (
              <Checkbox
                checked={selected.includes(stop.id)}
                onCheckedChange={(on) => toggle(stop.id, on === true)}
                aria-label={t("select", { name: stop.name })}
              />
            ) : (
              <span className="size-4 shrink-0" aria-hidden />
            )}
            <span className="text-muted-foreground shrink-0 text-xs">{t(`kind.${stop.kind}`)}</span>
            <span className="min-w-0 truncate">{stop.name}</span>
            {stop.blocked && (
              <span className="text-muted-foreground ml-auto shrink-0 text-xs">
                {t(`blocked.${stop.blocked}`)}
              </span>
            )}
            {stop.table_id && (
              <Link
                href={`/tables/${stop.table_id}`}
                className="text-primary shrink-0 text-xs underline-offset-4 hover:underline"
              >
                {t("scheduleAgain")}
              </Link>
            )}
          </li>
        ))}
      </ul>
      {othersWatches > 0 && (
        <p className="text-muted-foreground text-xs">
          {t("othersWatches", { count: othersWatches })}
        </p>
      )}
      {hiddenTasks > 0 && (
        <p className="text-muted-foreground text-xs">{t("hiddenTasks", { count: hiddenTasks })}</p>
      )}
      {allowed.length > 0 && (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            disabled={turnOn.isPending}
            onClick={() => turnOn.mutate(null, { onSuccess: () => setSelected([]) })}
          >
            {t("turnAllOn")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={turnOn.isPending || chosen.length === 0}
            onClick={() => turnOn.mutate(chosen, { onSuccess: () => setSelected([]) })}
          >
            {t("turnSelectedOn", { count: chosen.length })}
          </Button>
        </div>
      )}
    </section>
  );
}
