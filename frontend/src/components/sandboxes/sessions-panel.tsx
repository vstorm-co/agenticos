"use client";

import { StatusText } from "@/components/ui";
import { useMemo, useState } from "react";
import { AlertTriangle, Activity } from "lucide-react";

import { ContextHelp } from "@/components/ui/context-help";
import { ActivityLog } from "@/components/sandboxes/activity-log";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  DataTable,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  ListCardControlsRow,
  ListCardEmpty,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Skeleton,
  type Column,
} from "@/components/ui";
import { useAgents, useSandboxPolicy, useSandboxSessions } from "@/hooks";
import { primaryConnection } from "@/lib/dashboard/sandbox";
import type { SandboxConnectionRecord, SandboxSession } from "@/lib/sandbox-connections-api";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import { DIALOG_WINDOW } from "@/lib/dialog-sizes";

interface SessionsPanelProps {
  /** The active container connections — the hosts that can be asked at all. */
  connections: SandboxConnectionRecord[];
  loadingConnections?: boolean;
}

/** Seconds since something happened, as a person reads them. */
function idle(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds / 3600)}h`;
}

/** Bytes as a person reads them, at the scale the number deserves. */
function size(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KiB`;
  if (bytes < 1024 * 1024 * 1024) return `${Math.round(bytes / (1024 * 1024))} MiB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GiB`;
}

/** Bytes against a ceiling, or nothing when the sample was not taken. */
function memory(session: SandboxSession): string {
  const used = session.usage?.memory_bytes;
  if (used === null || used === undefined) return "—";
  const limit = session.usage?.memory_limit_bytes;
  return limit ? `${size(used)} / ${size(limit)}` : size(used);
}

/**
 * How long this sandbox has left before it is reaped, when that is knowable.
 *
 * The number an operator is actually looking for: `29m` idle says nothing on its
 * own, and the ceiling it is measured against is the service's `idle_timeout` -
 * which the page has, because it asks for the policy anyway to name the runtimes.
 * A hibernated sandbox is not counting down: it has already been stopped.
 */
function reapsIn(session: SandboxSession, idleTimeout: number | null): number | null {
  if (idleTimeout === null || !session.alive) return null;
  return Math.max(0, idleTimeout - session.idle_seconds);
}

/** Which agent and chat a sandbox belongs to, in words. */
function belongsTo(session: SandboxSession, t: (key: string) => string): string {
  if (session.scope === null) return t("scopeRun");
  if (session.scope === "project") return t("scopeProject");
  if (session.scope === "conversation") return t("scopeConversation");
  if (session.scope === "channel") return t("scopeChannel");
  if (session.scope === "user") return t("scopeUser");
  return t("scopeAgent");
}

/**
 * What is running on one host, right now.
 *
 * Filtered to this organization by the backend rather than here — one `sandboxd`
 * serves every organization that registered a connection at its address, and a
 * client-side filter would mean the other tenants' containers had already been
 * sent to the browser. The search box below narrows only what that answer
 * already holds.
 *
 * Memory and CPU are opt-in because the service samples each sandbox
 * individually for them: a page that shows twenty should not pay twenty daemon
 * round trips to load.
 */
