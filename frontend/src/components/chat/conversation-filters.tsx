"use client";

import { useId } from "react";
import { ChoiceGroup } from "@/components/ui/choice-group";
import { useTranslations } from "next-intl";
import { ChevronDown, Ellipsis, ListFilter, SquareKanban } from "lucide-react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { ROUTES } from "@/lib/constants";

import {
  Button,
  Label,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
} from "@/components/ui";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAgents } from "@/hooks";
import type { ConversationSortDir, ConversationSortKey } from "@/hooks/use-conversations";
import { BOARD_COLUMNS, type BoardColumn } from "@/hooks/use-conversation-board";
import { WorkStatusIcon } from "./work-status";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { ChatListLayout } from "@/stores/chat-sidebar-store";
import { ChatLayoutSettings } from "./chat-layout-settings";

/** The sort control's value: one string, because a `Select` carries one. */
export type ConversationSort = `${ConversationSortKey}:${ConversationSortDir}`;

export const DEFAULT_SORT: ConversationSort = "updated_at:desc";

/** Every ordering the sidebar offers, and the only strings `?sort=` may hold. */
const SORTS: readonly ConversationSort[] = [
  "updated_at:desc",
  "updated_at:asc",
  "created_at:desc",
  "title:asc",
  "title:desc",
];

export function isConversationSort(value: string | null): value is ConversationSort {
  return SORTS.includes(value as ConversationSort);
}

export function splitSort(sort: ConversationSort): {
  sortBy: ConversationSortKey;
  sortDir: ConversationSortDir;
} {
  const [sortBy, sortDir] = sort.split(":") as [ConversationSortKey, ConversationSortDir];
  return { sortBy, sortDir };
}

interface ConversationFiltersProps {
  agentId: string | null;
  onAgentChange: (agentId: string | null) => void;
  sort: ConversationSort;
  sortDisabled?: boolean;
  onSortChange: (sort: ConversationSort) => void;
  /** Leave out conversations an API key's runs opened. */
  hideApi: boolean;
  onHideApiChange: (hide: boolean) => void;
  /** One work status, `none` for chats without one, or null for every chat. */
  workStatus?: BoardColumn | null;
  onWorkStatusChange?: (status: BoardColumn | null) => void;
  /** The active threads or the archive. */
  view: "active" | "archived";
  onViewChange: (view: "active" | "archived") => void;
  /** Favourites, unread and projects as bands, or one list by recency. */
  grouped: boolean;
  /** Absent while there is nobody signed in to keep the choice for. */
  onGroupedChange?: (grouped: boolean) => void;
  sections?: ChatListLayout;
  customized?: boolean;
  onSectionsChange?: (layout: ChatListLayout | null) => void;
  /** Open beside the button rather than under it - from the collapsed rail. */
  beside?: boolean;
  /** Icon trigger in a toolbar, independently of where its panel opens. */
  compact?: boolean;
  /** The phone puts board navigation in the same popover as the list filters. */
  onBoardNavigate?: () => void;
}

/**
 * Everything that narrows the list, behind one button.
 *
 * Every one of them is a request rather than a slice of what is on screen: the
 * sidebar holds the pages fetched so far, so a filter applied here would search
 * thirty threads and report nothing for one from March.
 *
 * One icon, the way the chat products people already use draw it, whose dot
 * says when anything narrows or reorders the list; search opens a window of
 * its own beside it. It used to be six controls stacked over the threads - an agent picker,
 * a sort, an API switch, an active/archived toggle and a count - which pushed
 * the conversations themselves a third of the way down the column.
 *
 * Archived agents are included in the picker on purpose - a thread answered by
 * an agent that has since been retired is exactly the one somebody comes here
 * looking for. The list is the same query the chat's own agent picker runs, so
 * this costs no extra request, and it is already narrowed to the agents the
 * caller may see.
 */
