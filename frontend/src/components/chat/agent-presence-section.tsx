"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { ChevronDown, Monitor, Pin, PinOff, SquarePen } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { PresenceRing } from "@/components/agents/presence-ring";
import { blobLook } from "@/lib/avatar-blob";
import { Button, IconButton, Popover, PopoverAnchor, PopoverContent } from "@/components/ui";
import { IconTooltip } from "@/components/ui/tooltip";
import type { AvatarMood } from "@/components/ui/avatar-face";
import { useAgentPresence, useSetAgentPin } from "@/hooks/use-agent-presence";
import { useActionPhrase } from "@/hooks/use-approval-action";
import {
  callToDecide,
  waitsOnOthers,
  type AgentPresence,
  type PresenceRun,
  type PresenceState,
} from "@/lib/agent-presence-api";
import { ROUTES } from "@/lib/constants";
import { formatElapsed } from "@/lib/elapsed";
import { toolCaption } from "@/lib/agent-step-captions";
import { toolEntry, toolLabel } from "@/lib/tool-catalog";
import { cn, timeAgo } from "@/lib/utils";
import { useChatBandsStore } from "@/stores";

import { PresenceNeeds } from "./presence-needs";

/** The section's key among the chat list's folded bands. */
const AGENTS_BAND = "presence:agents";

/** How long the pointer rests on a row before its runs open, and leaves before they close. */
const OPEN_DELAY_MS = 350;
const CLOSE_DELAY_MS = 150;

/** The face's expression; a thinking, working or waiting agent keeps a calm one, the dot says it. */
const MOOD: Partial<Record<PresenceState, AvatarMood>> = {
  stopped: "failed",
  done: "done",
};

/** Rows the section always shows, however quiet the agents in them. */
const ALWAYS_SHOWN = 3;

/**
 * The agents the section shows before it is opened in full: every one at work
 * for the reader, waiting on them, stopped or with an answer ready, every
 * pinned one, and the first few otherwise. Order is the server's.
 */
export function shownAgents(items: AgentPresence[]): AgentPresence[] {
  return items.filter(
    (agent, index) => index < ALWAYS_SHOWN || agent.pinned || agent.state !== "idle",
  );
}

function inFlight(state: PresenceState): boolean {
  return state === "thinking" || state === "working";
}

/** A clock for the elapsed times, ticking only while something is in flight. */
function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [ticking]);
  return now;
}

type Translate = ReturnType<typeof useTranslations>;

/** The step a run is in, as the chat says it while the step runs: "Handing work to a
 * delegate" rather than "Task", where the catalog has the words for it. */
function stepText(step: string, tTools: Translate): string {
  return toolEntry(step)?.captionKey === undefined
    ? toolLabel(step, tTools)
    : toolCaption(step, tTools);
}

/** What one run is doing, in the words a row shows under the agent's name: what it
 * asks of the person, or one line of what came of it, where the server says. The runs
 * list says only that a run waits (`brief`): the ask itself is spelt out below it. */
function doing(
  run: PresenceRun,
  t: Translate,
  tTools: Translate,
  action: (toolName: string) => string,
  brief = false,
): string {
  switch (run.state) {
    case "working":
      return run.step ? stepText(run.step, tTools) : t("thinking");
    case "thinking":
      return t("thinking");
    case "waiting": {
      if (waitsOnOthers(run)) return t("waitingOthers");
      if (brief) return run.waiting_for === "answer" ? t("waitingAnswer") : t("waitingApproval");
      if (run.waiting_for === "answer")
        return run.questions[0]?.questions[0]?.question ?? t("waitingAnswer");
      const call = callToDecide(run);
      return call ? t("approveAction", { action: action(call.tool_name) }) : t("waitingApproval");
    }
    case "stopped":
      return run.headline ?? t("stopped");
    case "done":
      return run.headline ?? t("done");
    case "idle":
      return "";
  }
}

/** What one run is doing, in a few words: the step it is in, or that it waits on the reader. */
export function presenceLine(run: PresenceRun, t: Translate, tTools: Translate): string {
  return doing(run, t, tTools, () => "", true);
}

