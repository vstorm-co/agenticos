"use client";

import {
  AudioLines,
  Bot,
  CircleDot,
  Cpu,
  FlaskConical,
  History,
  Inbox,
  RadioTower,
  Shapes,
  ThumbsUp,
  UserRound,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { RUN_LABEL } from "@/components/agents/status-badge";
import { GroupFilter } from "@/components/groups/group-filter";
import { displayName } from "@/components/orgs/member-identity";
import { SurfaceIcon, surfaceLabel } from "@/components/runs/surface-icon";
import {
  EntityAvatar,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { useAgents, useAllAgentVersions, useMembers, usePermissions, useUsageStats } from "@/hooks";
import { useAgentCard } from "@/hooks/use-agent-card";
import type { Period } from "@/lib/dashboard/period";
import {
  chosenGroup,
  DEFAULT_RUN_FILTERS,
  typeOperation,
  type RunFilters,
} from "@/lib/runs/filter-params";
import { ragOperations } from "@/types/rag-activity";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";
import type { RunStatus } from "@/types/runs";

/** What the status filter offers, in the order the badge vocabulary lists them. */
const STATUSES = Object.keys(RUN_LABEL) as RunStatus[];

/** The names runs go by on the backend - every one something assigns, none invented. */
export const SURFACES = [
  "web",
  "embed",
  "api",
  "slack",
  "telegram",
  "mattermost",
  "a2a",
  "teams",
  "sms",
  "email",
  "imessage",

  "discord",
  "matrix",
  "whatsapp",
  "feishu",
  "google_chat",
  "zalo",
  "schedule",
  "eval",
  "workflow",
  "follow_ups",
  "watch_check",
  "channel_reply",
  "table",
] as const;

/** What an older link's `?surface=proactive` holds, each of which has a name of its own. */
const PROACTIVE_WORK = ["watch_check", "channel_reply", "platform_work"];

// The shape and its defaults live in `lib/runs/filter-params.ts`, with the two
// directions of the URL round-trip - a narrowing that travels in a link cannot
// have its vocabulary defined inside the component that happens to draw it.
// Re-exported so the bar is still the one import a caller needs.
export { DEFAULT_RUN_FILTERS, type RunFilters };

/**
 * The run history's filter row - every narrowing the backend answers, as one
 * strip of selects.
 *
 * Each select is a server-side narrowing over the whole windowed history,
 * never a client-side pass over one page - the failed Slack run of the month
 * is not in whichever fifty rows a feed returned.
 *
 * The agent select needs `agents:view`; version options additionally need
 * configuration access on the selected agent. Unauthorized controls stay
 * hidden rather than becoming a menu whose request 403s. They live in subcomponents because a hook cannot sit
 * behind an `if`, and their queries must not fire for a caller the answer
 * would refuse. The person select's options are the member list, which any
 * member may read.
 */
export function RunFilterBar({
  filters,
  period,
  onChange,
  agentId,
  onAgentChange,
}: {
  filters: RunFilters;
  /** The window - the model facet offers the labels it actually holds. */
  period: Period;
  onChange: (filters: RunFilters) => void;
  agentId: string | null;
  onAgentChange: (agentId: string | null) => void;
}) {
  const t = useTranslations("pages.runs");
  const tAgents = useTranslations("agents");
  const locale = useLocale();
  const { can } = usePermissions();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  // Every other filter describes a run, so choosing one leaves a kind of model call.
  const set = (patch: Partial<RunFilters>) =>
    onChange({ ...filters, type: typeOperation(filters.type) ? "all" : filters.type, ...patch });
  const setType = (type: RunFilters["type"]) => {
    if (!typeOperation(type)) return onChange({ ...filters, type });
    if (agentId !== null) onAgentChange(null);
    onChange({ ...DEFAULT_RUN_FILTERS, type });
  };
  const groupId = chosenGroup(filters);

  return (
    <>
      <Select value={filters.type} onValueChange={(value) => setType(value as RunFilters["type"])}>
        <SelectTrigger icon={Shapes} aria-label={t("typeFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("anyType")}</SelectItem>
          <SelectItem value="runs">{t("rag.agentRuns")}</SelectItem>
          {ragOperations.map((operation) => (
            <SelectItem key={operation} value={operation}>
              {t(`rag.${operation}`)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select
        value={filters.status}
        onValueChange={(value) => set({ status: value as RunFilters["status"] })}
      >
        <SelectTrigger icon={CircleDot} aria-label={t("statusFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("anyStatus")}</SelectItem>
          <SelectItem value="problems">{t("problemsOnly")}</SelectItem>
          <SelectItem value="attention">{t("problemsAndPartial")}</SelectItem>
          <SelectItem value="whole">{t("wholeOnly")}</SelectItem>
          <SelectItem value="partial">{t("partialOnly")}</SelectItem>
          {STATUSES.map((entry) => (
            <SelectItem key={entry} value={entry}>
              {tAgents(RUN_LABEL[entry])}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select value={filters.surface} onValueChange={(value) => set({ surface: value })}>
        <SelectTrigger icon={RadioTower} aria-label={t("surfaceFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("anySurface")}</SelectItem>
          {SURFACES.map((entry) => (
            <SelectItem key={entry} value={entry}>
              <span className="flex items-center gap-2">
                <SurfaceIcon surface={entry} />
                {surfaceLabel(entry, t)}
              </span>
            </SelectItem>
          ))}
          {filters.surface === "proactive" && (
            <SelectItem value="proactive">
              {new Intl.ListFormat(locale, { type: "unit" }).format(
                PROACTIVE_WORK.map((name) => surfaceLabel(name, t)),
              )}
            </SelectItem>
          )}
        </SelectContent>
      </Select>
      <Select
        value={filters.source}
        onValueChange={(value) => set({ source: value as RunFilters["source"], work: "all" })}
      >
        <SelectTrigger icon={Inbox} aria-label={t("sourceFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("anySource")}</SelectItem>
          <SelectItem value="conversation">{t("sourceConversations")}</SelectItem>
          <SelectItem value="person">{t("sourcePerson")}</SelectItem>
          <SelectItem value="evaluation">{t("sourceEvaluation")}</SelectItem>
          <SelectItem value="system">{t("sourceSystem")}</SelectItem>
          <SelectItem value="platform_work">{t("platformWork")}</SelectItem>
        </SelectContent>
      </Select>
      <Select
        value={filters.modality}
        onValueChange={(value) => set({ modality: value as RunFilters["modality"] })}
      >
        <SelectTrigger icon={AudioLines} aria-label={t("modalityFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("anyModality")}</SelectItem>
          <SelectItem value="text">{t("modalityText")}</SelectItem>
          <SelectItem value="voice">{t("modalityVoiceCalls")}</SelectItem>
        </SelectContent>
      </Select>
      {/* Both directions, not only down: "what did people like" is how a good
          version is told from a lucky one, and the backend has answered
          rated=up all along. */}
      <Select
        value={filters.rated}
        onValueChange={(value) => set({ rated: value as RunFilters["rated"] })}
      >
        <SelectTrigger icon={ThumbsUp} aria-label={t("ratingFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("anyRating")}</SelectItem>
          <SelectItem value="up">{t("ratedUp")}</SelectItem>
          <SelectItem value="down">{t("ratedDown")}</SelectItem>
        </SelectContent>
      </Select>
      {/* Somebody trying an agent in the Builder is not somebody using it
          (#2074): counted and budgeted all the same, and told apart here. */}
      <Select
        value={filters.test}
        onValueChange={(value) => set({ test: value as RunFilters["test"] })}
      >
        <SelectTrigger icon={FlaskConical} aria-label={t("testFilter")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{t("testRunsIncluded")}</SelectItem>
          <SelectItem value="hide">{t("testRunsHidden")}</SelectItem>
          <SelectItem value="only">{t("testRunsOnly")}</SelectItem>
        </SelectContent>
      </Select>
      <ModelSelect
        period={period}
        groupId={groupId}
        model={filters.model}
        onModelChange={(model) => set({ model })}
      />
      {can(Perm.agentsView) && <AgentSelect agentId={agentId} onAgentChange={onAgentChange} />}
      {activeOrgId !== null && (
        <PersonSelect
          orgId={activeOrgId}
          userId={filters.userId}
          onUserChange={(userId) => set({ userId })}
        />
      )}
      <GroupFilter
        value={groupId ?? null}
        onChange={(next) => set({ groupId: next ?? DEFAULT_RUN_FILTERS.groupId })}
      />
      {agentId !== null && can(Perm.agentsView) && (
        <VersionSelect
          agentId={agentId}
          versionId={filters.versionId}
          onVersionChange={(versionId) => set({ versionId })}
        />
      )}
    </>
  );
}

/**
 * Which model answered, offered as the labels this window actually recorded.
 *
 * Not the model catalog: a run stores the label it ran with, and a profile that
 * has since been renamed or deleted still has runs behind it. The vocabulary
 * therefore comes from the same `by_model` block the dashboard's card counts,
 * which is what makes "the runs behind this bar" the same set on both screens.
 * A window with one model needs no select at all.
 */
function ModelSelect({
  period,
  groupId,
  model,
  onModelChange,
}: {
  period: Period;
  groupId: string | undefined;
  model: string;
  onModelChange: (model: string) => void;
}) {
  const t = useTranslations("pages.runs");
  const { usage } = useUsageStats({ from: period.from, to: period.to }, { filter: { groupId } });
  const recorded = (usage?.by_model ?? [])
    .map((row) => row.model_label)
    .filter((label): label is string => label !== null);
  // One model reached through two providers is two rows of one name.
  const labels = [...new Set(recorded)];
  // Whatever a link narrowed to, even if the window holds no runs of it - the
  // control has to be able to say what it is showing, and to clear it.
  const options = labels.includes(model) || model === "all" ? labels : [...labels, model];
  if (options.length < 2 && model === "all") return null;

  return (
    <Select value={model} onValueChange={onModelChange}>
      <SelectTrigger icon={Cpu} aria-label={t("modelFilter")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{t("anyModel")}</SelectItem>
        {options.map((label) => (
          <SelectItem key={label} value={label}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function AgentSelect({
  agentId,
  onAgentChange,
}: {
  agentId: string | null;
  onAgentChange: (agentId: string | null) => void;
}) {
  const t = useTranslations("pages.runs");
  const { agents } = useAgents();

  return (
    <Select
      value={agentId ?? "all"}
      onValueChange={(value) => onAgentChange(value === "all" ? null : value)}
    >
      <SelectTrigger icon={Bot} aria-label={t("agentFilter")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{t("anyAgent")}</SelectItem>
        {/* The face beside the name, the same presentation every list of
            agents draws - initials when nobody uploaded a picture. */}
        {agents.map((agent) => (
          <SelectItem key={agent.id} value={agent.id}>
            <span className="flex items-center gap-2">
              {/* Decorative beside the name it initials - in the accessible
                  name the option would read "SA Support agent". */}
              <span aria-hidden>
                <AgentAvatar
                  agentId={agent.id}
                  slug={agent.slug}
                  hasAvatar={agent.has_avatar ?? false}
                  colorSlot={agent.avatar_color}
                  size="sm"
                  className="h-5 w-5"
                />
              </span>
              {agent.name}
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function PersonSelect({
  orgId,
  userId,
  onUserChange,
}: {
  orgId: string;
  userId: string;
  onUserChange: (userId: string) => void;
}) {
  const t = useTranslations("pages.runs");
  const { members } = useMembers(orgId);

  return (
    <Select value={userId} onValueChange={onUserChange}>
      <SelectTrigger icon={UserRound} aria-label={t("personFilter")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{t("anyPerson")}</SelectItem>
        {/* The application's one way of drawing a person - a face, initials
            when nobody uploaded one, the name over the address (see
            MemberIdentity, compacted to a menu row). */}
        {members.map((member) => (
          <SelectItem key={member.user_id} value={member.user_id}>
            <span className="flex items-center gap-2">
              <EntityAvatar
                seed={member.user_id}
                name={member.full_name || member.email}
                imageSrc={`/api/users/avatar/${member.user_id}`}
                hasImage={!!member.avatar_url}
                className="h-5 w-5 shrink-0 text-[9px]"
                ariaHidden
              />
              {displayName(member)}
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function VersionSelect({
  agentId,
  versionId,
  onVersionChange,
}: {
  agentId: string;
  versionId: string;
  onVersionChange: (versionId: string) => void;
}) {
  const t = useTranslations("pages.runs");
  const { data: agent } = useAgentCard(agentId);
  const canViewConfiguration = agent?.can_view_configuration === true;
  const { versions } = useAllAgentVersions(canViewConfiguration ? agentId : null);
  if (!canViewConfiguration) return null;

  return (
    <Select value={versionId} onValueChange={onVersionChange}>
      <SelectTrigger icon={History} aria-label={t("versionFilter")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{t("anyVersion")}</SelectItem>
        {versions.map((version) => (
          <SelectItem key={version.id} value={version.id} className="tabular-nums">
            v{version.version}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