export function ConversationFilters({
  agentId,
  onAgentChange,
  sort,
  sortDisabled = false,
  onSortChange,
  hideApi,
  onHideApiChange,
  workStatus = null,
  onWorkStatusChange,
  view,
  onViewChange,
  grouped,
  onGroupedChange,
  sections,
  customized = false,
  onSectionsChange,
  beside = false,
  compact = false,
  onBoardNavigate,
}: ConversationFiltersProps) {
  const viewLabelId = useId();
  const phone = onBoardNavigate !== undefined;
  const iconOnly = compact || beside || phone;
  const t = useTranslations("chat.sidebar");
  const label = t(phone ? "listOptions" : "filters");
  const TriggerIcon = phone ? Ellipsis : ListFilter;
  const { agents } = useAgents({ includeArchived: true });
  const tStatus = useTranslations("chat.workStatus");
  const narrowed =
    agentId !== null ||
    workStatus !== null ||
    !hideApi ||
    sort !== DEFAULT_SORT ||
    view === "archived" ||
    customized ||
    !grouped;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-label={label}
          title={phone ? undefined : label}
          className={cn(
            iconOnly
              ? "touch:size-11 relative size-8 shrink-0 p-0"
              : "text-muted-foreground hover:text-foreground h-8 w-full justify-start gap-2 rounded-lg text-xs",
            phone && "text-muted-foreground data-[state=open]:bg-accent size-11 [&_svg]:size-5",
          )}
        >
          <TriggerIcon className="size-3.5" aria-hidden />
          {!iconOnly && <span className="min-w-0 flex-1 truncate text-left">{t("filters")}</span>}
          {/* In the icon's corner, as the ⋯ carries its own: beside it, the dot
              sat between two buttons and belonged to neither. */}
          {narrowed && (
            <span
              aria-hidden
              data-testid="filters-narrowed"
              className={cn(
                "bg-foreground size-1.5 shrink-0 rounded-full",
                iconOnly && "absolute top-1.5 right-1.5",
              )}
            />
          )}
          {!iconOnly && <ChevronDown className="text-muted-foreground size-3.5" aria-hidden />}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        side={beside ? "right" : "bottom"}
        align={phone ? "end" : "start"}
        sideOffset={8}
        collisionPadding={12}
        aria-label={label}
        className="w-[22rem] max-w-[calc(100vw-1.5rem)] space-y-2 p-4"
      >
        {phone && (
          <Button asChild variant="ghost" className="min-h-11 w-full justify-start gap-2 px-2">
            <Link href={ROUTES.CHAT_BOARD} onNavigate={onBoardNavigate}>
              <SquareKanban className="text-muted-foreground" aria-hidden />
              {t("board")}
            </Link>
          </Button>
        )}
        <Tabs defaultValue="filters">
          {sections && onSectionsChange && (
            <TabsList aria-label={label} className="mb-4">
              <TabsTrigger className="flex-1" value="filters">
                {t("customize.filters")}
              </TabsTrigger>
              <TabsTrigger className="flex-1" value="layout">
                {t("customize.layout")}
              </TabsTrigger>
            </TabsList>
          )}
          <TabsContent value="filters" className="mt-0 space-y-4">
            <span id={viewLabelId} className="sr-only">
              {t("show")}
            </span>
            <ChoiceGroup
              compact
              labelledBy={viewLabelId}
              value={view}
              options={(["active", "archived"] as const).map((value) => ({
                value,
                label: t(value),
              }))}
              onChange={onViewChange}
            />
            <div className="space-y-1.5">
              {/* "Answered in", not "belongs to". The picker can be changed
                mid-thread, so a thread can match two agents - which is why the
                hint says what the filter means rather than leaving a reader to
                infer ownership from a name. */}
              <Label htmlFor="conversation-agent" className="text-muted-foreground text-xs">
                {t("agentFilterLabel")}
              </Label>
              <Select
                value={agentId ?? "all"}
                onValueChange={(value) => onAgentChange(value === "all" ? null : value)}
              >
                <SelectTrigger
                  className="w-full"
                  id="conversation-agent"
                  aria-label={t("agentFilterLabel")}
                >
                  <SelectValue placeholder={t("allAgents")} />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">{t("allAgents")}</SelectItem>
                  {agents.map((agent) => (
                    <SelectItem key={agent.id} value={agent.id}>
                      <span className="flex items-center gap-2">
                        <AgentAvatar
                          agentId={agent.id}
                          slug={agent.slug}
                          hasAvatar={agent.has_avatar}
                          colorSlot={agent.avatar_color}
                          size="sm"
                        />
                        <span className="truncate">{agent.name}</span>
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {agentId !== null && (
                <p className="text-muted-foreground text-xs">{t("agentFilterHint")}</p>
              )}
            </div>
            {onWorkStatusChange && (
              <div className="space-y-1.5">
                <Label htmlFor="conversation-status" className="text-muted-foreground text-xs">
                  {tStatus("label")}
                </Label>
                <Select
                  value={workStatus ?? "all"}
                  onValueChange={(value) =>
                    onWorkStatusChange(value === "all" ? null : (value as BoardColumn))
                  }
                >
                  <SelectTrigger
                    className="w-full"
                    id="conversation-status"
                    aria-label={tStatus("label")}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">{tStatus("all")}</SelectItem>
                    {BOARD_COLUMNS.map((column) => (
                      <SelectItem key={column} value={column}>
                        <span className="flex items-center gap-2">
                          <WorkStatusIcon status={column === "none" ? null : column} />
                          {tStatus(column)}
                        </span>
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="conversation-sort" className="text-muted-foreground text-xs">
                {t("sortLabel")}
              </Label>
              <Select
                value={sort}
                disabled={sortDisabled}
                onValueChange={(value) => onSortChange(value as ConversationSort)}
              >
                <SelectTrigger
                  className="w-full"
                  id="conversation-sort"
                  aria-label={t("sortLabel")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="updated_at:desc">{t("sortRecent")}</SelectItem>
                  <SelectItem value="updated_at:asc">{t("sortLeastRecent")}</SelectItem>
                  <SelectItem value="created_at:desc">{t("sortNewest")}</SelectItem>
                  <SelectItem value="title:asc">{t("sortTitleAsc")}</SelectItem>
                  <SelectItem value="title:desc">{t("sortTitleDesc")}</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-3 border-t pt-3 text-[13px]">
              {/* How the list is laid out, beside what narrows it: a header icon of
              its own made five controls over one column of titles. */}
              <label className="flex items-center justify-between gap-4">
                {t("groupedView")}
                <Switch
                  checked={grouped}
                  disabled={onGroupedChange === undefined}
                  onCheckedChange={(next) => onGroupedChange?.(next)}
                  aria-label={t("groupedView")}
                />
              </label>
              {/* A script's threads beside a person's: shown, labelled, and one
              switch from out of the way (#2122). */}
              <label className="flex items-center justify-between gap-4">
                {t("apiFilterLabel")}
                <Switch
                  checked={hideApi}
                  onCheckedChange={onHideApiChange}
                  aria-label={t("hideApi")}
                />
              </label>
            </div>
          </TabsContent>
          {sections && onSectionsChange && (
            <TabsContent value="layout">
              <ChatLayoutSettings
                layout={sections}
                onChange={onSectionsChange}
                customized={customized}
                grouped={grouped}
                byActivity={sort === DEFAULT_SORT}
              />
            </TabsContent>
          )}
        </Tabs>
      </PopoverContent>
    </Popover>
  );
}
