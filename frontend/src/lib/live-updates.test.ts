import { describe, expect, it, vi } from "vitest";

import { announceChange, onRemoteChange, staleQueries as allStaleQueries } from "./live-updates";
import { qk } from "@/lib/query-keys";
import type { ChangeEvent, ChangeResource } from "@/types/change-events";

const ORG = "org-1";

function change(resource: ChangeResource): ChangeEvent {
  return {
    organization_id: ORG,
    resource,
    id: "row-1",
    action: "updated",
    surface: "mcp",
    actor_user_id: "user-1",
    actor_name: "Ada",
    origin_tab: null,
  };
}

describe("staleQueries", () => {
  it("marks a resource's whole family stale, not only the row", () => {
    expect(staleQueries(change("organization"))).toEqual([
      qk.organizations.all(),
      qk.rooms.all(),
      qk.conversationShares.accessAll(),
      qk.conversations.searches(),
      qk.notifications.inbox(),
      qk.notifications.unreadCount(),
      qk.channelBots.discordRoleMappings(),
      qk.assistant(change("organization").organization_id),
      qk.organizations.permissions(ORG),
      qk.eventSources.all(),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("trigger"))).toEqual([qk.triggers.all()]);
    expect(staleQueries(change("notification"))).toEqual([
      qk.notifications.all(),
      qk.outcomes.all(),
    ]);
    // A room's message is a conversation change, and moves its members' unread counts.
    expect(staleQueries(change("conversation"))).toEqual([
      qk.conversations.all(),
      qk.projects.all(),
      qk.rooms.list(ORG),
    ]);
    expect(staleQueries(change("room"))).toEqual([
      qk.rooms.all(),
      qk.conversationShares.accessAll(),
    ]);
    expect(staleQueries(change("run"))).toEqual([
      qk.runs.all(),
      qk.conversations.list(),
      qk.conversations.unreadCount(ORG),
      qk.conversations.waitingQuestions(),
      qk.outcomes.all(),
      qk.projects.all(),
      qk.stats.attentionAll(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("eval_suite"))).toEqual([
      qk.evalSuites.all(),
      qk.evalRuns.all(),
      qk.stats.attentionAll(),
    ]);
    expect(staleQueries(change("eval_run"))).toEqual([
      qk.evalRuns.all(),
      qk.datasets.all(),
      qk.improvements.all(),
    ]);
    expect(staleQueries(change("presence"))).toEqual([qk.presence.of(ORG, "row-1")]);
    // Only who is on that one table is read again, never the table itself.
    expect(staleQueries(change("table_viewers"))).toEqual([qk.tables.viewers("row-1")]);
    expect(staleQueries({ ...change("table_viewers"), id: null })).toEqual([]);
    expect(staleQueries(change("knowledge_gap"))).toEqual([
      qk.knowledgeGaps.all(),
      qk.improvements.all(),
    ]);
    expect(staleQueries(change("improvement"))).toEqual([
      qk.improvements.all(),
      qk.authoring.all(),
      qk.evalRuns.all(),
    ]);
  });

  it("refreshes the sharing panels with every row somebody can share", () => {
    expect(staleQueries(change("agent"))).toEqual([
      qk.agents.all(),
      qk.improvements.all(),
      qk.authoring.all(),
      qk.sharing.all(),
      qk.environments.all(),
      qk.exposures.all(),
      qk.channelBots.list(),
      qk.runs.assistantSignals(ORG),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("skill"))).toEqual([
      qk.skills.all(),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("context"))).toEqual([
      qk.context.all(),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("knowledge_base"))).toEqual([
      qk.kb.all(),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("artifact"))).toEqual([qk.artifacts.all(), qk.sharing.all()]);
    expect(staleQueries(change("table"))).toEqual([
      qk.tables.all(),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("workflow"))).toEqual([qk.workflows.all(), qk.sharing.all()]);
    expect(staleQueries(change("secret"))).toEqual([
      qk.secrets.all(),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
    ]);
    expect(staleQueries(change("mcp_connection"))).toEqual([
      qk.triggers.all(),
      qk.mcpConnections.all(),
      qk.mcpServers.lists(),
      qk.mcpServers.entries(),
      qk.sharing.all(),
    ]);
    expect(staleQueries(change("dataset"))).toEqual([
      qk.datasets.all(),
      qk.evalRuns.all(),
      qk.evalSuites.all(),
      qk.improvements.all(),
      qk.environments.all(),
      qk.sharing.all(),
    ]);
  });

  it("refreshes what the Architect may raise with runs and with agents", () => {
    // Under `runs`, so a run or an approval event reaches it through that family.
    expect(qk.runs.assistantSignals(ORG).slice(0, 1)).toEqual(qk.runs.all());
    expect(staleQueries(change("agent"))).toContainEqual(qk.runs.assistantSignals(ORG));
  });

  it("refreshes the surfaces an agent is exposed on with the channel bots", () => {
    expect(staleQueries(change("channel"))).toEqual([
      qk.channelBots.list(),
      qk.exposures.all(),
      qk.triggers.readinessAll(),
    ]);
  });

  it("refreshes a member's groups and the reader's own permissions with the member list", () => {
    expect(staleQueries(change("member"))).toEqual([
      qk.organizations.members(ORG),
      qk.organizations.roleCatalog(ORG),
      qk.organizations.groups(ORG),
      qk.organizations.permissions(ORG),
      qk.eventSources.all(),
      qk.triggers.readinessAll(),
      qk.runs.all(),
      qk.stats.all(),
    ]);
    expect(staleQueries(change("invitation"))).toEqual([qk.invitations.list(ORG)]);
    expect(staleQueries(change("group"))).toEqual([
      qk.organizations.groups(ORG),
      qk.sharing.all(),
      qk.triggers.readinessAll(),
      qk.eventSources.all(),
      qk.runs.all(),
      qk.stats.all(),
    ]);
  });

  it("refreshes routine readiness without refetching the routine listings", () => {
    // Under `triggers`, so a trigger write reaches it; its own prefix keeps a run
    // event from refetching every listing beside it.
    expect(qk.triggers.readinessAll().slice(0, 1)).toEqual(qk.triggers.all());
    expect(qk.triggers.readiness(["t1"]).slice(0, 2)).toEqual(qk.triggers.readinessAll());
  });
});

describe("onRemoteChange", () => {
  it("hands each change to every listener until it unsubscribes", () => {
    const first = vi.fn();
    const second = vi.fn();
    const stopFirst = onRemoteChange(first);
    const stopSecond = onRemoteChange(second);

    announceChange(change("agent"));
    stopFirst();
    announceChange(change("skill"));
    stopSecond();

    expect(first).toHaveBeenCalledTimes(1);
    expect(second).toHaveBeenCalledTimes(2);
  });
});

// Existing cache families retain their contracts; start readiness adds one family.
function staleQueries(event: ChangeEvent) {
  return allStaleQueries(event).filter((key) => key[0] !== "onboarding");
}
it("refreshes start readiness after real runs, access changes and deleted conversations", () => {
  for (const resource of [
    "run",
    "agent",
    "member",
    "group",
    "organization",
    "conversation",
    "secret",
  ] as const) {
    expect(allStaleQueries(change(resource))).toContainEqual(qk.onboarding.all());
  }
  expect(allStaleQueries(change("table"))).not.toContainEqual(qk.onboarding.all());
});