/** Where one run happens, named for a person: in its project, where it has one. */
function where(run: PresenceRun, t: Translate, nameOf: (id: string) => string | null): string {
  let place: string;
  if (run.place === "delegation") {
    const name = run.for_agent_id ? nameOf(run.for_agent_id) : null;
    place = name ? t("forAgent", { name }) : t("place.delegation");
  } else {
    place = run.place_label ?? t(`place.${run.place}`);
  }
  return run.project_name ? t("inProject", { project: run.project_name, place }) : place;
}

/** The live view of a run's browser or screen, where its person can watch and take over. */
function liveViewPath(run: PresenceRun): string | null {
  return run.live_view
    ? `/browse/${encodeURIComponent(run.run_id)}/${encodeURIComponent(run.live_view)}`
    : null;
}

/**
 * The chat sidebar's Agents: the reader's agents and what each does for them now.
 *
 * Pinned, recent, and any agent at work on the reader's behalf or waiting on
 * them, most demanding first - the order and the states come from the server
 * (`GET /agents/presence`). A row opens where the work is: the conversation of
 * its most demanding run, the run itself when it has no conversation, and - when
 * it is idle - the reader's last chat with it, a new one when there is none, or
 * a draft's builder. Resting on a row lists every run it
 * stands for, each opening its own place.
 *
 * A person keeps many chats with one agent, and a routine writes either to a
 * new chat each run or to one shared chat; a run's own `conversation_id` is
 * whichever it was, so opening a run always lands in its chat. A new chat with
 * the agent stays one click away on every row, busy or not.
 */
/** The state in words for a screen reader and a hover: a quiet draft is a draft, a
 * quiet published agent is ready. */
function stateLabel(agent: AgentPresence, t: Translate): string {
  if (agent.runs[0] && waitsOnOthers(agent.runs[0])) return t("waitingOthers");
  if (agent.state !== "idle") return t(`state.${agent.state}`);
  return agent.draft ? t("draft") : t("ready");
}

/**
 * Where a click on an agent with nothing under way lands: a draft in its builder,
 * since nobody chats with an unpublished agent; otherwise the reader's last chat
 * with it, and a new one when there is none. A new chat stays on the row's pen.
 */
function useOpenQuiet(
  onOpenConversation: (conversationId: string) => void,
  onStartWith: (agentId: string) => void,
): (agent: AgentPresence) => void {
  const router = useRouter();
  return (agent) => {
    if (agent.draft) router.push(ROUTES.AGENT_DETAIL(agent.agent_id));
    else if (agent.last_conversation_id) onOpenConversation(agent.last_conversation_id);
    else onStartWith(agent.agent_id);
  };
}

/** The reader's agents, asked again whenever another conversation opens. */
function usePresenceItems(currentConversationId: string | null): AgentPresence[] {
  const { data, refetch } = useAgentPresence();
  // Opening a conversation is what settles a finished run; ask again at once
  // rather than at the next slow poll, so the row stops saying "ready".
  const opened = useRef(currentConversationId);
  useEffect(() => {
    if (opened.current === currentConversationId) return;
    opened.current = currentConversationId;
    void refetch();
  }, [currentConversationId, refetch]);
  return data?.items ?? [];
}

/**
 * The Agents section on the collapsed rail: each agent's face with the dot the
 * list draws, the click its row has, and its name and status on hover.
 */
