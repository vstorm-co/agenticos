import type { QueryKey } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import type { ChangeEvent, ChangeResource } from "@/types/change-events";

/**
 * Which cached answers a change makes stale. Whole families rather than the one
 * row: a renamed agent is also a different row in every list that shows it, and
 * a member removed from the organization is also gone from each group. A row
 * shareable with people also refreshes the sharing panels - a grant made in one
 * tab is the audience another tab is showing.
 */
const STALE: Record<ChangeResource, (orgId: string, id: string | null) => QueryKey[]> = {
  // An agent's environments live under it too: one moved by its eval suites
  // passing is announced as a change to the agent. The Architect's bubble says
  // whether there is an agent yet.
  agent: (orgId) => [
    qk.agents.all(),
    qk.improvements.all(),
    qk.authoring.all(),
    qk.sharing.all(),
    qk.environments.all(),
    // Binding an agent to a bot is announced as a change to the agent, and the
    // Channels list names who answers on each bot.
    qk.exposures.all(),
    qk.channelBots.list(),
    qk.runs.assistantSignals(orgId),
    // A new version can stale a routine's source review or its consents.
    qk.triggers.readinessAll(),
  ],
  skill: () => [qk.skills.all(), qk.sharing.all(), qk.triggers.readinessAll()],
  context: () => [qk.context.all(), qk.sharing.all(), qk.triggers.readinessAll()],
  knowledge_base: () => [qk.kb.all(), qk.sharing.all(), qk.triggers.readinessAll()],
  artifact: () => [qk.artifacts.all(), qk.sharing.all()],
  table: () => [qk.tables.all(), qk.sharing.all(), qk.triggers.readinessAll()],
  workflow: () => [qk.workflows.all(), qk.sharing.all()],
  member: (orgId) => [
    qk.organizations.members(orgId),
    qk.organizations.roleCatalog(orgId),
    qk.organizations.groups(orgId),
    // A role changed may be the reader's own.
    qk.organizations.permissions(orgId),
    qk.eventSources.all(),
    // Or a routine creator's, who may no longer run its agent.
    qk.triggers.readinessAll(),
    // Somebody who left the organization has left its groups.
    ...figuresOfAGroup(),
  ],
  invitation: (orgId) => [qk.invitations.list(orgId)],
  // A group's members and shares are who reaches what it was shared.
  group: (orgId) => [
    qk.organizations.groups(orgId),
    qk.sharing.all(),
    qk.triggers.readinessAll(),
    qk.eventSources.all(),
    ...figuresOfAGroup(),
  ],
  // The organization's settings, the AI Architect's among them.
  organization: (orgId) => [
    qk.organizations.all(),
    ...roomPolicyQueries(),
    qk.channelBots.discordRoleMappings(),
    qk.assistant(orgId),
    // Access changes also arrive as anonymous organization hints after a
    // directory permission or a source's last share has been revoked.
    qk.organizations.permissions(orgId),
    qk.eventSources.all(),
    qk.sharing.all(),
    qk.triggers.readinessAll(),
  ],
  trigger: () => [qk.triggers.all()],
  // A bot is also the surface an agent is exposed on.
  channel: () => [qk.channelBots.list(), qk.exposures.all(), qk.triggers.readinessAll()],
  notification: () => [qk.notifications.all(), qk.outcomes.all()],
  secret: () => [qk.secrets.all(), qk.sharing.all(), qk.triggers.readinessAll()],
  mcp_connection: () => [
    qk.triggers.all(),
    qk.mcpConnections.all(),
    qk.mcpServers.lists(),
    qk.mcpServers.entries(),
    qk.sharing.all(),
  ],
  // Run history, the approvals inbox and spend all live under `runs`; the chat
  // list reads its running, unread and order state off runs too - a run started
  // by the API, a routine or another tab would otherwise leave it stale. The
  // lists only: refetching an open thread's messages under a stream is not this.
  // A failed run is also what marks an agent as needing attention.
  run: (orgId) => [
    qk.runs.all(),
    qk.conversations.list(),
    // An answer that ended is one its reader has not seen.
    qk.conversations.unreadCount(orgId),
    // A run that parked on a question, or was answered.
    qk.conversations.waitingQuestions(),
    qk.outcomes.all(),
    qk.projects.all(),
    qk.stats.attentionAll(),
    // A parked run decided, or a month's spend moved.
    qk.triggers.readinessAll(),
  ],
  // Rooms too: a room's message moves its members' unread counts (#3902).
  conversation: (orgId) => [qk.conversations.all(), qk.projects.all(), qk.rooms.list(orgId)],
  room: () => [qk.rooms.all(), qk.conversationShares.accessAll()],
  // A suite's result names the eval run behind it, so the runs move with it.
  eval_suite: () => [qk.evalSuites.all(), qk.evalRuns.all(), qk.stats.attentionAll()],
  eval_run: () => [qk.evalRuns.all(), qk.datasets.all(), qk.improvements.all()],
  // A dataset's cases, versions, grading, scores and drafts all live under it.
  dataset: () => [
    qk.datasets.all(),
    qk.evalRuns.all(),
    qk.evalSuites.all(),
    qk.improvements.all(),
    qk.environments.all(),
    qk.sharing.all(),
  ],
  // A topic dismissed or drafted, or a grouping pass that placed new questions.
  knowledge_gap: () => [qk.knowledgeGaps.all(), qk.improvements.all()],
  // An improvement session moved on: its timeline, the proposal it wrote and the checks it ran.
  improvement: () => [qk.improvements.all(), qk.authoring.all(), qk.evalRuns.all()],
  // A member arrived or changed their status: only their own faces are asked again.
  presence: (orgId, id) => [qk.presence.of(orgId, id)],
  // Somebody came to a table, moved in it or left: only who is on it is read again.
  table_viewers: (_orgId, id) => (id ? [qk.tables.viewers(id)] : []),
};

/** Runs, spend and usage can be asked for one group: whoever is in it when they are read. */
function figuresOfAGroup(): QueryKey[] {
  return [qk.runs.all(), qk.stats.all()];
}

export function roomPolicyQueries(): QueryKey[] {
  return [
    qk.rooms.all(),
    qk.conversationShares.accessAll(),
    qk.conversations.searches(),
    qk.notifications.inbox(),
    qk.notifications.unreadCount(),
  ];
}

export function staleQueries(event: ChangeEvent): QueryKey[] {
  const keys = STALE[event.resource](event.organization_id, event.id);
  if (
    ["run", "agent", "member", "group", "organization", "conversation", "secret"].includes(
      event.resource,
    )
  )
    keys.push(qk.onboarding.all());
  return keys;
}

type Listener = (event: ChangeEvent) => void;

const listeners = new Set<Listener>();

/** Hear every change the console's socket delivers. Returns the unsubscribe. */
export function onRemoteChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function announceChange(event: ChangeEvent): void {
  for (const listener of listeners) listener(event);
}
