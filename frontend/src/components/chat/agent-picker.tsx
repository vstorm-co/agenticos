"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { Bot, CalendarClock, Check, ChevronDown, Star } from "lucide-react";
import { WorkflowIcon as Workflow } from "@/components/icons/product-icons";

import { Sheet, SheetContent } from "@/components/ui/sheet";
import { ActionSheetHeader } from "@/components/ui/action-sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useComposerOverlay } from "./use-composer-overlay";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { useAgents, usePermissions, useWorkflows } from "@/hooks";
import { useTriggers } from "@/hooks/use-triggers";
import { useWatches } from "@/hooks/use-watches";
import { useAgentSelectionStore } from "@/stores";
import { cn } from "@/lib/utils";
import { CHAT_TRIGGER } from "@/lib/workflows/triggers";
import { ROUTES } from "@/lib/constants";
import type { WorkflowRead } from "@/lib/workflows/types";
import type { Agent } from "@/types/agents";
import { Perm } from "@/types/permissions";

import { SearchInput } from "@/components/ui/list-controls";
import { NativeSelect } from "@/components/ui/native-select";
import { choices, isRunnable, matchesSearch } from "@/lib/explore";
import { quickRank, useQuickAccess } from "@/hooks/use-quick-access";

export { isRunnable };

/**
 * A workflow the chat can hand a message to: one whose live version starts from
 * a chat message - the only trigger the chat's door runs.
 */
export const isChattable = (workflow: WorkflowRead): boolean =>
  workflow.current_version_id !== null &&
  workflow.status !== "archived" &&
  (workflow.live_triggers?.length ? workflow.live_triggers : [workflow.live_trigger]).includes(
    CHAT_TRIGGER,
  );

/**
 * The main phone chat puts the answerer in the title menu. Other chats
 * use the same list beside the composer.
 *
 * An empty or stale selection resolves to the user's explicit default, then
 * the shipped AgenticOS starter, then the first published agent. The starter
 * remains selectable before publication so it can guide first-time setup.
 *
 * A member who may run workflows is offered the published ones as well: a
 * message addressed to one starts a run of it, and its answer - a card with the
 * run's status, then its words - comes back into the same thread.
 *
 * The choice applies from the next message, not retroactively - switching
 * mid-conversation is a supported thing to do, and the transcript records the
 * agent and version per turn, so a thread that changed hands says so rather
 * than relabelling everything above it.
 */
