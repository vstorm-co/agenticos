"use client";

import { RoutineAutoPause } from "@/components/triggers/failure-policy-field";
import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { Archive, ArchiveRestore, Pencil, Radar, Trash2 } from "lucide-react";
import { InboxIcon as Inbox } from "@/components/icons/product-icons";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/states";
import {
  Badge,
  Button,
  ListCard,
  ListCardEmpty,
  Switch,
  ActionTooltip,
  TooltipProvider,
} from "@/components/ui";
import { useAgents, useMcpConnections, useOrganizations } from "@/hooks";
import { useWatchConnections, useWatches } from "@/hooks/use-watches";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import { cn, timeAgo } from "@/lib/utils";
import { cadenceLabel } from "@/lib/watch-cadence";
import type { Watch } from "@/lib/watches-api";
import { WatchAccount } from "./watch-account";
import { WatchDialog } from "./watch-dialog";

/** Where the findings of watches are listed, already narrowed to them. */
export const WATCH_FINDINGS = `${ROUTES.INBOX}?filter=watches`;

/** Whether the person may start a watch here: the organization allows it and they have an account. */
export function useCanWatch(): boolean {
  const { activeOrg } = useOrganizations();
  const { connections } = useWatchConnections();
  return activeOrg?.proactive_watches_enabled === true && connections.length > 0;
}

/**
 * What the person has the platform watch in their own connections (#2301), under
 * Routines beside what runs on a schedule: each watch with its account, how often
 * it looks and when it last did, how many of its findings wait in the inbox, why
 * one that is on is not being read, and the controls to change, pause or remove it.
 */