export function SessionsPanel({ connections, loadingConnections = false }: SessionsPanelProps) {
  const t = useTranslations("sandboxes.sessions");
  const states = useTranslations("states");
  const [usage, setUsage] = useState(false);
  const [watching, setWatching] = useState<string | null>(null);
  const [chosenId, setChosenId] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  // The chosen host, defaulting to the connection an agent that names none
  // gets — but saying which one it is, and offering the rest, rather than
  // silently showing one of three (#140).
  const connection =
    connections.find((entry) => entry.id === chosenId) ?? primaryConnection(connections);

  const {
    listing,
    isLoading: sessionsLoading,
    error,
  } = useSandboxSessions(connection?.id ?? null, usage);
  // Asked for the same reason the runtimes are: the ceilings in force are what
  // turn `29m` into `reaped in 1m`. One request per host, on a page an operator
  // opened to ask exactly that.
  const { policy } = useSandboxPolicy(connection?.id ?? null);
  // Names for the ids the host answers with. It knows the agent that opened each
  // sandbox and nothing about what that agent is called.
  const { agents } = useAgents();
  const nameOf = useMemo(() => {
    const byId = new Map(agents.map((agent) => [agent.id, agent.name]));
    return (session: SandboxSession) => {
      if (session.scope === "project") return t("projectSandbox");
      return session.agent_id === null ? null : (byId.get(session.agent_id) ?? null);
    };
  }, [agents, t]);

  const watched = useMemo(
    () => (listing?.sessions ?? []).find((session) => session.session_id === watching) ?? null,
    [listing, watching],
  );

  const visible = useMemo(() => {
    const sessions = listing?.sessions ?? [];
    const needle = query.trim().toLowerCase();
    if (!needle) return sessions;
    return sessions.filter((session) =>
      [session.session_id, session.runtime, session.state, nameOf(session) ?? ""].some((field) =>
        field.toLowerCase().includes(needle),
      ),
    );
  }, [listing, query, nameOf]);

  const columns = useMemo<Column<SandboxSession>[]>(
    () => [
      {
        key: "session",
        kind: "text",
        value: (session) => nameOf(session) ?? session.session_id,
        className: "pl-6",
        header: t("session"),

        // The agent, with the key underneath. A column of
        // `xc-40bfd3cc-ca1b1445-d9bdc4992aba470eb26e8716d3c77aaa` answers no
        // question anybody brought to this page: whose sandbox is this, and may
        // I close it. The id stays because it is what the service is asked with.
        cell: (session) => (
          <span className="flex min-w-0 flex-col">
            <span className="text-foreground text-xs font-medium">
              {nameOf(session) ?? t("anAgent")}
            </span>
            <span className="text-muted-foreground truncate font-mono text-xs">
              {session.session_id}
            </span>
          </span>
        ),
      },
      {
        key: "runtime",
        kind: "choice",
        value: (session) => session.runtime,
        header: t("runtime"),
        cell: (session) => <span className="text-muted-foreground text-xs">{session.runtime}</span>,
      },
      {
        key: "sharedBy",
        kind: "choice",
        value: (session) => belongsTo(session, t),
        header: t("sharedBy"),
        // A link where there is one to give. "one conversation" is the scope; the
        // conversation itself is the thing an operator wants when a sandbox is
        // holding memory they cannot account for.
        // A link only where it leads somewhere: the chat page lists its owner's
        // threads, so one to anybody else's lands on an empty sidebar dressed as
        // the conversation - and this listing is organization-wide, which made
        // that most of the column. The same test the workspace table applies.
        cell: (session) =>
          session.conversation_id === null || !session.conversation_is_callers ? (
            <span className="text-muted-foreground text-xs">{belongsTo(session, t)}</span>
          ) : (
            <Link
              href={`/chat?id=${session.conversation_id}`}
              className="text-muted-foreground hover:text-foreground text-xs underline decoration-dotted"
            >
              {belongsTo(session, t)}
            </Link>
          ),
      },
      {
        key: "state",
        kind: "choice",
        value: (session) => session.state,
        header: t("state"),
        cell: (session) => (
          // Hibernated is not dead: the sandbox was stopped to free a slot and its
          // files and log are still there. Said in words on hover, because the
          // state name alone reads as a failure to anybody who has not read the
          // service's documentation (#1039).
          <StatusText
            tone={session.alive ? "success" : "neutral"}
            title={session.alive ? t("stateRunningMeans") : t("stateHibernatedMeans")}
          >
            {session.state}
          </StatusText>
        ),
      },
      {
        key: "idle",
        kind: "duration",
        value: (session) => session.idle_seconds,
        header: t("idle"),
        cell: (session) => {
          const left = reapsIn(session, policy?.idle_timeout ?? null);
          return (
            <span className="flex flex-col">
              <span className="text-muted-foreground text-xs">{idle(session.idle_seconds)}</span>
              {left !== null && (
                <span
                  className={cn(
                    "text-xs",
                    left < 120 ? "text-amber-700 dark:text-amber-400" : "text-muted-foreground",
                  )}
                >
                  {t("reapedIn", { time: idle(left) })}
                </span>
              )}
            </span>
          );
        },
      },
      {
        key: "memory",
        kind: "number",
        value: (session) => session.usage?.memory_bytes,
        header: t("memory"),
        cell: (session) => <span className="text-muted-foreground text-xs">{memory(session)}</span>,
      },
      {
        key: "activity",
        className: "pr-6 @max-md/table:text-left",
        header: t("activity"),
        align: "right",
        cell: (session) => (
          <Button
            variant="ghost"
            size="sm"
            aria-label={t("activityOf", { id: session.session_id })}
            // Opens only. The log is a modal, so while one is open its row is
            // behind it and out of the accessibility tree - a second label on this
            // button would be one nothing can read and nothing can press.
            onClick={() => setWatching(session.session_id)}
          >
            {t("show")}
          </Button>
        ),
      },
    ],
    [t, nameOf, policy],
  );

  const isLoading = loadingConnections || sessionsLoading;

  if (connection === null && !loadingConnections)
    return (
      <Card className="flex min-h-0 min-w-0 flex-1 flex-col overflow-auto">
        <CardContent className="flex min-h-0 flex-1 flex-col p-0">
          <ListCardEmpty
            icon={Activity}
            title={t("noContainerConnection")}
            description={t("noContainerConnectionHint")}
          />
        </CardContent>
      </Card>
    );

  const sessions = listing?.sessions ?? [];

  return (
    <Card
      className="@container/sessions flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
      role={loadingConnections ? "status" : undefined}
      aria-label={loadingConnections ? states("loading") : undefined}
      aria-busy={loadingConnections || undefined}
    >
      <CardHeader className="shrink-0 flex-col gap-3 space-y-0 border-b px-(--card-pad) py-4 @3xl/sessions:flex-row @3xl/sessions:items-center @3xl/sessions:justify-between">
        {loadingConnections ? (
          <div
            className="flex w-full flex-col gap-3 @3xl/sessions:flex-row @3xl/sessions:items-center @3xl/sessions:justify-between"
            aria-hidden="true"
          >
            <div className="space-y-2">
              <Skeleton className="h-5 w-40" />
              <Skeleton className="h-3 w-48 max-w-full" />
            </div>
            <Skeleton className="h-8 w-32 max-w-full" />
          </div>
        ) : (
          <>
            <div className="min-w-0 space-y-1">
              <CardTitle className="flex min-w-0 items-center gap-2 text-sm">
                <Activity className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                <span className="min-w-0 break-words">
                  {t("runningOn", { name: connection?.name ?? "" })}
                </span>
                <ContextHelp>{t("whatSessionsAre")}</ContextHelp>
              </CardTitle>
              <CardDescription className="text-xs">
                {listing === null ? (
                  <Skeleton className="h-4 w-48 max-w-full" />
                ) : listing.tenant_limit ? (
                  t("sessionsOfLimit", { count: sessions.length, limit: listing.tenant_limit })
                ) : (
                  t("sessionsCount", { count: sessions.length })
                )}
              </CardDescription>
            </div>
            <div className="flex min-w-0 flex-wrap items-center gap-3 @3xl/sessions:shrink-0">
              {connections.length > 1 && (
                <Select
                  value={connection?.id}
                  // A session id names a sandbox on one host, so an activity log
                  // left open would ask the new host for the old host's session.
                  onValueChange={(id) => {
                    setChosenId(id);
                    setWatching(null);
                  }}
                >
                  <SelectTrigger
                    className="h-auto min-h-9 w-full max-w-full min-w-0 @sm/sessions:w-fit @sm/sessions:min-w-44 [&>span:first-of-type]:[overflow-wrap:anywhere] [&>span:first-of-type]:whitespace-normal"
                    aria-label={t("host")}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {connections.map((entry) => (
                      <SelectItem key={entry.id} value={entry.id}>
                        {entry.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              <label className="flex items-center gap-2 text-xs">
                <span className="text-muted-foreground">{t("sampleMemory")}</span>
                <Switch
                  checked={usage}
                  onCheckedChange={setUsage}
                  aria-label={t("sampleMemoryAndCpu")}
                />
              </label>
            </div>
          </>
        )}
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col p-0">
        <ListCardControlsRow>
          {loadingConnections ? (
            <Skeleton aria-hidden="true" className="h-9 w-64 max-w-full" />
          ) : (
            <SearchInput value={query} onChange={setQuery} placeholder={t("searchSessions")} />
          )}
        </ListCardControlsRow>
        <DataTable<SandboxSession>
          // Paged only past one page: a "1-3 of 3 · 1/1" bar repeated the count.
          clientPagination
          fillHeight
          columns={columns}
          rows={visible}
          query={query}
          stackOnNarrow
          getRowKey={(session) => session.session_id}
          loading={isLoading}
          error={
            error === null ? undefined : (
              <span className="inline-flex items-start gap-2 text-left">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                {error}
              </span>
            )
          }
          empty={
            <ListCardEmpty
              icon={Activity}
              title={
                sessions.length === 0 ? t("nothingRunningSandboxOpens") : t("noSessionMatches")
              }
              onClearFilters={sessions.length > 0 ? () => setQuery("") : undefined}
            />
          }
        />

        {/* A dialog rather than a panel under the table. Expanded in place, the log
            was a table inside a table - its columns lining up with none of the
            ones above them, its scroll box competing with the page's, and the row
            it belonged to pushed out of sight by it. It is also the one thing on
            this page somebody reads rather than scans, which is what a dialog is
            for. */}
        <Dialog open={watching !== null} onOpenChange={(open) => !open && setWatching(null)}>
          {/* The same shape as the file viewer, for the same reason: this is a log
              with five columns and three hundred rows, read rather than glanced at,
              and a `max-w-3xl` box turned every target into an ellipsis. */}
          <DialogContent className={DIALOG_WINDOW}>
            <DialogHeader className="gap-1 pr-8">
              <DialogTitle className="text-base">
                {watched === null
                  ? t("activity")
                  : watched.scope === "project"
                    ? t("projectSandbox")
                    : t("activityOfAgent", { name: nameOf(watched) ?? t("anAgent") })}
              </DialogTitle>
              {/* What the service records, and what it does not. The distinction is
                  the reason this log can be shown to anybody who can see the page:
                  it audits what was done, and is not a way to read the work. */}
              <DialogDescription className="text-xs">{t("whatIsRecorded")}</DialogDescription>
              {watching !== null && (
                <p className="text-muted-foreground truncate font-mono text-xs">{watching}</p>
              )}
            </DialogHeader>
            <div className="min-h-0 flex-1 overflow-auto">
              {watching !== null && <ActivityLog sessionId={watching} />}
            </div>
          </DialogContent>
        </Dialog>
      </CardContent>
    </Card>
  );
}

/** Keep the same column definitions and table frame while the host list loads. */
export function SessionsPanelLoading() {
  return <SessionsPanel connections={[]} loadingConnections />;
}