export function AgentPicker({
  header,
}: {
  header?: {
    title: string;
    label: string;
    attention: boolean;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    actions: ReactNode;
  };
} = {}) {
  const [pickerOpen, setPickerOpen] = useComposerOverlay();
  const t = useTranslations("chat.agentPicker");
  const routinesText = useTranslations("triggers");
  // Archived agents included so a conversation that was had with one still
  // resolves its name; `isRunnable` is what decides who can be picked.
  const common = useTranslations("common");
  const { agents, isLoading, isFetching, error, refetch } = useAgents({ includeArchived: true });
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const selectAgent = useAgentSelectionStore((state) => state.select);
  const defaultAgentId = useAgentSelectionStore((state) => state.defaultAgentId);
  const setDefaultAgent = useAgentSelectionStore((state) => state.setDefault);
  const selectedWorkflowId = useAgentSelectionStore((state) => state.selectedWorkflowId);
  const selectWorkflow = useAgentSelectionStore((state) => state.selectWorkflow);
  const { can } = usePermissions();
  const { workflows } = useWorkflows({ enabled: can(Perm.workflowsRun) });

  const options = useRef<HTMLDivElement>(null);
  const runnable = agents.filter(isRunnable);
  const shortcuts = useQuickAccess();
  const discovery = useTranslations("explore");
  const [query, search] = useState("");
  const [department, setDepartment] = useState("");
  const departments = choices(runnable.flatMap((a) => a.my_departments ?? []));
  const visible = runnable
    .filter(
      (a) =>
        matchesSearch(query, a.name, a.description) &&
        (!department || a.my_departments?.includes(department)),
    )
    .sort((a, b) => quickRank(`agent:${a.id}`, shortcuts) - quickRank(`agent:${b.id}`, shortcuts));
  const selected =
    agents.find((agent) => agent.id === selectedAgentId && isRunnable(agent)) ?? null;
  const chattable = workflows.filter(isChattable);
  const searching = Boolean(header && query.trim());
  const hidePhoneSearch = runnable.length + (header ? chattable.length : 0) < 8 && !query;
  const visibleWorkflows = searching
    ? chattable.filter((workflow) => matchesSearch(query, workflow.name, workflow.description))
    : chattable;
  const selectedWorkflow = chattable.find((workflow) => workflow.id === selectedWorkflowId) ?? null;
  const answererName = selectedWorkflow?.name ?? selected?.name;
  const routineAgentId = selectedWorkflow === null ? (selected?.id ?? null) : null;
  const { triggers, error: routineError } = useTriggers(routineAgentId);
  const { watches, error: watchError } = useWatches({ enabled: routineAgentId !== null });
  const routineCount =
    routineAgentId === null
      ? 0
      : (routineError ? 0 : triggers.length) +
        (watchError ? 0 : watches.filter((watch) => watch.agent_id === routineAgentId).length);

  // No selection, or one pointing at an agent that has since been unpublished,
  // resolves to the explicit default, starter, then a published agent. The store is
  // read at send time, so this is also what keeps a frame from going out
  // without an agent.
  useEffect(() => {
    if (isLoading || error || selected !== null) return;
    // Not while the list is being refetched, and that is the whole of this
    // guard. React Query serves the previous answer until the new one lands, so
    // an agent published a second ago is missing from the list this render sees
    // - and falling back then does not fill in an empty choice, it *replaces* a
    // deliberate one. The Builder's "Open in chat" hands over an agent id and
    // navigates; the picker would quietly hand the conversation to somebody
    // else, having been told exactly who was wanted.
    if (isFetching && selectedAgentId !== null) return;
    const fallback =
      runnable.find((agent) => agent.id === defaultAgentId) ??
      runnable.find((agent) => agent.is_starter) ??
      runnable[0];
    if (fallback) selectAgent(fallback.id);
  }, [
    isLoading,
    isFetching,
    error,
    selected,
    selectedAgentId,
    runnable,
    defaultAgentId,
    selectAgent,
  ]);

  // The history filter uses "agent". Older Inbox notifications use the
  // starter's slug in that parameter, so keep those links working.
  const params = useSearchParams();
  const wanted =
    params.get("answerer") ?? (params.get("agent") === "agenticos" ? "agenticos" : null);
  const handedOver = useRef<string | null>(null);
  useEffect(() => {
    if (!wanted || handedOver.current === wanted) return;
    // "agenticos" names the shipped starter, whatever its slug became.
    const named =
      runnable.find((agent) => agent.id === wanted || agent.slug === wanted) ??
      (wanted === "agenticos" ? runnable.find((agent) => agent.is_starter) : undefined);
    if (!named) return;
    handedOver.current = wanted;
    selectAgent(named.id);
  }, [wanted, runnable, selectAgent]);

  function changeOpen(next: boolean) {
    if (header) header.onOpenChange(next);
    else setPickerOpen(next);
    if (!next) {
      search("");
      setDepartment("");
    }
  }

  const avatar =
    isLoading && !selected && !selectedWorkflow ? (
      <Skeleton data-testid="agent-picker-loading-icon" className="size-6 shrink-0 rounded-full" />
    ) : selectedWorkflow ? (
      <WorkflowMark />
    ) : selected ? (
      <AgentAvatar
        agentId={selected.id}
        slug={selected.slug}
        hasAvatar={selected.has_avatar}
        colorSlot={selected.avatar_color}
        size="sm"
      />
    ) : (
      <span className="bg-foreground/8 flex h-6 w-6 items-center justify-center rounded-full">
        <Bot className="h-3 w-3" />
      </span>
    );
  const filters = (
    <div
      className={cn(
        "space-y-1.5 p-1.5",
        hidePhoneSearch && !departments.length && !department && "max-md:hidden",
      )}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown" && event.target instanceof HTMLInputElement) {
          event.preventDefault();
          options.current?.querySelector<HTMLButtonElement>('[role="radio"]')?.focus();
        }
      }}
    >
      <SearchInput
        className={cn("w-full sm:w-full", hidePhoneSearch && "max-md:hidden")}
        placeholder={header && chattable.length ? common("search") : discovery("searchAgents")}
        value={query}
        onChange={search}
      />
      {(departments.length > 0 || department) && (
        <NativeSelect
          className="h-(--field-height) w-full"
          aria-label={discovery("department")}
          value={department}
          onChange={(event) => setDepartment(event.target.value)}
        >
          <option value="">{discovery("department")}</option>
          {departments.map((d) => (
            <option key={d}>{d}</option>
          ))}
        </NativeSelect>
      )}
      {!visible.length && (searching ? !visibleWorkflows.length : runnable.length > 0) && (
        <p role="status" className="text-muted-foreground px-2 py-1 text-sm">
          {discovery("empty")}
        </p>
      )}
    </div>
  );
  const list = (header?.open ?? pickerOpen) && (
    <>
      <div
        ref={options}
        onKeyDown={(event) => {
          if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
          const buttons = Array.from(
            event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]'),
          );
          if (!buttons.length) return;
          event.preventDefault();
          const current = buttons.findIndex((button) => button === document.activeElement);
          const next =
            event.key === "Home"
              ? 0
              : event.key === "End"
                ? buttons.length - 1
                : current < 0
                  ? event.key === "ArrowUp"
                    ? buttons.length - 1
                    : 0
                  : (current + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) %
                    buttons.length;
          buttons[next]?.focus();
        }}
        className={cn(
          "scrollbar-thin",
          !searching &&
            "max-h-[min(60vh,26rem)] overflow-y-auto max-md:max-h-[min(36dvh,16.75rem)]",
        )}
      >
        <div
          role="radiogroup"
          tabIndex={-1}
          aria-label={t("label")}
          className="space-y-px outline-none"
        >
          {visible.map((agent) => (
            <AgentOption
              key={agent.id}
              agent={agent}
              selected={selectedWorkflow === null && selectedAgentId === agent.id}
              isDefault={defaultAgentId === agent.id}
              onSelect={() => {
                shortcuts.visit(`agent:${agent.id}`);
                selectAgent(agent.id);
                if (header) changeOpen(false);
              }}
              onToggleDefault={() => setDefaultAgent(defaultAgentId === agent.id ? null : agent.id)}
            />
          ))}
        </div>

        {visibleWorkflows.length > 0 && (
          <>
            <p className="text-muted-foreground border-foreground/8 mt-1 border-t px-2 pt-2 pb-1 text-[11px]">
              {t("workflows")}
            </p>
            <div role="radiogroup" aria-label={t("workflows")} className="space-y-px">
              {visibleWorkflows.map((workflow) => (
                <WorkflowOption
                  key={workflow.id}
                  workflow={workflow}
                  selected={selectedWorkflow?.id === workflow.id}
                  onSelect={() => {
                    selectWorkflow(workflow.id);
                    if (header) changeOpen(false);
                  }}
                />
              ))}
            </div>
          </>
        )}
      </div>

      {!searching && routineCount > 0 && routineAgentId !== null && (
        <Link
          href={`${ROUTES.ROUTINES}?agent=${encodeURIComponent(routineAgentId)}`}
          className="text-muted-foreground hover:bg-foreground/5 hover:text-foreground mt-1 flex min-h-11 items-center gap-2 rounded-md border-t px-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          <CalendarClock className="size-4 shrink-0" aria-hidden />
          {routinesText("routineCount", { count: routineCount })}
        </Link>
      )}

      {error ? (
        <div className="text-muted-foreground flex items-center justify-between gap-2 px-2 py-2 text-xs">
          <span role="status">{t("loadFailed")}</span>
          <button
            type="button"
            className="text-foreground hover:bg-foreground/5 shrink-0 rounded-md px-2 py-1"
            disabled={isFetching}
            onClick={() => void refetch()}
          >
            {isFetching ? t("loading") : common("retry")}
          </button>
        </div>
      ) : (isLoading || isFetching) && runnable.length === 0 ? (
        <p className="text-muted-foreground px-2 py-3 text-xs">{t("loading")}</p>
      ) : (
        runnable.length === 0 && (
          <p className="text-muted-foreground px-2 py-3 text-xs leading-relaxed">
            {t("nonePublished")}
          </p>
        )
      )}
    </>
  );

  if (header) {
    const name = answererName ?? (isLoading ? t("loading") : t("noneSelected"));
    return (
      <>
        <button
          type="button"
          data-chat-settings
          data-chat-settings-trigger
          data-tour="chat-agent-picker"
          aria-haspopup="dialog"
          aria-expanded={header.open}
          aria-label={[name, header.label].join(" · ")}
          onClick={() => changeOpen(true)}
          className="focus-visible:ring-ring active:bg-accent pointer-events-auto relative flex h-11 max-w-full min-w-0 items-center gap-1.5 rounded-full px-2 text-start outline-none focus-visible:ring-2"
        >
          {avatar}
          <span className="truncate text-base leading-tight font-semibold">{name}</span>
          <ChevronDown className="text-muted-foreground size-4 shrink-0" aria-hidden />
          {header.attention && (
            <span
              aria-hidden
              data-testid="usage-attention"
              className="bg-warning absolute end-0 top-1 size-1.5 rounded-full"
            />
          )}
        </button>
        <Sheet open={header.open} onOpenChange={changeOpen}>
          <SheetContent
            side="bottom"
            focusContent
            className="bg-background overflow-hidden rounded-t-3xl"
          >
            <div data-chat-settings-panel className="contents">
              <ActionSheetHeader
                title={header.title}
                closeLabel={common("close")}
                onClose={() => changeOpen(false)}
              />
              <div className="min-h-0 overflow-y-auto overscroll-contain px-3 pb-3">
                <div className="bg-card sticky top-0 z-10">{filters}</div>
                {list}
                <div className="mt-3" hidden={searching}>
                  {header.actions}
                </div>
              </div>
            </div>
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <Popover open={pickerOpen} onOpenChange={changeOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-tour="chat-agent-picker"
          aria-label={
            isLoading && !selected && !selectedWorkflow
              ? t("loading")
              : t("current", { name: answererName ?? t("noneSelected") })
          }
          aria-busy={isLoading && !selected && !selectedWorkflow}
          aria-description={
            routineCount > 0 ? routinesText("routineCount", { count: routineCount }) : undefined
          }
          disabled={isLoading && !selected && !selectedWorkflow}
          // `min-w-0` so the name inside can actually give way: the trigger is
          // in a row that runs out of room at 390px, and `max-w-[160px]` on the
          // name is a cap rather than permission to shrink.
          className="group/agent bg-foreground/[0.06] hover:bg-foreground/[0.1] data-[state=open]:bg-foreground/[0.12] text-foreground focus-visible:ring-ring touch-hit touch:min-h-10 inline-flex min-w-0 touch-manipulation items-center gap-1.5 rounded-lg py-1 pr-2 pl-1 transition-colors outline-none focus-visible:ring-2"
        >
          {avatar}
          <span className="max-w-[160px] truncate text-sm font-medium">
            {isLoading && !selected && !selectedWorkflow ? (
              <Skeleton data-testid="agent-picker-loading-name" className="h-3.5 w-20 rounded" />
            ) : (
              (answererName ?? t("none"))
            )}
          </span>
          {routineCount > 0 && (
            <CalendarClock className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
          )}
          <ChevronDown
            aria-hidden
            className="text-muted-foreground h-3 w-3 shrink-0 transition-transform group-data-[state=open]/agent:rotate-180 motion-reduce:transition-none"
          />
        </button>
      </PopoverTrigger>

      <PopoverContent
        data-chat-popover
        align="start"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          options.current?.querySelector<HTMLElement>('[role="radiogroup"]')?.focus();
        }}
        side="top"
        sideOffset={8}
        collisionPadding={12}
        className="border-border bg-popover w-[min(300px,calc(100vw-1.5rem))] rounded-xl border p-1.5 shadow-md"
      >
        {filters}
        {list}
      </PopoverContent>
    </Popover>
  );
}

