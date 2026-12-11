"use client";

import { KeyRound, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { ChannelPlatformIcon } from "@/components/channels/channel-platform-icon";
import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import { ConnectorIcon } from "@/components/rag/connector-icon";
import { ProviderIcon } from "@/components/vault/provider-icon";
import type { HousekeepingFinding } from "@/lib/housekeeping-api";
import { scheduleText } from "@/lib/trigger-format";
import { cadenceLabel } from "@/lib/watch-cadence";
import { TYPE_ICONS } from "./sections";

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
  const paused = identity.paused === true ? tTriggers("paused") : null;

  switch (finding.resource_type) {
    case "agent":
      return {
        mark: identity.agent_slug ? (
          <AgentAvatar
            agentId={finding.resource_id}
            slug={identity.agent_slug}
            hasAvatar={identity.has_avatar === true}
            colorSlot={identity.color_slot ?? undefined}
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
            icon={identity.mcp_icon}
            name={name}
            url={identity.mcp_url ?? undefined}
            category={identity.mcp_category ?? undefined}
            className="size-6"
          />
        ),
        tag: null,
      };
    case "knowledge_base": {
      const source = identity.source_type;
      return {
        mark: source ? <ConnectorIcon type={source} size="sm" className="size-6" /> : fallback,
        tag: null,
      };
    }
    case "api_key":
      return { mark: <TypeMark icon={KeyRound} />, tag: identity.key_prefix ?? null };
    default:
      return { mark: fallback, tag: null };
  }
}

function TypeMark({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span
      aria-hidden
      data-type-mark
      className="bg-muted text-muted-foreground grid size-6 shrink-0 place-items-center rounded-md"
    >
      <Icon className="size-3.5" />
    </span>
  );
}