export function AgentPresenceRail({
  onOpenConversation,
  onStartWith,
  currentConversationId,
}: {
  onOpenConversation: (conversationId: string) => void;
  onStartWith: (agentId: string) => void;
  currentConversationId: string | null;
}) {
  const t = useTranslations("chat.presence");
  const tTools = useTranslations("chat.tools");
  const action = useActionPhrase();
  const router = useRouter();
  // The same agents the folded-open list starts with; the quiet rest are a
  // click away there, and a column of faces nobody is waiting on is noise here.
  const items = shownAgents(usePresenceItems(currentConversationId));
  const openQuiet = useOpenQuiet(onOpenConversation, onStartWith);
  if (items.length === 0) return null;
  return (
    <>
      <ul aria-label={t("heading")} className="flex flex-col items-center gap-0.5" data-agent-rail>
        {items.map((agent) => {
          const top = agent.runs[0];
          const doingNow = top ? doing(top, t, tTools, action) : stateLabel(agent, t);
          const status =
            agent.runs.length > 1
              ? `${doingNow} · ${t("runCount", { count: agent.runs.length })}`
              : doingNow;
          return (
            <li key={agent.agent_id}>
              <IconTooltip label={`${agent.name} · ${status}`}>
                <button
                  type="button"
                  data-agent-rail-face={agent.agent_id}
                  aria-label={`${agent.name}, ${status}`}
                  onClick={() => {
                    if (!top) openQuiet(agent);
                    else if (top.conversation_id) onOpenConversation(top.conversation_id);
                    else router.push(`${ROUTES.RUNS}?run=${top.run_id}`);
                  }}
                  className="hover:bg-foreground/5 flex size-11 items-center justify-center rounded-lg transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]"
                >
                  <PresenceRing
                    state={agent.state}
                    label={stateLabel(agent, t)}
                    draft={agent.draft}
                    color={blobLook(agent.slug, agent.avatar_color).body}
                  >
                    <AgentAvatar
                      agentId={agent.agent_id}
                      slug={agent.slug}
                      hasAvatar={agent.has_avatar}
                      colorSlot={agent.avatar_color}
                      size="sm"
                      className="size-7"
                      mood={MOOD[agent.state]}
                    />
                  </PresenceRing>
                </button>
              </IconTooltip>
            </li>
          );
        })}
      </ul>
      {/* Agents above, conversations below, as in the list. */}
      <span aria-hidden className="bg-border my-1.5 h-px w-6 shrink-0" />
    </>
  );
}

export function AgentPresenceSection({
  onOpenConversation,
  onStartWith,
  currentConversationId,
}: {
  onOpenConversation: (conversationId: string) => void;
  /** A new chat with this agent answering. */
  onStartWith: (agentId: string) => void;
  currentConversationId: string | null;
}) {
  const t = useTranslations("chat.presence");
  const items = usePresenceItems(currentConversationId);
  const now = useNow(items.some((agent) => inFlight(agent.state)));

  const folded = useChatBandsStore((state) => state.folded.includes(AGENTS_BAND));
  const toggle = useChatBandsStore((state) => state.toggle);
  const [all, setAll] = useState(false);

  if (items.length === 0) return null;
  const names = new Map(items.map((agent) => [agent.agent_id, agent.name]));
  const nameOf = (id: string) => names.get(id) ?? null;
  const shown = shownAgents(items);
  const hidden = items.length - shown.length;

  return (
    <section aria-labelledby="agent-presence-heading" className="pb-2" data-agent-presence>
      {/* Folds like the chat bands below it, and is remembered with them. */}
      <h3 id="agent-presence-heading">
        <button
          type="button"
          aria-expanded={!folded}
          onClick={() => toggle(AGENTS_BAND, folded)}
          className="group/band text-muted-foreground hover:text-foreground hover:bg-muted/60 flex min-h-8 w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]"
        >
          <span>{t("heading")}</span>
          {folded && <span className="text-muted-foreground/70 tabular-nums">{items.length}</span>}
          <ChevronDown
            className={cn(
              "ml-auto h-3.5 w-3.5 opacity-0 transition-[transform,opacity] group-hover/band:opacity-100 group-focus-visible/band:opacity-100",
              folded && "-rotate-90 opacity-100",
            )}
            aria-hidden
          />
        </button>
      </h3>
      <div
        className="sidebar-group-content"
        data-open={!folded || undefined}
        inert={folded}
        aria-hidden={folded || undefined}
      >
        <ul className="sidebar-group-links min-h-0 space-y-0.5">
          {(all ? items : shown).map((agent) => (
            <AgentRow
              key={agent.agent_id}
              agent={agent}
              now={now}
              nameOf={nameOf}
              onOpenConversation={onOpenConversation}
              onStartWith={onStartWith}
            />
          ))}
          {hidden > 0 && (
            <li>
              <button
                type="button"
                aria-expanded={all}
                onClick={() => setAll(!all)}
                className="text-muted-foreground hover:text-foreground hover:bg-muted/60 flex min-h-8 w-full items-center rounded-md px-2 py-1 text-left text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]"
              >
                {all ? t("showFewer") : t("showAll", { count: hidden })}
              </button>
            </li>
          )}
        </ul>
      </div>
    </section>
  );
}

