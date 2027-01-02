"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { AvatarFace, type AvatarMood } from "@/components/ui/avatar-face";
import {
  useAgents,
  useAllAgentVersions,
  useModelProfiles,
  usePermissions,
  useWorkflowTables,
  useWorkflows,
} from "@/hooks";
import type { NodeInstance } from "@/lib/workflows/types";

/** The agent, model, table or workflow a step is set to work with, by the id its config pins. */
export type ResourcePin =
  | { kind: "agent"; id: string; versionId: string | null; followLive?: true }
  /** An agent configured in the step itself, known by the name it was given there. */
  | { kind: "inline_agent"; name: string }
  | { kind: "model"; id: string }
  | { kind: "table"; id: string }
  | { kind: "workflow"; id: string };

function stringAt(value: unknown, key: string): string | null {
  if (typeof value !== "object" || value === null || !(key in value)) return null;
  const field = (value as Record<string, unknown>)[key];
  return typeof field === "string" && field !== "" ? field : null;
}

/** What `instance` pins, or null for a step that names no resource or none yet. */
export function resourcePin(instance: NodeInstance): ResourcePin | null {
  const { config } = instance;
  const inlineName = stringAt(config.inline, "name");
  if (inlineName !== null) return { kind: "inline_agent", name: inlineName };
  const agentId = stringAt(config.agent, "agent_id");
  if (agentId !== null) {
    const live = (config.agent as Record<string, unknown>).follow_live === true;
    return {
      kind: "agent",
      id: agentId,
      versionId: stringAt(config.agent, "version_id"),
      ...(live ? { followLive: true as const } : {}),
    };
  }
  const modelId = stringAt(config, "model_profile_id");
  if (modelId !== null) return { kind: "model", id: modelId };
  const tableId = stringAt(config.table, "table_id");
  if (tableId !== null) return { kind: "table", id: tableId };
  const workflowId = stringAt(config, "workflow_id");
  if (workflowId !== null) return { kind: "workflow", id: workflowId };
  return null;
}

/**
 * The agent a step runs, as its face: the card's tile shows who answers rather
 * than a generic robot, so two agent steps tell apart at a glance.
 */
export function AgentTile({
  agentId,
  fallback,
  mood,
  className = "size-8",
}: {
  agentId: string;
  fallback: ReactNode;
  /** What its run is doing, on a canvas that watches it. */
  mood?: AvatarMood;
  /** The tile's size, matching the icon tile it stands in for. */
  className?: string;
}) {
  const { agents } = useAgents();
  const agent = agents.find((candidate) => candidate.id === agentId);
  if (agent === undefined) return fallback;
  return (
    <AgentAvatar
      agentId={agent.id}
      slug={agent.slug}
      hasAvatar={agent.has_avatar}
      colorSlot={agent.avatar_color}
      size="sm"
      mood={mood}
      className={className}
    />
  );
}

/** An agent configured in a step, as the face its name draws - nothing to fetch. */
export function InlineAgentTile({
  name,
  mood,
  className = "size-8",
}: {
  name: string;
  mood?: AvatarMood;
  className?: string;
}) {
  return (
    <span className={`${className} shrink-0`} aria-hidden>
      <AvatarFace seed={name} mood={mood} />
    </span>
  );
}

/** The name of the agent a step runs, or `fallback` for one the caller cannot see. */
export function AgentName({ agentId, fallback }: { agentId: string; fallback: string }) {
  const { agents } = useAgents();
  return agents.find((candidate) => candidate.id === agentId)?.name ?? fallback;
}

type Fallback = { fallback: string | null };

function AgentLine({
  pin,
  called,
  fallback,
  agentVersion,
}: {
  pin: Extract<ResourcePin, { kind: "agent" }>;
  called?: string;
  agentVersion: number | null;
} & Fallback) {
  const t = useTranslations("workflows");
  const { agents } = useAgents();
  const { versions } = useAllAgentVersions(pin.id);
  const agent = agents.find((candidate) => candidate.id === pin.id);
  if (agent === undefined) return called ?? fallback;
  const name = called ?? agent.name;
  if (pin.followLive === true) {
    return agentVersion === null
      ? t("cardAgentLive", { name })
      : t("cardAgentLiveVersion", { name, version: agentVersion });
  }
  const version = versions.find((candidate) => candidate.id === pin.versionId);
  return version === undefined ? name : t("cardAgentVersion", { name, version: version.version });
}

function ModelLine({ id, fallback }: { id: string } & Fallback) {
  // Listing models needs the permission to see agents; without it the card keeps its summary.
  const { can } = usePermissions();
  const { profiles } = useModelProfiles({ enabled: can("agents:view") });
  return profiles.find((profile) => profile.id === id)?.label ?? fallback;
}

function TableLine({ id, fallback }: { id: string } & Fallback) {
  const { tables } = useWorkflowTables();
  return tables.find((table) => table.id === id)?.name ?? fallback;
}

function WorkflowLine({ id, fallback }: { id: string } & Fallback) {
  const { workflows } = useWorkflows();
  return workflows.find((workflow) => workflow.id === id)?.name ?? fallback;
}

/**
 * The name of what a step is set to work with - "Lead scorer · v3", "Leads" -
 * for the line under the card's title. While the lists load, or for an id the
 * caller cannot see, `fallback`: what kind of step it is.
 */
export function ResourceLine({
  pin,
  called,
  fallback,
  agentVersion = null,
}: {
  pin: ResourcePin;
  /** What stands in for an agent's name where the card is already titled by it. */
  called?: string;
  /** The version a run's agent used, for an agent that follows the live version. */
  agentVersion?: number | null;
} & Fallback) {
  if (pin.kind === "inline_agent") return called ?? pin.name;
  if (pin.kind === "agent") {
    return <AgentLine pin={pin} called={called} fallback={fallback} agentVersion={agentVersion} />;
  }
  if (pin.kind === "model") return <ModelLine id={pin.id} fallback={fallback} />;
  if (pin.kind === "table") return <TableLine id={pin.id} fallback={fallback} />;
  return <WorkflowLine id={pin.id} fallback={fallback} />;
}
