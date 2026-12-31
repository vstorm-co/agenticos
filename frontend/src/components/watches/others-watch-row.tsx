"use client";

import { useLocale, useTranslations } from "next-intl";

import { Badge } from "@/components/ui";
import { useOrganizations } from "@/hooks";
import { cn, timeAgo } from "@/lib/utils";
import { cadenceLabel } from "@/lib/watch-cadence";
import type { OthersWatch } from "@/lib/watches-api";

/** How another person's watch stands, as a message key: only an `active` one is checked. */
export function othersWatchState(watch: OthersWatch, organizationAllows: boolean) {
  if (!watch.is_active) return "paused";
  if (!organizationAllows) return "stopped.watches_off";
  return watch.agent_id === null ? "unavailableAgent" : "active";
}

/**
 * Another person's watch: whose it is, which agent runs it and how it stands. It has no
 * control, and says who has one. Without the right to its title it is called a watch.
 */
export function OthersWatchRow({ watch, className }: { watch: OthersWatch; className?: string }) {
  const t = useTranslations("watches");
  const tCadence = useTranslations("watches.cadence");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { activeOrg } = useOrganizations();
  const cadence = cadenceLabel(watch.interval_minutes, tCadence);
  const state = othersWatchState(watch, activeOrg?.proactive_watches_enabled !== false);
  return (
    <li
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:flex-nowrap sm:px-5",
        className,
      )}
    >
      <div className="min-w-0 flex-1 space-y-1">
        <p className="truncate text-sm font-medium">{watch.title ?? t("watchCard")}</p>
        {watch.instructions && (
          <p className="text-muted-foreground line-clamp-2 text-xs">{watch.instructions}</p>
        )}
        <p className="text-muted-foreground text-xs">
          <span className="text-foreground/80">{t("ownedBy", { name: watch.owner_name })}</span>
          {state !== "unavailableAgent" && (
            <>
              {" · "}
              {watch.agent_name
                ? t("executedBy", { name: watch.agent_name })
                : t("unavailableAgent")}
            </>
          )}
        </p>
        <p className="text-muted-foreground text-xs">
          {watch.last_run_at
            ? t("rowLooked", { cadence, when: timeAgo(watch.last_run_at, tTime, locale) })
            : t("rowNeverLooked", { cadence })}
        </p>
        <p className="text-muted-foreground text-xs">{t("onlyOwnerChanges")}</p>
      </div>
      <Badge variant={state === "active" ? "secondary" : "outline"}>{t(state)}</Badge>
    </li>
  );
}