function AgentRow({
  agent,
  now,
  nameOf,
  onOpenConversation,
  onStartWith,
}: {
  agent: AgentPresence;
  now: number;
  nameOf: (id: string) => string | null;
  onOpenConversation: (conversationId: string) => void;
  onStartWith: (agentId: string) => void;
}) {
  const t = useTranslations("chat.presence");
  const tTools = useTranslations("chat.tools");
  const tSteps = useTranslations("chat.steps");
  const tTime = useTranslations("time");
  const locale = useLocale();
  const action = useActionPhrase();
  const router = useRouter();
  const pin = useSetAgentPin();
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);
  const fromKeyboard = useRef(false);
  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );
  const later = (next: boolean, delay: number) => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(next), delay);
  };

  const top = agent.runs[0];
  const openQuiet = useOpenQuiet(onOpenConversation, onStartWith);
  const goTo = (run: PresenceRun) => {
    setOpen(false);
    if (run.conversation_id) onOpenConversation(run.conversation_id);
    else router.push(`${ROUTES.RUNS}?run=${run.run_id}`);
  };
  const elapsed = (run: PresenceRun) =>
    formatElapsed(now - Date.parse(run.step_started_at ?? run.started_at), tSteps);
  // A row always says something: what it does now, else - never run yet - what it
  // is for. A quiet agent that has worked takes one line, with when at its end.
  const quietSince = !top && !agent.draft && agent.last_active_at ? agent.last_active_at : null;
  const status = top
    ? doing(top, t, tTools, action)
    : agent.draft
      ? t("draft")
      : quietSince
        ? null
        : (agent.description ?? t("ready"));
  const via = top?.place === "delegation" ? where(top, t, nameOf) : (top?.project_name ?? null);
  const screen = agent.runs.find((run) => run.live_view !== null);
  const watch = (run: PresenceRun) => {
    const path = liveViewPath(run);
    if (path === null) return;
    setOpen(false);
    router.push(path);
  };

  return (
    <li
      className="group/agent relative"
      onPointerEnter={(event) => {
        if (event.pointerType === "mouse" && agent.runs.length > 0) later(true, OPEN_DELAY_MS);
      }}
      onPointerLeave={(event) => {
        if (event.pointerType === "mouse") later(false, CLOSE_DELAY_MS);
      }}
    >
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverAnchor asChild>
          <button
            type="button"
            data-agent-row={agent.agent_id}
            onClick={() => (top ? goTo(top) : openQuiet(agent))}
            // The runs open on a resting pointer; from the keyboard, on the
            // right arrow, as a submenu does, and focus moves into them.
            aria-haspopup={agent.runs.length > 0 ? "dialog" : undefined}
            aria-expanded={agent.runs.length > 0 ? open : undefined}
            aria-keyshortcuts={agent.runs.length > 0 ? "ArrowRight" : undefined}
            onKeyDown={(event) => {
              if (event.key !== "ArrowRight" || agent.runs.length === 0) return;
              event.preventDefault();
              fromKeyboard.current = true;
              setOpen(true);
            }}
            className={cn(
              "hover:bg-muted/60 flex min-h-10 w-full items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]",
              // Room for the actions only while they show over the row.
              screen
                ? "group-focus-within/agent:pr-28 group-hover/agent:pr-28"
                : "group-focus-within/agent:pr-24 group-hover/agent:pr-24",
              top && inFlight(top.state) && "pr-14",
            )}
          >
            <PresenceRing
              state={agent.state}
              label={stateLabel(agent, t)}
              draft={agent.draft}
              color={blobLook(agent.slug, agent.avatar_color).body}
            >
              <AgentAvatar
                agentId={agent.agent_id}
                slug={agent.slug}
                hasAvatar={agent.has_avatar}
                colorSlot={agent.avatar_color}
                size="sm"
                className="size-7"
                mood={MOOD[agent.state]}
              />
            </PresenceRing>
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-1 text-sm">
                <span className="truncate">{agent.name}</span>
                {/* Two chats or a chat and a routine at once read as one agent
                    otherwise; the runs themselves are on the popover. */}
                {agent.runs.length > 1 && (
                  <span
                    data-agent-run-count
                    className="bg-foreground/[0.07] text-muted-foreground shrink-0 rounded-full px-1.5 text-xs leading-4 font-medium tabular-nums"
                  >
                    <span aria-hidden>×{agent.runs.length}</span>
                    <span className="sr-only">{t("runCount", { count: agent.runs.length })}</span>
                  </span>
                )}
                {screen && (
                  <Monitor
                    className="text-muted-foreground size-3.5 shrink-0 group-focus-within/agent:hidden group-hover/agent:hidden"
                    aria-label={t("screenOpen")}
                    role="img"
                  />
                )}
              </span>
              {status && (
                <span
                  className={cn(
                    "block truncate text-xs",
                    agent.state === "waiting"
                      ? "text-warning-ink"
                      : agent.state === "stopped"
                        ? "text-destructive-ink"
                        : agent.state === "done"
                          ? "text-success-ink"
                          : "text-muted-foreground",
                    // What it is doing, with a light passing over it while it does.
                    inFlight(agent.state) && "shimmer-text",
                  )}
                >
                  {via ? t("statusVia", { status, via }) : status}
                </span>
              )}
            </span>
            {quietSince && (
              <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
                <span
                  aria-hidden
                  className="group-focus-within/agent:hidden group-hover/agent:hidden"
                >
                  {timeAgo(quietSince, tTime, locale)}
                </span>
                <span className="sr-only">
                  {t("lastActive", { when: timeAgo(quietSince, tTime, locale) })}
                </span>
              </span>
            )}
          </button>
        </PopoverAnchor>
        <span className="text-muted-foreground pointer-events-none absolute top-1/2 right-2 flex -translate-y-1/2 items-center gap-1 text-xs tabular-nums group-focus-within/agent:hidden group-hover/agent:hidden">
          {top && inFlight(top.state) ? elapsed(top) : null}
        </span>
        <span className="absolute top-1/2 right-1 hidden -translate-y-1/2 items-center group-focus-within/agent:flex group-hover/agent:flex">
          {screen && (
            <IconButton
              className="size-7"
              aria-label={t("watchScreen", { name: agent.name })}
              onClick={() => watch(screen)}
            >
              <Monitor />
            </IconButton>
          )}
          {/* A draft has no chat to start: its row opens the builder. */}
          {!agent.draft && (
            <IconButton
              className="size-7"
              aria-label={t("newChatWith", { name: agent.name })}
              onClick={() => onStartWith(agent.agent_id)}
            >
              <SquarePen />
            </IconButton>
          )}
          <IconButton
            className="size-7"
            aria-label={
              agent.pinned ? t("unpin", { name: agent.name }) : t("pin", { name: agent.name })
            }
            aria-pressed={agent.pinned}
            disabled={pin.isPending}
            onClick={() => pin.mutate({ agentId: agent.agent_id, pinned: !agent.pinned })}
          >
            {agent.pinned ? <PinOff /> : <Pin />}
          </IconButton>
        </span>
        <PopoverContent
          side="right"
          align="start"
          className="w-80 p-1.5"
          onOpenAutoFocus={(event) => {
            if (fromKeyboard.current) fromKeyboard.current = false;
            else event.preventDefault();
          }}
          onPointerEnter={() => later(true, 0)}
          onPointerLeave={() => later(false, CLOSE_DELAY_MS)}
        >
          <p className="text-muted-foreground px-2 pt-1 pb-1.5 text-xs font-medium">
            {t("runsOf", { name: agent.name })}
          </p>
          <ul className="space-y-0.5">
            {agent.runs.map((run) => (
              <li key={run.run_id}>
                <button
                  type="button"
                  data-presence-run={run.run_id}
                  onClick={() => goTo(run)}
                  className="hover:bg-muted/60 flex w-full flex-col rounded-md px-2 py-1.5 text-left focus-visible:outline-2 focus-visible:outline-offset-[-2px]"
                >
                  <span className="block w-full truncate text-sm">{where(run, t, nameOf)}</span>
                  <span className="text-muted-foreground block w-full truncate text-xs">
                    {inFlight(run.state)
                      ? t("statusFor", {
                          status: doing(run, t, tTools, action),
                          elapsed: elapsed(run),
                        })
                      : doing(run, t, tTools, action, true)}
                  </span>
                </button>
                {run.live_view && (
                  <div className="px-2 pb-2">
                    <Button size="sm" variant="outline" onClick={() => watch(run)}>
                      <Monitor />
                      {t("watch")}
                    </Button>
                  </div>
                )}
                <PresenceNeeds run={run} agentName={agent.name} onOpen={() => goTo(run)} />
              </li>
            ))}
          </ul>
        </PopoverContent>
      </Popover>
    </li>
  );
}
