"use client";

import { useLocalClock } from "@/hooks/use-local-clock";

import {
  CalendarClock,
  Calculator,
  Compass,
  FileSearch,
  FileText,
  Globe,
  ListChecks,
  Mail,
  MapPinned,
  Plane,
  Sparkles,
} from "lucide-react";
import { TableIcon as Table2 } from "@/components/icons/product-icons";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { STARTER_ICONS } from "@/lib/starter-icons";
import { Skeleton } from "@/components/ui/skeleton";
import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAgents, useAuth } from "@/hooks";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useStart } from "@/hooks/use-start";
import { usePersonalStarterQuery, useSuggestions } from "@/hooks/use-suggestions";
import { VISUALS_ID } from "@/lib/agent-spec";
import { useAgentSelectionStore } from "@/stores";
import type { Agent } from "@/types/agents";

import { ModelSource } from "@/components/model-source/model-source";
import { useModelProviders } from "@/hooks/use-model-providers";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { usableForAgents } from "@/lib/model-profiles";
import { FIRST_TASKS } from "@/lib/onboarding/first-run";
import { ChatSetupList } from "./chat-setup-list";
import { useConnectsModel } from "./model-setup-card";
import { useChatModelConnected } from "./waiting-command";
import { ChatWelcome, WelcomeIcon, type WelcomeSuggestion } from "./chat-welcome";

/** The starter agent also offers personalized opening messages. */
const STARTER_SLUG = "agenticos";
export function greetingKey(
  hour: number,
): "greetingNight" | "greetingMorning" | "greetingAfternoon" | "greetingEvening" {
  if (hour < 6) return "greetingNight";
  if (hour < 12) return "greetingMorning";
  if (hour < 18) return "greetingAfternoon";
  return "greetingEvening";
}

/**
 * The four openers for an agent that names none of its own, in order. Their
 * words live in the catalog under `empty.<id>*`. Two of them show what an agent
 * here does beyond answering - say what it can, and run on a schedule (#2301).
 */
const PROMPTS = [
  { icon: Compass, id: "capabilities" },
  { icon: FileSearch, id: "docs" },
  { icon: CalendarClock, id: "routine" },
  { icon: Mail, id: "email" },
] as const;

/**
 * The openers for an agent that can draw (#2302): one per kind of answer it can
 * give beyond text - explain, compare, make a tool, follow a trip - so the first
 * thing a person sees is what the agent can do. Words under `empty.visual<Id>*`.
 */
const VISUAL_PROMPTS = [
  { icon: Plane, id: "visualExplain" },
  { icon: Table2, id: "visualCompare" },
  { icon: Calculator, id: "visualTool" },
  { icon: MapPinned, id: "visualMap" },
] as const;

export function useDefaultChatSuggestions(draws: boolean): WelcomeSuggestion[] {
  const t = useTranslations("chat.empty");
  return (draws ? VISUAL_PROMPTS : PROMPTS).map((p) => ({
    key: p.id,
    icon: p.icon,
    title: t(`${p.id}Title`),
    prompt: t(`${p.id}Prompt`),
  }));
}

const FIRST_TASK_ICONS = { compare: FileText, research: Globe, plan: ListChecks } as const;

/**
 * What a new chat offers until the person has had a first answer: work rather than
 * a tour of the product. The two offers to compare are in the message itself.
 */
function useFirstTasks(): WelcomeSuggestion[] {
  const t = useTranslations("start.first.task");
  return FIRST_TASKS.map((task) => ({
    key: task,
    icon: FIRST_TASK_ICONS[task],
    title: t(`${task}.title`),
    prompt:
      task === "compare"
        ? [t("compare.prompt"), t("compare.offers.a"), t("compare.offers.b")].join("\n\n")
        : t(`${task}.prompt`),
    description: t(`${task}.hint`),
  }));
}

interface ChatEmptyStateProps {
  onPick: (prompt: string) => void;
  suggestionsSlot?: HTMLElement | null;
  showSuggestions?: boolean;
  showGreeting?: boolean;
  showDiscoveryHints?: boolean;
  /** Draw the starters as a skeleton - whether to show them is not known yet. */
  startersPending?: boolean;
}

export function ChatEmptyState({
  onPick,
  suggestionsSlot,
  showSuggestions = true,
  showGreeting = true,
  showDiscoveryHints = true,
  startersPending = false,
}: ChatEmptyStateProps) {
  // Whoever will answer, so the page opens on them rather than on a generic
  // sparkle and a line about streaming and tool calls. The list is the one the
  // picker already holds.
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const { agents, isLoading } = useAgents({ includeArchived: true });
  const agent = agents.find((candidate) => candidate.id === selectedAgentId);
  // The agent's own first messages, as its published version names them, in
  // the words its author wrote. The starter agent has none and offers the
  // person's own instead, written for them overnight in this organization
  // (#2301) - read only here, so no other agent's empty chat asks for them.
  const own = agent?.starters ?? [];
  const showStarters = agent?.show_starters !== false;
  const usePersonal = showStarters && agent?.slug === STARTER_SLUG && !own.length;
  const personal = usePersonalStarterQuery(usePersonal);
  const resolvingAgent =
    isLoading || (!agent && agents.some((candidate) => candidate.status === "published"));
  const waiting = resolvingAgent || (usePersonal && personal.isPending);
  const welcome = (
    <Welcome
      agent={agent}
      starters={own.length ? own : agent?.slug === STARTER_SLUG ? (personal.data ?? []) : []}
      loading={waiting || startersPending}
      suggestionsSlot={showStarters ? suggestionsSlot : null}
      // Somebody who cannot connect a model still opens the chat as the chat:
      // whatever is sent brings the agent's setup reply, saying whom to ask.
      showSuggestions={showSuggestions}
      showGreeting={showGreeting}
      showDiscoveryHints={showDiscoveryHints}
      onPick={onPick}
    />
  );
  return agent?.is_starter === true && agent.setup_required === true && !waiting ? (
    <WithoutModel agent={agent}>{welcome}</WithoutModel>
  ) : (
    welcome
  );
}

