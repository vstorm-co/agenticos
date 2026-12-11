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
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import type { ResourceIconName } from "@/types/resource-icons";
import { scheduleText } from "@/lib/trigger-format";
import { cadenceLabel } from "@/lib/watch-cadence";
import { TYPE_ICONS } from "./sections";

/** How many of a knowledge base's connectors its mark stacks. */
const MAX_SOURCES = 3;

/** What a row needs to draw its resource: a suggestion and a planned action both carry it. */
export type IdentifiedResource = Pick<
  HousekeepingFinding,
  "resource_type" | "resource_id" | "resource_name" | "identity"
>;

/**
 * How a suggestion's resource looks where it lives: the mark beside its name, and a
 * short tag after it where the type has one - a routine's schedule, a watch's cadence,
 * a key's prefix. A type without its own picture, or a read without one, takes its
 * type's icon.
 */
export function useResourceIdentity(finding: IdentifiedResource): {
  mark: ReactNode;
  tag: string | null;
} {
  const tTriggers = useTranslations("triggers");
  const tCadence = useTranslations("watches.cadence");
  const identity = finding.identity ?? {};
  const name = finding.resource_name;
  const fallback = <TypeMark icon={TYPE_ICONS[finding.resource_type]} />;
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
          />
        ) : (
          fallback
        ),
        tag: null,
      };
    case "routine":
      return {
        mark: fallback,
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
          <ChannelPlatformIcon platform={identity.platform} className="size-6" />
        ) : (
          fallback
        ),
        tag: null,
      };
    case "model_profile":
      return {
        mark: identity.provider ? (
          <ProviderIcon provider={identity.provider} className="size-6" />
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
            className="size-6"
          />
        ),
        tag: null,
      };
    case "knowledge_base": {
      const sources = [...new Set(identity.source_types ?? [])].slice(0, MAX_SOURCES);
      return {
        mark:
          sources.length > 0 ? (
            <span className="flex shrink-0 -space-x-1.5">
              {sources.map((source) => (
                <ConnectorIcon
                  key={source}
                  type={source}
                  size="sm"
                  className="ring-card size-6 ring-2"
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
            <TypeMark icon={RESOURCE_ICONS[identity.icon as ResourceIconName]} own />
          ) : (
            fallback
          ),
        tag: null,
      };
    case "api_key":
      return { mark: <TypeMark icon={KeyRound} />, tag: identity.prefix ?? null };
    default:
      return { mark: fallback, tag: null };
  }
}

/** A mark in a muted tile: the type's icon, or `own` for one the resource chose. */
function TypeMark({ icon: Icon, own = false }: { icon: LucideIcon; own?: boolean }) {
  return (
    <span
      aria-hidden
      data-type-mark={own ? undefined : ""}
      className="bg-muted text-muted-foreground grid size-6 shrink-0 place-items-center rounded-md"
    >
      <Icon className="size-3.5" />
    </span>
  );
}