function AgentOption({
  agent,
  selected,
  isDefault,
  onSelect,
  onToggleDefault,
}: {
  agent: Agent;
  selected: boolean;
  isDefault: boolean;
  onSelect: () => void;
  onToggleDefault: () => void;
}) {
  const t = useTranslations("chat.agentPicker");
  // Two buttons that read as one row: a button cannot contain a button, and starring an
  // agent must not also select it - so the *wrapper* carries the fill and the rounding,
  // and the star lives inside it rather than in an orphaned column beside it. What this
  // replaces gave every agent its own bordered card inside an already bordered popover,
  // which is four nested boxes to say "pick one of these".
  return (
    <div
      className={cn(
        "group flex items-center rounded-lg pr-1 transition-colors",
        selected ? "bg-accent" : "hover:bg-accent/60",
      )}
    >
      <button
        type="button"
        role="radio"
        aria-checked={selected}
        onClick={onSelect}
        className="phone-press focus-visible:ring-ring flex min-w-0 flex-1 items-center gap-2.5 rounded-lg px-2 py-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset max-md:min-h-11"
      >
        <AgentAvatar
          agentId={agent.id}
          slug={agent.slug}
          hasAvatar={agent.has_avatar}
          colorSlot={agent.avatar_color}
          size="sm"
        />
        <span className="flex min-w-0 flex-1 items-center gap-1.5">
          <span className="min-w-0 text-[13px] font-medium max-md:text-sm max-md:[overflow-wrap:anywhere] md:truncate">
            {agent.name}
          </span>
          {isDefault && (
            <span className="text-muted-foreground shrink-0 text-xs max-md:sr-only">
              {t("default")}
            </span>
          )}
        </span>
        {selected && (
          <Check className="phone-choice-check text-foreground h-3.5 w-3.5 shrink-0" aria-hidden />
        )}
      </button>
      <button
        type="button"
        aria-pressed={isDefault}
        aria-label={
          isDefault
            ? t("unsetDefault", { name: agent.name })
            : t("setDefault", { name: agent.name })
        }
        title={isDefault ? t("defaultForNewChats") : t("makeDefaultForNewChats")}
        onClick={onToggleDefault}
        className={cn(
          "shrink-0 rounded-md p-1.5 transition-colors max-md:grid max-md:size-11 max-md:place-items-center",
          // Touch users need to see the separate target before tapping it.
          isDefault
            ? "text-foreground"
            : "text-muted-foreground hover:text-foreground opacity-50 group-hover:opacity-100 focus-visible:opacity-100 md:opacity-0",
        )}
      >
        <Star className={cn("h-3.5 w-3.5", isDefault && "fill-current")} />
      </button>
    </div>
  );
}

function WorkflowMark() {
  return (
    <span className="bg-muted text-muted-foreground flex h-6 w-6 items-center justify-center rounded-full">
      <Workflow aria-hidden="true" className="h-3.5 w-3.5" />
    </span>
  );
}

function WorkflowOption({
  workflow,
  selected,
  onSelect,
}: {
  workflow: WorkflowRead;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      className={cn(
        "phone-press flex w-full min-w-0 items-center gap-2.5 rounded-lg px-2 py-1.5 text-left transition-colors max-md:min-h-11",
        selected ? "bg-accent" : "hover:bg-accent/60",
      )}
    >
      <WorkflowMark />
      <span className="min-w-0 flex-1 text-[13px] font-medium max-md:text-sm max-md:[overflow-wrap:anywhere] md:truncate">
        {workflow.name}
      </span>
      {selected && (
        <Check className="phone-choice-check text-foreground h-3.5 w-3.5 shrink-0" aria-hidden />
      )}
    </button>
  );
}