export function WatchesCard({
  onNew,
  agentId,
  watchId,
}: {
  onNew?: () => void;
  agentId?: string;
  watchId?: string;
}) {
  const t = useTranslations("watches");
  const tc = useTranslations("common");
  const ts = useTranslations("states");
  const tErrors = useTranslations("errors");
  const router = useRouter();
  const { activeOrg } = useOrganizations();
  const { connections } = useMcpConnections();
  const { connections: watchableAccounts } = useWatchConnections();
  // A chat result names one watch, which may have been archived since: it still
  // shows, with Restore.
  const {
    watches: allWatches,
    isLoading,
    error,
    refetch,
    update,
    remove,
    archive,
    unarchive,
  } = useWatches({ includeArchived: watchId !== undefined });
  const watches = allWatches.filter(
    (watch) => (!agentId || watch.agent_id === agentId) && (!watchId || watch.id === watchId),
  );
  // A connection whose sign-in lapsed is still "on", and a look through it reads
  // nothing - so the row says so rather than looking as if it were working.
  const lapsed = new Set(connections.filter((each) => !each.authorized).map((each) => each.id));
  const [editing, setEditing] = useState<Watch | null>(null);

  const allowed = activeOrg?.proactive_watches_enabled === true;
  const act = async (work: () => Promise<unknown>, done: string) => {
    try {
      await work();
      toast.success(done);
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };

  return (
    <ListCard
      fill
      namedByPage={!watchId}
      title={t(watchId ? "watchCard" : "title")}
      counted={isLoading || error || watchId ? null : t("count", { count: watches.length })}
      contentClassName="p-0"
      headerTour="routines-watches"
      controls={
        watches.length > 0 && (
          <Button asChild variant="ghost" size="sm">
            <Link href={WATCH_FINDINGS}>
              <Inbox className="h-4 w-4" aria-hidden />
              {t("findings")}
            </Link>
          </Button>
        )
      }
    >
      {error ? (
        <ErrorState cta={{ label: tc("retry"), onClick: () => void refetch() }} />
      ) : isLoading ? (
        <ul className="divide-border divide-y" role="status" aria-label={ts("loading")}>
          {[0, 1].map((watch) => (
            <li
              key={watch}
              className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:flex-nowrap sm:px-5"
              aria-hidden
            >
              <div className="min-w-0 flex-1 space-y-1">
                <Skeleton className="h-5 w-1/3" />
                <Skeleton className="h-4 w-2/3" />
              </div>
              <Skeleton className="h-8 w-24" />
            </li>
          ))}
        </ul>
      ) : watches.length > 0 ? (
        <ul className="divide-border divide-y">
          {watches.map((watch) => (
            <WatchRow
              key={watch.id}
              watch={watch}
              lapsed={lapsed.has(watch.connection_id)}
              onEdit={() => setEditing(watch)}
              onToggle={(on) =>
                act(
                  () => update({ id: watch.id, changes: { is_active: on } }),
                  on ? t("resumed") : t("paused"),
                )
              }
              onRemove={() => act(() => remove(watch.id), t("removed"))}
              onArchive={() => act(() => archive(watch.id), t("archived"))}
              onRestore={() => act(() => unarchive(watch.id), t("restored"))}
            />
          ))}
        </ul>
      ) : watchId ? (
        <ListCardEmpty icon={Radar} title={t("watchUnavailable")} />
      ) : !allowed ? (
        <ListCardEmpty icon={Radar} title={t("offTitle")} description={t("orgOff")} />
      ) : watchableAccounts.length === 0 ? (
        <ListCardEmpty
          icon={Radar}
          title={t("noConnectionsTitle")}
          description={t("noConnections")}
          cta={{ label: t("connect"), onClick: () => router.push(ROUTES.MCP_SERVERS) }}
        />
      ) : (
        <ListCardEmpty
          icon={Radar}
          title={t("emptyTitle")}
          description={t("emptyDescription")}
          cta={onNew ? { label: t("add"), onClick: onNew } : undefined}
        />
      )}
      {editing && (
        <WatchDialog open onOpenChange={(open) => !open && setEditing(null)} watch={editing} />
      )}
    </ListCard>
  );
}

export function WatchRow({
  className,
  watch,
  lapsed,
  onEdit,
  onToggle,
  onRemove,
  onArchive,
  onRestore,
  review,
}: {
  className?: string;
  watch: Watch;
  lapsed: boolean;
  /** A housekeeping suggestion about this watch and its review menu, where one is open. */
  review?: ReactNode;
  onEdit: () => void;
  onToggle: (on: boolean) => void;
  onRemove: () => void;
  onArchive: () => void;
  onRestore: () => void;
}) {
  const t = useTranslations("watches");
  const tTriggers = useTranslations("triggers");
  const tCadence = useTranslations("watches.cadence");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const { agents } = useAgents({ enabled: watch.agent_id !== null });
  const cadence = cadenceLabel(watch.interval_minutes, tCadence);
  const unsuccessful = watch.last_attempt_status && watch.last_attempt_status !== "completed";
  const archived = watch.archived_at != null;
  return (
    <li
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:flex-nowrap sm:px-5",
        className,
      )}
    >
      <div className="min-w-0 flex-1 space-y-1">
        <p className="truncate text-sm font-medium">{watch.title}</p>
        <RoutineAutoPause stoppedAt={watch.auto_stopped_at} count={watch.consecutive_failures} />
        <p className="text-muted-foreground text-xs">
          {watch.agent_id
            ? t("executedBy", {
                name:
                  agents.find((agent) => agent.id === watch.agent_id)?.name ??
                  t("unavailableAgent"),
              })
            : t("stopped.needs_agent")}
          {watch.agent_id && (
            <>
              {" "}
              ·{" "}
              {t(
                watch.pinned_version_id
                  ? "versionPinned"
                  : watch.environment_id
                    ? "environmentSelected"
                    : "versionFollowing",
              )}
            </>
          )}
        </p>
        {watch.report_mode === "every_check" && (
          <p className="text-muted-foreground text-xs">{t("everyCheck")}</p>
        )}
        <div className="text-muted-foreground flex min-w-0 items-center gap-1.5 text-xs">
          <WatchAccount
            server={watch.server}
            connectionName={watch.connection_name}
            className="text-foreground/80 shrink-0"
          />
          <span aria-hidden>·</span>
          <span className="truncate">
            {unsuccessful || watch.stopped || !watch.is_active
              ? cadence
              : watch.last_run_at
                ? t("rowLooked", { cadence, when: timeAgo(watch.last_run_at, tTime, locale) })
                : t("rowFirst", { cadence })}
          </span>
        </div>
        {unsuccessful && (
          <p className="text-destructive text-xs" role="status">
            {t(`attempt.${watch.last_attempt_status}`)}
            {watch.last_attempt_at && (
              <span className="text-muted-foreground">
                {" · "}
                {t("attemptedAt", { when: timeAgo(watch.last_attempt_at, tTime, locale) })}
              </span>
            )}
          </p>
        )}
        {watch.is_active &&
          !watch.stopped &&
          watch.agent_id &&
          watch.last_attempt_status !== "budget_paused" &&
          (!watch.ends_at || new Date(watch.next_run_at) < new Date(watch.ends_at)) && (
            <p className="text-muted-foreground text-xs">
              {t("nextCheck", {
                at: new Intl.DateTimeFormat(locale, {
                  dateStyle: "medium",
                  timeStyle: "short",
                }).format(new Date(watch.next_run_at)),
              })}
            </p>
          )}
      </div>
      {watch.waiting > 0 && (
        <Link
          href={WATCH_FINDINGS}
          className="bg-primary/10 text-primary hover:bg-primary/15 rounded-full px-2.5 py-0.5 text-xs font-medium"
        >
          {t("waiting", { count: watch.waiting })}
        </Link>
      )}
      {watch.urgent && <Badge variant="secondary">{t("urgentBadge")}</Badge>}
      {archived && <Badge variant="secondary">{tTriggers("archivedBadge")}</Badge>}
      {watch.is_active && watch.stopped && (
        <Badge variant="outline">{t(`stopped.${watch.stopped}`)}</Badge>
      )}
      {watch.is_active && !watch.stopped && lapsed && (
        <Badge variant="outline">{t("signInAgain")}</Badge>
      )}
      {review}
      <TooltipProvider>
        <div className="flex items-center gap-1">
          {archived ? (
            <ActionTooltip label={t("restoreLabel", { title: watch.title })}>
              <Button
                variant="ghost"
                size="icon"
                onClick={onRestore}
                aria-label={t("restoreLabel", { title: watch.title })}
              >
                <ArchiveRestore className="h-4 w-4" />
              </Button>
            </ActionTooltip>
          ) : (
            <>
              <ActionTooltip label={tTriggers(watch.is_active ? "pause" : "resume")}>
                <Switch
                  checked={watch.is_active}
                  onCheckedChange={onToggle}
                  aria-label={t("activeLabel", { title: watch.title })}
                />
              </ActionTooltip>
              <ActionTooltip label={t("editLabel", { title: watch.title })}>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={onEdit}
                  aria-label={t("editLabel", { title: watch.title })}
                >
                  <Pencil className="h-4 w-4" />
                </Button>
              </ActionTooltip>
              <ActionTooltip label={t("archiveLabel", { title: watch.title })}>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={onArchive}
                  aria-label={t("archiveLabel", { title: watch.title })}
                >
                  <Archive className="h-4 w-4" />
                </Button>
              </ActionTooltip>
            </>
          )}
          <ActionTooltip label={t("removeLabel", { title: watch.title })}>
            <Button
              variant="destructive-ghost"
              size="icon"
              onClick={onRemove}
              aria-label={t("removeLabel", { title: watch.title })}
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          </ActionTooltip>
        </div>
      </TooltipProvider>
    </li>
  );
}