/**
 * AgenticOS before it has a model, for somebody who can connect one: that question
 * comes before the first message. Anybody else gets `children`, the usual welcome.
 */
function WithoutModel({ agent, children }: { agent: Agent; children: ReactNode }) {
  const t = useTranslations("chat.modelSetup");
  const { user } = useAuth();
  const connects = useConnectsModel();
  const { modelProfileId } = useSavedChatControls();
  const { profiles, profilesStatus } = useModelProviders({ silentCreate: true });
  const connected = useChatModelConnected();
  // A saved choice whose profile is gone, or lost its key, answers nothing.
  const chosen = profiles.some(
    (profile) => profile.id === modelProfileId && usableForAgents(profile),
  );
  if (connects !== true || profilesStatus !== "loaded" || chosen) return children;
  const name = user?.full_name?.trim().split(/\s+/)[0];
  return (
    <ChatWelcome
      before={
        <ModelSource
          className="chat-welcome-setup mt-5"
          onReady={(profile) => void connected(profile)}
        />
      }
      quiet
      mark={<WelcomeFace agent={agent} />}
      title={name ? t("almostReadyNamed", { name }) : t("almostReady")}
      lead={t("almostReadyLead")}
      suggestions={[]}
      onPick={() => {}}
    />
  );
}

function WelcomeFace({ agent }: { agent: Agent }) {
  return (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar}
      colorSlot={agent.avatar_color}
      size="lg"
      alive
    />
  );
}

/** What the row over the composer goes through, counted: decisions and suggestions. */
function useWaitingCount(): number {
  const { suggestions } = useSuggestions();
  const { count } = usePendingApprovals();
  return suggestions.length + count;
}

interface WelcomeProps extends ChatEmptyStateProps {
  agent: Agent | undefined;
  /** First messages to offer, as written - the card is the message, so nothing under it. */
  starters: string[];
  loading?: boolean;
}

function Welcome({
  agent,
  starters,
  loading,
  onPick,
  suggestionsSlot,
  showSuggestions,
  showGreeting,
  showDiscoveryHints,
}: WelcomeProps) {
  const t = useTranslations("chat.empty");
  const th = useTranslations("workspaceHome");
  const { user } = useAuth();
  const hour = useLocalClock()?.getHours() ?? null;
  // A name the person gave, or none: the part of an address before the @ is
  // often not what anybody is called (`j.kowalski`, `office`), so without a
  // name the greeting is the neutral one.
  const firstName = user?.full_name?.trim().split(/\s+/)[0];
  const description = agent?.description?.trim();
  // The published list already carries capabilities; no second request for home hints.
  const draws = agent?.published_capabilities?.includes(VISUALS_ID) === true;
  const isStarter = agent?.slug === STARTER_SLUG;
  const waiting = useWaitingCount();
  const defaults = useDefaultChatSuggestions(draws);
  const firstTasks = useFirstTasks();
  const isNew = useStart().data?.has_result === false;
  // Without first messages, an agent that draws opens on what it can draw (#2302).
  const suggestions: WelcomeSuggestion[] = starters.length
    ? starters.slice(0, 4).map((starter, index) => ({
        key: `starter-${index}`,
        icon: STARTER_ICONS[agent?.starter_icons?.[starter] ?? "message"],
        title: agent?.starter_titles?.[starter]?.trim() || starter,
        prompt: starter,
        description: agent?.starter_titles?.[starter]?.trim() ? starter : "",
      }))
    : isStarter && isNew
      ? firstTasks
      : defaults;

  return (
    <ChatWelcome
      limitMobileSuggestions
      quiet
      showGreeting={showGreeting}
      showLead={!isStarter || showDiscoveryHints}
      showSuggestions={showSuggestions}
      loading={loading}
      suggestionsSlot={suggestionsSlot}
      mark={
        agent ? (
          <WelcomeFace agent={agent} />
        ) : loading ? (
          <Skeleton className="size-14 rounded-full" data-testid="welcome-agent-loading" />
        ) : (
          <WelcomeIcon icon={Sparkles} />
        )
      }
      title={
        hour === null
          ? ""
          : firstName
            ? t(greetingKey(hour), { name: firstName })
            : t("greetingAnonymous")
      }
      note={isStarter && !loading ? <ChatSetupList /> : undefined}
      lead={
        isStarter ? (
          waiting > 0 ? (
            th("waiting", { count: waiting })
          ) : (
            th("lead")
          )
        ) : agent ? (
          <>
            <span className="text-foreground font-medium">{agent.name}</span>
            {description ? ` · ${description}` : ""}
          </>
        ) : (
          t("lead")
        )
      }
      suggestions={suggestions}
      onPick={onPick}
    />
  );
}
