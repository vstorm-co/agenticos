"use client";

import { KeyRound, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import { ConnectorIcon } from "@/components/rag/connector-icon";
import { RESOURCE_ICONS } from "@/components/ui/resource-icon";
import { ProviderIcon } from "@/components/vault/provider-icon";
import { useAgents } from "@/hooks/use-agents";
import { usePermissions } from "@/hooks/use-permissions";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { ResourceIconName } from "@/types/resource-icons";
import { scheduleText } from "@/lib/trigger-format";
import { cn } from "@/lib/utils";
import { cadenceLabel } from "@/lib/watch-cadence";
import { Perm } from "@/types/permissions";
import { TYPE_ICONS, TYPE_TONES, type TypeTone } from "./sections";

/** How many of a knowledge base's connectors its mark stacks. */
const MAX_SOURCES = 3;

/** A mark's size: 22 px beside a line of text, 24 px in a row, 40 px heading a card. */
export type MarkSize = "sm" | "md" | "lg";

const BOX: Record<MarkSize, string> = { sm: "size-[22px]", md: "size-6", lg: "size-10" };
const TILE: Record<MarkSize, string> = {
  sm: "size-[22px] rounded-md",
  md: "size-6 rounded-md",
  lg: "size-10 rounded-[11px]",
};
const GLYPH: Record<MarkSize, string> = { sm: "size-3", md: "size-3.5", lg: "size-5" };
const AGENT: Record<MarkSize, string> = {
  sm: "h-[22px] w-[22px]",
  md: "h-6 w-6",
  lg: "h-10 w-10",
};

/** A tile's tint, written out whole so the stylesheet carries each one. */
const TONE_CLASS: Record<TypeTone, string> = {
  teal: "bg-[color-mix(in_oklab,var(--series-2)_15%,transparent)] text-[var(--series-2)]",
  indigo: "bg-[color-mix(in_oklab,var(--series-1)_15%,transparent)] text-[var(--series-1)]",
  amber: "bg-[color-mix(in_oklab,var(--series-3)_15%,transparent)] text-[var(--series-3)]",
  rose: "bg-[color-mix(in_oklab,var(--series-4)_15%,transparent)] text-[var(--series-4)]",
  violet: "bg-[color-mix(in_oklab,var(--series-5)_15%,transparent)] text-[var(--series-5)]",
};

/** What a row needs to draw its resource: a suggestion and a planned action both carry it. */
export type IdentifiedResource = Pick<
  HousekeepingFinding,
  "resource_type" | "resource_id" | "resource_name" | "identity"
> &
  Partial<Pick<HousekeepingFinding, "parent_id">>;

/**
 * How a suggestion's resource looks where it lives: the mark beside its name, and a
 * short tag after it where the type has one - a routine's schedule, a watch's cadence,
 * a key's prefix. A type without its own picture, or a read without one, takes its
 * type's icon, on a tile tinted with the type's colour at the card's size. A routine
 * at that size also wears the face of the agent it runs as in its corner.
 */
export function useResourceIdentity(
  finding: IdentifiedResource,
  { size = "md" }: { size?: MarkSize } = {},
): {
  mark: ReactNode;
  tag: string | null;
} {
  const tTriggers = useTranslations("triggers");
  const tCadence = useTranslations("watches.cadence");
  const identity = finding.identity ?? {};
  const name = finding.resource_name;
  const fallback = (
    <TypeMark
      icon={TYPE_ICONS[finding.resource_type]}
      size={size}
      tone={size === "lg" ? TYPE_TONES[finding.resource_type] : undefined}
    />
  );
  const paused = identity.active === false ? tTriggers("paused") : null;

  switch (finding.resource_type) {
    case "agent":
      return {
        mark: identity.slug ? (
          <AgentAvatar
            agentId={finding.resource_id}
            slug={identity.slug}
            hasAvatar={identity.has_avatar === true}
            colorSlot={identity.avatar_color ?? undefined}
            size="sm"
            className={AGENT[size]}
          />
        ) : (
          fallback
        ),
        tag: null,
      };
    case "routine":
      return {
        mark:
          size === "lg" && finding.parent_id ? (
            <span className="relative shrink-0">
              {fallback}
              <RunsAs agentId={finding.parent_id} />
            </span>
          ) : (
            fallback
          ),
        tag:
          paused ??
          (identity.schedule_kind
            ? scheduleText(
                {
                  schedule_kind: identity.schedule_kind,
                  interval_seconds: identity.interval_seconds ?? null,
                  cron_expression: identity.cron_expression ?? null,
                  time_zone: identity.time_zone ?? undefined,
                },
                tTriggers,
              )
            : null),
      };
    case "watch":
      return {
        mark: fallback,
        tag:
          paused ??
          (identity.cadence_minutes ? cadenceLabel(identity.cadence_minutes, tCadence) : null),
      };
    case "channel_bot":
      return {
        mark: identity.platform ? (
          <ChannelPlatformIcon platform={identity.platform} className={BOX[size]} />
        ) : (
          fallback
        ),
        tag: null,
      };
    case "model_profile":
      return {
        mark: identity.provider ? (
          <ProviderIcon provider={identity.provider} className={BOX[size]} />
        ) : (
          fallback
        ),
        tag: null,
      };
    case "mcp_connection":
      return {
        mark: (
          <McpServerIcon
            icon={identity.icon}
            name={name}
            url={identity.server_url}
            className={BOX[size]}
          />
        ),
        tag: null,
      };
    case "knowledge_base": {
      const sources = [...new Set(identity.source_types ?? [])].slice(0, MAX_SOURCES);
      return {
        mark:
          sources.length > 0 ? (
            <span className={cn("flex shrink-0", size === "lg" ? "-space-x-3" : "-space-x-1.5")}>
              {sources.map((source) => (
                <ConnectorIcon
                  key={source}
                  type={source}
                  size="sm"
                  className={cn("ring-card ring-2", TILE[size])}
                />
              ))}
            </span>
          ) : (
            fallback
          ),
        tag: null,
      };
    }
    case "workflow":
      return {
        mark:
          identity.icon && Object.hasOwn(RESOURCE_ICONS, identity.icon) ? (
            <TypeMark
              icon={RESOURCE_ICONS[identity.icon as ResourceIconName]}
              size={size}
              tone={size === "lg" ? TYPE_TONES.workflow : undefined}
              own
            />
          ) : (
            fallback
          ),
        tag: null,
      };
    case "api_key":
      return {
        mark: (
          <TypeMark
            icon={KeyRound}
            size={size}
            tone={size === "lg" ? TYPE_TONES.api_key : undefined}
          />
        ),
        tag: identity.prefix ?? null,
      };
    default:
      return { mark: fallback, tag: null };
  }
}

/** A mark in a tile, muted or tinted: the type's icon, or `own` for one the resource chose. */
function TypeMark({
  icon: Icon,
  size,
  tone,
  own = false,
}: {
  icon: LucideIcon;
  size: MarkSize;
  tone?: TypeTone;
  own?: boolean;
}) {
  return (
    <span
      aria-hidden
      data-type-mark={own ? undefined : ""}
      data-tone={tone}
      className={cn(
        "grid shrink-0 place-items-center",
        TILE[size],
        tone ? TONE_CLASS[tone] : "bg-muted text-muted-foreground",
      )}
    >
      <Icon className={GLYPH[size]} />
    </span>
  );
}

/**
 * The face of the agent a routine runs as, in its tile's corner, from the agents
 * list most pages have already read. Nothing when the reader may not list agents or
 * the agent is not in that list.
 */
function RunsAs({ agentId }: { agentId: string }) {
  const { can } = usePermissions();
  const { agents } = useAgents({ enabled: can(Perm.agentsView) });
  const agent = agents.find((each) => each.id === agentId);
  if (agent === undefined) return null;
  return (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar === true}
      colorSlot={agent.avatar_color ?? undefined}
      size="sm"
      className="ring-card absolute -right-1.5 -bottom-1.5 h-5 w-5 ring-2"
    />
  );
}
