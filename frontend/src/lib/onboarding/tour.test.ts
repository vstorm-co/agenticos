import { describe, expect, it } from "vitest";

import {
  SKILL_DETAIL,
  SKILL_IMPROVEMENT,
  SKILL_IMPROVEMENT_START,
  IMPROVEMENT,
  IMPROVEMENT_START,
  AGENT_BUILDER,
  DATASET_DETAIL,
  EVAL_RUN,
  ARTIFACT_DETAIL,
  KB_DETAIL,
  GROUP_DETAIL,
  ORG_DIRECTORY,
  ORG_GROUPS,
  ORG_MEMBERS,
  ORG_RETENTION,
  ORG_ROLES,
  pageHasSteps,
  pageKey,
  SETTINGS_DETAIL,
  stepsForPage,
  TOUR_STEPS,
  visibleTourSteps,
  WORKFLOW_LOGS_DETAIL,
  WORKFLOW_RUNS_DETAIL,
  WORKFLOW_RUN_DETAIL,
  WORKSPACE_DETAIL,
  PROJECT_DETAIL,
} from "./tour";
import { ROUTES } from "@/lib/constants";
import { FLOWS } from "@/lib/onboarding/flows";
import en from "../../../messages/en.json";
import { Perm, type Permission } from "@/types/permissions";

// The curated launch pass a caller with no permissions sees: the interstitials
// and the ungated highlights, in order. Every stop gated on a view or edit
// permission drops out — including the whole builder walk, which is agents:view.
const UNGATED_LAUNCH = [
  "welcome",
  "dashboard-filters",
  "chat-start",
  "chat-agent-picker",
  "finish",
];

// Every builder stop, in the order the "?" walks them. The launch pass takes a
// subset of these (instructions, tools, publish).
const BUILDER_STEPS = [
  "agent-archive-stops",
  "agent-assistant-strip",
  "agent-instructions",
  "agent-starters",
  "agent-model",
  "agent-model-credentials",
  "agent-voice",
  "agent-identity",
  "agent-toolbox",
  "agent-mcp",
  "agent-knowledge",
  "agent-skills",
  "agent-limits",
  "agent-approval-reviewer",
  "agent-tool-call-judge",
  "agent-availability",
  "agent-background",
  "agent-evals",
  "agent-eval-suites",
  "agent-gaps",
  "agent-history",
  "agent-improvement-history",
  "agent-test-connections",
  "agent-environment-guards",
  "agent-test-draft",
  "agent-test",
  "agent-share",
  "agent-publish",
];

// Every collection-detail stop, in the order the "?" walks them. The launch
// pass takes one of these (kb-documents).
const KB_STEPS = [
  "kb-header",
  "kb-documents",
  "kb-versions",
  "kb-search",
  "kb-ingestion",
  "kb-sync",
  "kb-gaps",
  "kb-gaps-check",
];

// The organization detail walk: the members page (profile, the Voice card, the
// AI Architect's card, then the list), then across into the roles matrix. None
// are inTour — orgs is a "?"-only section.
const ORG_STEPS = [
  "organization-console-navigation",
  "organization-console-notices",
  "organization-member-setup",
  "organization-chat-costs",
  "org-profile",
  "org-governance",
  "org-proactivity",
  "org-proactivity-model",
  "org-public-attribution",
  "org-public-live-data",
  "org-housekeeping",
  "org-housekeeping-history",
  "org-key-auto-revoke",
  "org-voice",
  "org-assistant",
  "models-review-banner",
  "org-system-agents",
  "org-reports",
  "org-members",
  "org-roles",
  "org-custom-roles",
  "org-custom-roles-new",
];

describe("pageKey", () => {
  it("describes the run ID and offers optional approval and question stops on a workflow's single run", () => {
    expect(pageKey("/workflows/wf/runs/run")).toBe(WORKFLOW_RUN_DETAIL);
    expect(stepsForPage("/workflows/wf/runs/run", () => true)).toEqual([
      expect.objectContaining({ id: "workflow-run-id", target: "workflow-run-id" }),
      expect.objectContaining({ id: "workflow-run-approvals", optional: true }),
      expect.objectContaining({ id: "workflow-run-questions", optional: true }),
    ]);
  });
  it("identifies the canvas without treating the all-runs list as a canvas", () => {
    expect(pageKey("/workflows/wf-1")).toBe("workflow-detail");
    expect(pageKey("/workflows/runs")).toBe("/workflows/runs");
    expect(stepsForPage("/workflows/wf-1", () => true).map((step) => step.id)).toEqual([
      "workflow-step-view",
      "workflow-python-actions",
      "workflow-python-bind-function",
      "workflow-input-contract",
    ]);
  });

  it("explains Python controls from the canvas and highlights them when the step editor is open", () => {
    const steps = stepsForPage("/workflows/wf", () => true);
    expect(steps.find((step) => step.id === "workflow-python-actions")).toMatchObject({
      target: "workflow-add-step",
      permission: Perm.workflowsEdit,
      optional: true,
    });
    expect(steps.find((step) => step.id === "workflow-python-bind-function")).toMatchObject({
      target: "workflow-python-bind-function",
      permission: Perm.workflowsEdit,
      optional: true,
    });
  });
  it("collapses every concrete builder route onto the one builder identity", () => {
    expect(pageKey("/agents/abc-123")).toBe(AGENT_BUILDER);
    expect(pageKey("/agents/abc-123/anything")).toBe(AGENT_BUILDER);
  });

  it("collapses every concrete collection route onto the one KB identity", () => {
    expect(pageKey("/skills/abc-123")).toBe(SKILL_DETAIL);
    expect(pageKey("/skills/abc-123/improve/new")).toBe(SKILL_IMPROVEMENT_START);
    expect(pageKey("/skills/abc-123/improve/s-1")).toBe(SKILL_IMPROVEMENT);
    expect(pageKey("/rag/abc-123")).toBe(KB_DETAIL);
    expect(pageKey("/rag/abc-123/anything")).toBe(KB_DETAIL);
    expect(pageKey("/groups/abc-123")).toBe(GROUP_DETAIL);
  });

  it("collapses every concrete dataset route onto the one dataset identity", () => {
    expect(pageKey("/datasets/abc-123")).toBe(DATASET_DETAIL);
    expect(pageKey("/datasets")).toBe("/datasets");
    expect(pageHasSteps("/datasets/abc-123")).toBe(true);
  });

  it("splits the three organization detail routes onto their own identities", () => {
    expect(pageKey("/orgs/abc-123/members")).toBe(ORG_MEMBERS);
    expect(pageKey("/orgs/abc-123/roles")).toBe(ORG_ROLES);
    // Its own identity rather than a third stop on the members walk: the page is
    // gated on `org:settings`, and an ungated step waits four seconds for a card
    // the refusal never mounts (#1420).
    expect(pageKey("/orgs/abc-123/retention")).toBe(ORG_RETENTION);
    expect(pageKey("/orgs/abc-123/groups")).toBe(ORG_GROUPS);
    expect(pageKey("/orgs/abc-123/directory")).toBe(ORG_DIRECTORY);
  });

  it("collapses each settings tab and each workspace onto one identity", () => {
    expect(pageKey(ROUTES.SETTINGS_PROFILE)).toBe(SETTINGS_DETAIL);
    expect(pageKey(ROUTES.SETTINGS_SLASH_COMMANDS)).toBe(SETTINGS_DETAIL);
    expect(pageKey("/documents/abc-123")).toBe(WORKSPACE_DETAIL);
    expect(pageKey("/projects/abc-123")).toBe(PROJECT_DETAIL);
  });

  it("collapses one workflow's runs, but not every workflow's runs, onto its identity", () => {
    expect(pageKey(ROUTES.WORKFLOW_RUNS("wf-1"))).toBe(WORKFLOW_RUNS_DETAIL);
    expect(pageKey(ROUTES.WORKFLOW_ALL_RUNS)).toBe(ROUTES.WORKFLOW_ALL_RUNS);
    expect(pageKey(ROUTES.WORKFLOW_RUN_DETAIL("wf-1", "run-1"))).toBe(WORKFLOW_RUN_DETAIL);
    expect(stepsForPage(ROUTES.WORKFLOW_RUNS("wf-1"), () => true).map((s) => s.id)).toEqual([
      "workflow-stats",
      "workflow-run-history",
    ]);
  });
});

describe("a workflow's log page", () => {
  it("collapses one workflow's log onto its identity and describes it", () => {
    expect(pageKey(ROUTES.WORKFLOW_LOGS("wf-1"))).toBe(WORKFLOW_LOGS_DETAIL);
    expect(stepsForPage(ROUTES.WORKFLOW_LOGS("wf-1"), () => true).map((s) => s.id)).toEqual([
      "workflow-logs",
      "workflow-log-alerts",
    ]);
    expect(stepsForPage(ROUTES.WORKFLOW_LOGS("wf-1"), () => false).map((s) => s.id)).toEqual([
      "workflow-logs",
    ]);
    const alerts = stepsForPage(ROUTES.WORKFLOW_LOGS("wf-1"), () => true).find(
      (s) => s.id === "workflow-log-alerts",
    );
    expect(alerts).toEqual(expect.objectContaining({ optional: true }));
  });
});

describe("MCP catalog stops", () => {
  it("marks the catalog controls optional so an empty catalog drops them", () => {
    // filter, custom-add and connect render only inside the list — absent on an
    // empty catalog — so they must skip rather than strand the walk. The catalog
    // stop itself is not optional: its target moves onto the empty-state card.
    const byId = new Map(TOUR_STEPS.map((step) => [step.id, step]));
    expect(byId.get("mcp-filter")?.optional).toBe(true);
    expect(byId.get("mcp-add")?.optional).toBe(true);
    expect(byId.get("mcp-connect")?.optional).toBe(true);
    expect(byId.get("mcp-catalog")?.optional).toBeUndefined();
    expect(byId.get("mcp-review-banner")?.optional).toBe(true);
  });

  it("leaves the list routes and other pages as their own route", () => {
    expect(pageKey(ROUTES.AGENTS)).toBe(ROUTES.AGENTS);
    expect(pageKey(ROUTES.RAG)).toBe(ROUTES.RAG);
    expect(pageKey(ROUTES.ORGS)).toBe(ROUTES.ORGS);
    expect(pageKey(ROUTES.CHAT)).toBe(ROUTES.CHAT);
  });
});

describe("visibleTourSteps", () => {
  it("is the inTour steps, not every step, for a caller who can do everything", () => {
    const launch = visibleTourSteps(() => true);
    expect(launch).toEqual(TOUR_STEPS.filter((step) => step.inTour));
    // A strict subset — the "?"-only stops are left out of the walkthrough.
    expect(launch.length).toBeLessThan(TOUR_STEPS.length);
  });

  it("keeps only the ungated launch steps when the caller can do nothing", () => {
    expect(visibleTourSteps(() => false).map((step) => step.id)).toEqual(UNGATED_LAUNCH);
  });

  it("steps into the builder on the launch pass — one stop per tab", () => {
    const launch = visibleTourSteps(() => true).map((step) => step.id);
    // One per builder tab, so a first login gets a line on each section.
    for (const id of [
      "agent-instructions",
      "agent-toolbox",
      "agent-knowledge",
      "agent-skills",
      "agent-limits",
      "agent-availability",
      "agent-background",
      "agent-history",
      "agent-publish",
    ]) {
      expect(launch).toContain(id);
    }
    // …but not the sub-cards inside a tab — those are "?"-only.
    expect(launch).not.toContain("agent-model");
    expect(launch).not.toContain("agent-mcp");
  });

  it("gives a view-only member the builder and collection walks but not the publish stop", () => {
    // Instructions and the toolbox render for anyone who may view an agent, and
    // the collection's documents for anyone who may view a collection; Publish
    // is agents:publish, which a Viewer lacks, so that stop drops. The
    // creation controls (agents-new, skills-new, …) drop too.
    const held = new Set<Permission>([Perm.agentsView, Perm.skillsView, Perm.collectionsView]);
    expect(visibleTourSteps((permission) => held.has(permission)).map((step) => step.id)).toEqual([
      "welcome",
      "dashboard-filters",
      "chat-start",
      "chat-agent-picker",
      "agent-instructions",
      "agent-toolbox",
      "agent-knowledge",
      "agent-skills",
      "agent-limits",
      "agent-availability",
      "agent-background",
      "agent-history",
      "kb-documents",
      "mcp-catalog",
      "finish",
    ]);
  });

  it("includes a stop once the caller holds the permission its target needs", () => {
    const ids = visibleTourSteps((permission) => permission === Perm.agentsCreate).map(
      (step) => step.id,
    );
    expect(ids).toContain("agents-new");
  });

  it("never surfaces a '?'-only step in the walkthrough, whatever the caller holds", () => {
    expect(visibleTourSteps(() => true).map((step) => step.id)).not.toContain("chat-composer");
  });
});

describe("stepsForPage", () => {
  it("explains only the public profile when configuration is unavailable", () => {
    expect(stepsForPage("/agents/public", () => true, false, true).map((step) => step.id)).toEqual([
      "agent-chat-profile",
    ]);
    expect(
      stepsForPage("/agents/public?improve=baseline", () => true, false, true).map(
        (step) => step.id,
      ),
    ).toEqual(["agent-chat-profile"]);
    expect(stepsForPage("/agents/public", () => false, false, true)).toEqual([]);
    expect(
      stepsForPage("/agents/public?improve=new", () => true, false, true).map((step) => step.id),
    ).toEqual(["agent-chat-profile"]);
    expect(stepsForPage("/agents/configurable", () => true).map((step) => step.id)).not.toContain(
      "agent-chat-profile",
    );
  });

  it("keeps unrelated tours unchanged when leaving a public profile", () => {
    expect(stepsForPage(ROUTES.CHAT, () => true, false, true)).toEqual(
      stepsForPage(ROUTES.CHAT, () => true),
    );
  });

  it("returns every highlight on a standalone page — launch and '?'-only — never an interstitial", () => {
    expect(stepsForPage(ROUTES.ROOM, () => true).map((step) => step.id)).toContain("chat-rooms");
    expect(stepsForPage(ROUTES.CHAT, () => true).map((step) => step.id)).toEqual([
      "chat-start",
      "chat-agent-picker",
      "chat-composer",
      "chat-local-skills",
      "chat-coding-accounts",
      "chat-local-coding",
      "chat-coding-settings",
      "chat-coding-revert",
      "chat-plan",
      "chat-visual",
      "chat-choice",
      "chat-mcp-app",
      "chat-environments",
      "chat-workspace-tabs",
      "chat-visual-workspace",
      "chat-model-picker",
      "chat-voice-call",
      "chat-approval-mode",
      "chat-your-connections",
    ]);
  });

  it("walks the list and then the whole builder when asked from the Agents list", () => {
    expect(stepsForPage(ROUTES.AGENTS, () => true).map((step) => step.id)).toEqual([
      "agents-templates",
      "agents-new",
      "agents-review-banner",
      "agents-filters",
      "agents-system",
      ...BUILDER_STEPS,
    ]);
  });

  it("walks only the builder when asked from a builder route — the reader is past the list", () => {
    expect(stepsForPage("/agents/some-id", () => true).map((step) => step.id)).toEqual(
      BUILDER_STEPS,
    );
  });

  it("walks a system agent's builder without the stops its page never renders", () => {
    // Each left out would wait for a target that never mounts on a system agent's
    // page. Its Toolbox is walked by its own words: it offers no tools, and its
    // search picks no collection.
    expect(stepsForPage("/agents/some-id", () => true, true).map((step) => step.id)).toEqual([
      "agent-instructions",
      "agent-model",
      "agent-identity",
      "agent-system-toolbox",
      "agent-system-knowledge",
      "agent-skills",
      "agent-limits",
      "agent-history",
      "agent-share",
      "agent-publish",
    ]);
  });

  it("walks a system agent's Toolbox on the anchors an ordinary agent's walk uses", () => {
    const anchors = (id: string) => {
      const step = TOUR_STEPS.find((entry) => entry.id === id);
      return [step?.target, step?.activate];
    };

    expect(anchors("agent-system-toolbox")).toEqual(anchors("agent-toolbox"));
    expect(anchors("agent-system-knowledge")).toEqual(anchors("agent-knowledge"));
  });

  it("passes over the skills stop where a Toolbox offers none, as a classifier's does", () => {
    expect(TOUR_STEPS.find((step) => step.id === "agent-skills")?.optional).toBe(true);
  });

  it.each(["agent-system-toolbox", "agent-system-knowledge"])(
    "never stops at the system agent's %s on an ordinary agent's walk",
    (id) => {
      expect(TOUR_STEPS.some((step) => step.id === id)).toBe(true);
      expect(stepsForPage("/agents/some-id", () => true).map((step) => step.id)).not.toContain(id);
      expect(visibleTourSteps(() => true).map((step) => step.id)).not.toContain(id);
    },
  );

  it("gives Settings and a workspace their own '?' stop, from any of their routes", () => {
    // Settings collapses its eight tabs onto one identity, so help opened on any of
    // them lands the same stops; a workspace detail has its own. The Appearance,
    // memory, sign-in and API key stops are optional - each card renders on one
    // tab only.
    expect(stepsForPage(ROUTES.SETTINGS_NOTIFICATIONS, () => true).map((s) => s.id)).toEqual([
      "personal-console-navigation",
      "personal-console-catalogs",
      "personal-console-notices",
      "personal-chat-costs",
      "phone-contact",
      "phone-dial",
      "settings-tabs",
      "personal-coding-accounts",
      "desktop-local-agents",
      "settings-appearance",
      "memory-views",
      "memory-create-claim",
      "memory-create-note",
      "my-memory",
      "my-claims",
      "sign-in-to-site",
      "my-sign-ins",
      "settings-api-usage",
      "settings-api-keys",
      "api-keys-review-banner",
      "settings-mcp-connect",
      "settings-connected-apps",
    ]);
    expect(stepsForPage("/documents/some-id", () => true).map((s) => s.id)).toEqual([
      "workspaces-detail",
      "workspace-graph",
    ]);
  });

  it("is richer than the launch pass for the same section", () => {
    const onPage = stepsForPage(ROUTES.AGENTS, () => true);
    const inLaunch = visibleTourSteps(() => true).filter(
      (step) => step.page === ROUTES.AGENTS || step.page === AGENT_BUILDER,
    );
    expect(onPage.length).toBeGreaterThan(inLaunch.length);
  });

  it("is permission-filtered the same way the tour is", () => {
    // agents-new requires creation, the banner, agents-filters and agents-system are not, and the
    // builder walk is agents:view — a caller who can do nothing still gets the
    // ungated stops.
    expect(stepsForPage(ROUTES.AGENTS, () => false).map((step) => step.id)).toEqual([
      "agents-review-banner",
      "agents-filters",
      "agents-system",
    ]);
    expect(
      stepsForPage(
        ROUTES.AGENTS,
        (permission) => permission === Perm.agentsEdit || permission === Perm.agentsCreate,
      ).map((step) => step.id),
    ).toEqual([
      "agents-templates",
      "agents-new",
      "agents-review-banner",
      "agents-filters",
      "agents-system",
      "agent-archive-stops",
      "agent-assistant-strip",
      "agent-test",
    ]);
  });

  it("stops at the approval reviewer on an ordinary agent wherever the card renders", () => {
    const step = TOUR_STEPS.find((entry) => entry.id === "agent-approval-reviewer");
    expect(step).toMatchObject({
      target: "agent-approval-reviewer",
      activate: "agent-tab-limits",
      permission: Perm.agentsView,
      optional: true,
      agentKind: "ordinary",
    });
    expect(step?.inTour).toBeUndefined();
    // A viewer with an edit grant on this agent sees the card without agents:edit.
    const granted = (permission: Permission) => permission === Perm.agentsView;
    expect(stepsForPage("/agents/some-id", granted).map((entry) => entry.id)).toContain(
      "agent-approval-reviewer",
    );
    expect(stepsForPage("/agents/some-id", granted, true).map((entry) => entry.id)).not.toContain(
      "agent-approval-reviewer",
    );
  });

  it("stops at the tool-call judge on an ordinary agent wherever the card renders", () => {
    const step = TOUR_STEPS.find((entry) => entry.id === "agent-tool-call-judge");
    expect(step).toMatchObject({
      target: "agent-tool-call-judge",
      activate: "agent-tab-limits",
      permission: Perm.agentsView,
      optional: true,
      agentKind: "ordinary",
    });
    expect(step?.inTour).toBeUndefined();
    // A viewer with an edit grant on this agent sees the card without agents:edit.
    const granted = (permission: Permission) => permission === Perm.agentsView;
    expect(stepsForPage("/agents/some-id", granted).map((entry) => entry.id)).toContain(
      "agent-tool-call-judge",
    );
    expect(stepsForPage("/agents/some-id", granted, true).map((entry) => entry.id)).not.toContain(
      "agent-tool-call-judge",
    );
  });

  it("hands the builder walk to anyone who may view an agent", () => {
    expect(
      stepsForPage("/agents/some-id", (permission) => permission === Perm.agentsView).map(
        (step) => step.id,
      ),
    ).toEqual(
      // agents:publish publishes and manages an environment's test connections and
      // guards; trying the agent beside the Builder and asking the assistant take
      // agents:edit; the Evals tab, testing the draft, the knowledge gaps and
      // the improvement history are runs:view.
      BUILDER_STEPS.filter(
        (id) =>
          id !== "agent-archive-stops" &&
          id !== "agent-assistant-strip" &&
          id !== "agent-publish" &&
          id !== "agent-test-connections" &&
          id !== "agent-environment-guards" &&
          id !== "agent-test" &&
          id !== "agent-evals" &&
          id !== "agent-eval-suites" &&
          id !== "agent-test-draft" &&
          id !== "agent-gaps" &&
          id !== "agent-improvement-history",
      ),
    );
  });

  it("walks an eval run's own page rather than the builder's", () => {
    expect(pageKey("/agents/a-1/evals/run-1")).toBe(EVAL_RUN);
    expect(pageKey("/agents/a-1")).toBe(AGENT_BUILDER);
    expect(stepsForPage("/agents/a-1/evals/run-1", () => true).map((step) => step.id)).toEqual([
      "eval-verdict",
    ]);
  });

  it("walks the list and then the whole collection when asked from the Knowledge list", () => {
    expect(stepsForPage(ROUTES.RAG, () => true).map((step) => step.id)).toEqual([
      "knowledge-new",
      "knowledge-tabs",
      "knowledge-review-banner",
      "knowledge-groups",
      "knowledge-archived",
      "knowledge-integrations",
      "knowledge-add-integration",
      "knowledge-service-connections",
      ...KB_STEPS,
    ]);
  });

  it("walks the three activity tabs on the '?' pass, approvals first for a decider", () => {
    // The run drawer's stop rides along, and is `optional` because it only
    // mounts once a run is focused - the walk drops it rather than pinning a
    // caption to nothing when the drawer is closed.
    expect(stepsForPage(ROUTES.RUNS, () => true).map((step) => step.id)).toEqual([
      "activity-overview",
      "activity-approvals",
      "activity-runs",
      "activity-spend",
      "run-detail-input",
      "runs-score-against-case",
    ]);
  });

  it("drops the approvals tab for a caller who may see runs but not decide them", () => {
    const held = new Set<Permission>([Perm.runsView]);
    expect(
      stepsForPage(ROUTES.RUNS, (permission) => held.has(permission)).map((s) => s.id),
    ).toEqual(["activity-overview", "activity-runs", "activity-spend", "run-detail-input"]);
  });

  it("walks only the collection when asked from a collection route — past the list", () => {
    expect(stepsForPage("/rag/some-id", () => true).map((step) => step.id)).toEqual(KB_STEPS);
  });

  it("chains the two organization routes into one walk from the Workspaces list", () => {
    expect(stepsForPage(ROUTES.ORGS, () => true).map((step) => step.id)).toEqual([
      ...ORG_STEPS.slice(0, 4),
      "orgs-new",
      ...ORG_STEPS.slice(4),
    ]);
  });

  it("walks members then across into roles from a members route", () => {
    expect(stepsForPage("/orgs/some-id/members", () => true).map((step) => step.id)).toEqual(
      ORG_STEPS,
    );
  });

  it("opens the organization tab before looking for its tour target", () => {
    const steps = stepsForPage("/orgs/some-id/members", () => true);
    for (const section of [
      "profile",
      "governance",
      "proactivity",
      "voice",
      "assistant",
      "reports",
      "members",
    ]) {
      expect(steps.find((step) => step.id === `org-${section}`)?.activate).toBe(
        section === "profile"
          ? undefined
          : `org-tab-${section === "voice" || section === "proactivity" ? "assistant" : section}`,
      );
    }
  });

  it("skips the Voice stop for somebody who may not change organization settings", () => {
    // The card is hidden from them, and an ungated step would wait on it.
    expect(
      stepsForPage("/orgs/some-id/members", (permission) => permission !== Perm.orgSettings).map(
        (step) => step.id,
      ),
    ).toEqual([
      "org-profile",
      "org-governance",
      "org-proactivity",
      "org-proactivity-model",
      "org-housekeeping-history",
      "models-review-banner",
      "org-system-agents",
      "org-reports",
      "org-members",
      "org-roles",
      "org-custom-roles",
      "org-custom-roles-new",
    ]);
  });

  it.each([Perm.budgetsManage, Perm.approvalsDecide, Perm.orgSettings])(
    "gates settings stops by either qualifying grant: %s",
    (grant) => {
      const ids = stepsForPage("/orgs/id/members", (permission) => permission === grant).map(
        (step) => step.id,
      );
      // Every one of the three opens Budget and approvals: AI assistance sits there too.
      expect(ids.includes("org-governance")).toBe(true);
      expect(ids.includes("org-proactivity")).toBe(grant !== Perm.approvalsDecide);
    },
  );

  it("requires both budget and connection permissions for inline model guidance", () => {
    for (const missing of [Perm.budgetsManage, Perm.modelsManage]) {
      expect(
        stepsForPage("/orgs/id/members", (permission) => permission !== missing).some(
          (step) => step.id === "org-proactivity-model",
        ),
      ).toBe(false);
    }
    const step = stepsForPage("/orgs/id/members", () => true).find(
      (entry) => entry.id === "org-proactivity-model",
    );
    expect(step?.optional).toBe(true);
    expect(step?.target).toBe("org-proactivity-model");
  });

  it("walks only the roles matrix from a roles route — the last page of the flow", () => {
    expect(stepsForPage("/orgs/some-id/roles", () => true).map((step) => step.id)).toEqual([
      "org-roles",
      "org-custom-roles",
      "org-custom-roles-new",
    ]);
  });

  it("deepens the MCP page component by component", () => {
    expect(stepsForPage(ROUTES.MCP_SERVERS, () => true).map((step) => step.id)).toEqual([
      "personal-integration-accounts",
      "mcp-catalog",
      "mcp-filter",
      "mcp-review-banner",
      "mcp-archived",
      "mcp-add",
      "mcp-connect",
    ]);
  });

  it("is empty for a page the tour does not cover", () => {
    expect(stepsForPage(ROUTES.PROFILE, () => true)).toEqual([]);
  });
});

describe("pageHasSteps", () => {
  // What the header "?" asks before rendering itself, and why it is separate from
  // `stepsForPage`: it answers without a permission set, so the button stays free
  // of the permission query in the twenty headers that render it.
  it("is false for the surfaces that render a header but are never walked", () => {
    // Both render `PageHeader`, and neither is in the registry.
    expect(pageHasSteps("/admin/users")).toBe(false);
    expect(pageHasSteps("/dev/components")).toBe(false);
  });

  it("is true for a covered page, including a detail route", () => {
    expect(pageHasSteps(ROUTES.AGENTS)).toBe(true);
    expect(pageHasSteps("/agents/some-id")).toBe(true);
    expect(pageHasSteps("/rag/some-id")).toBe(true);
  });

  it("ignores permissions, so a page whose stops are all gated still offers help", () => {
    // `/skills` carries an edit-gated stop and a view-gated one. A Viewer sees a
    // shorter walk, not no button — and a walk that a permission does empty is
    // closed by `useOnboardingTour`, not prejudged here.
    expect(pageHasSteps(ROUTES.SKILLS)).toBe(true);
  });
});

describe("the groups and directory pages", () => {
  it("have stops, so their headers render a help button at all", () => {
    expect(pageHasSteps("/orgs/some-id/groups")).toBe(true);
    expect(pageHasSteps("/orgs/some-id/directory")).toBe(true);
  });

  it("show every member what a group is for, and only a member manager its create button", () => {
    const viewer = stepsForPage("/orgs/some-id/groups", () => false).map((step) => step.id);
    const manager = stepsForPage("/orgs/some-id/groups", () => true).map((step) => step.id);

    expect(viewer).toEqual(["org-groups"]);
    expect(manager).toEqual(["org-groups", "org-groups-new"]);
  });

  it("walk the directory only for a member manager, and adding only with roles:manage", () => {
    const path = "/orgs/some-id/directory";
    const membersOnly = (perm: Permission) => perm === Perm.membersManage;

    expect(stepsForPage(path, () => false)).toEqual([]);
    expect(stepsForPage(path, membersOnly).map((step) => step.id)).toEqual(["org-directory"]);
    expect(stepsForPage(path, () => true).map((step) => step.id)).toEqual([
      "org-directory",
      "org-directory-new",
    ]);
  });

  it("leave the members walk as it was", () => {
    // Their own journeys, so the members "?" still ends on the create-org offer.
    expect(stepsForPage("/orgs/some-id/members", () => true).map((step) => step.id)).toEqual(
      ORG_STEPS,
    );
  });

  it("shows the public live data switch only to who may change organization settings", () => {
    const without = stepsForPage("/orgs/some-id/members", (perm) => perm !== "org:settings");

    expect(without.map((step) => step.id)).not.toContain("org-public-live-data");
  });
});

describe("the Routines page", () => {
  it("has stops, so its header renders a help button at all", () => {
    // A page absent from this registry renders no "?" - `pageHasSteps` - so the
    // feature ships invisible to everyone who learns the product through the
    // walkthrough. That is the silent failure, and this is the guard.
    expect(pageHasSteps(ROUTES.ROUTINES)).toBe(true);
  });

  it("gates the create stop on the run floor a trigger is made at", () => {
    // A Viewer with one explicit run grant may create a routine, and the page
    // hides the buttons on the same test - so an ungated step would wait four
    // seconds for a control a refusal never mounted.
    const refused = stepsForPage(ROUTES.ROUTINES, (perm) => perm !== "agents:run").map(
      (step) => step.id,
    );
    const allowed = stepsForPage(ROUTES.ROUTINES, () => true).map((step) => step.id);

    expect(refused).toEqual([
      "routines-review-banner",
      "routines-list",
      "routines-archived",
      "routine-access",
    ]);
    expect(allowed).toEqual([
      "routines-review-banner",
      "routines-list",
      "routines-archived",
      "routine-access",
      "routines-create",
      "routine-advanced",
      "routine-event-prompt",
    ]);
  });
});

describe("an artifact's page", () => {
  it("only guides editors through creating private drafts in Apps and chat", () => {
    for (const [page, id] of [
      [ROUTES.CHAT, "chat-choice"],
      [ROUTES.ARTIFACTS, "app-create"],
    ] as const) {
      expect(
        stepsForPage(page, (permission) => permission === Perm.artifactsView).some(
          (step) => step.id === id,
        ),
      ).toBe(false);
      expect(stepsForPage(page, () => true).find((step) => step.id === id)).toMatchObject({
        optional: true,
        permission: Perm.artifactsCreate,
      });
    }
  });

  it("collapses every artifact route onto one identity, apart from the list", () => {
    expect(pageKey("/apps/some-id")).toBe(ARTIFACT_DETAIL);
    expect(pageKey(ROUTES.ARTIFACTS)).toBe(ROUTES.ARTIFACTS);
  });

  it("walks the strip, then consent, requests, review, actions and the owner, all but the strip optional", () => {
    const steps = stepsForPage("/apps/some-id", () => true);

    expect(steps.map((step) => step.id)).toEqual([
      "artifact-strip",
      "artifact-consent",
      "artifact-public-data",
      "artifact-requests",
      "artifact-review",
      "artifact-actions",
      "artifact-change-owner",
    ]);
    expect(steps.filter((step) => step.optional !== true).map((step) => step.id)).toEqual([
      "artifact-strip",
    ]);
    expect(pageHasSteps("/apps/some-id")).toBe(true);
  });

  it("shows a plain reader the strip stop, and stays out of the first-run tour", () => {
    const viewer = stepsForPage("/apps/some-id", (permission) => permission === Perm.artifactsView);

    expect(viewer.map((step) => step.id)).toEqual([
      "artifact-strip",
      "artifact-consent",
      "artifact-public-data",
      "artifact-requests",
      "artifact-review",
      "artifact-actions",
      "artifact-change-owner",
    ]);
    expect(visibleTourSteps(() => true).some((step) => step.page === ARTIFACT_DETAIL)).toBe(false);
  });
});

describe("every step's copy", () => {
  // The engine builds `steps.<id>.title` from a template, so the i18n guard cannot
  // see these keys, and a missing one renders as the key itself in the caption.
  const steps: Record<string, { title?: string; body?: string }> = en.onboarding.steps;
  const ids = [
    ...TOUR_STEPS.map((step) => step.id),
    ...Object.values(FLOWS).flatMap((flow) => flow.steps.map((step) => step.id)),
  ];

  it.each(ids)("%s has a title and a body in en.json", (id) => {
    expect(steps[id]?.title).toEqual(expect.any(String));
    expect(steps[id]?.body).toEqual(expect.any(String));
  });
});

describe("the Status stop (#3902)", () => {
  it("shows where a member sets Focus or Away, on the dashboard's help tour like the other sidebar controls", () => {
    const step = TOUR_STEPS.find((s) => s.id === "my-status");

    // Optional like the organization switcher: the phone's drawer may be closed.
    expect(step).toMatchObject({ page: ROUTES.DASHBOARD, target: "my-status", optional: true });
    expect(step?.permission).toBeUndefined();
    expect(step?.inTour).toBeFalsy();
  });
});

describe("voice call stops (#54)", () => {
  it("spotlights the composer's call button, optionally, because readiness loads late", () => {
    const step = TOUR_STEPS.find((s) => s.id === "chat-voice-call");
    expect(step).toMatchObject({ page: ROUTES.CHAT, target: "chat-voice-call", optional: true });
    expect(step?.permission).toBeUndefined();
  });

  it.each([["agent-voice", "agent-voice", Perm.agentsView, "agent-tab-build"]])(
    "%s spotlights %s, gated like its control",
    (id, target, permission, activate) => {
      const step = TOUR_STEPS.find((s) => s.id === id);
      expect(step).toMatchObject({ target });
      expect(step?.permission).toBe(permission);
      expect(step?.activate).toBe(activate);
    },
  );
});

it("tells the Improve start page from a session's own page", () => {
  expect(pageKey("/agents/a1/improve/s1")).toBe(IMPROVEMENT);
  expect(pageKey("/agents/a1/improve/new")).toBe(IMPROVEMENT_START);
});

it("describes the start of an improvement on the page that starts one", () => {
  expect(
    TOUR_STEPS.filter((step) => step.page === IMPROVEMENT_START).map((step) => step.target),
  ).toEqual([
    "improvement-start",
    "improvement-quote",
    "improvement-mode",
    "improvement-question-set",
    "improvement-details",
  ]);
});

it("offers the mode choice on a skill's Improve start, gated on editing skills", () => {
  const step = TOUR_STEPS.find((s) => s.id === "skill-improvement-mode");

  expect(step).toMatchObject({
    page: SKILL_IMPROVEMENT_START,
    target: "improvement-mode",
    permission: Perm.skillsEdit,
    optional: true,
  });
});

it("describes every stage of an improvement on its own page", () => {
  expect(TOUR_STEPS.filter((step) => step.page === IMPROVEMENT).map((step) => step.target)).toEqual(
    [
      "improvement-steps",
      "improvement-evidence",
      "improvement-test-questions",
      "improvement-changes",
      "improvement-skill-handoffs",
      "improvement-next-step",
      "improvement-check",
      "improvement-open-check",
      "improvement-results",
      "improvement-automatic-check",
      "improvement-guard",
      "improvement-accept",
    ],
  );
});

it("uses the improvement walkthrough while the start modal is open over an agent", () => {
  expect(pageKey("/agents/a1?improve=new")).toBe(IMPROVEMENT_START);
  expect(pageKey("/agents/a1?tab=evals&improve=baseline")).toBe(IMPROVEMENT_START);
});

describe("the channels page's conditional stops", () => {
  it("offers the binding requests and the customers button only to a channel manager, optionally", () => {
    const byId = new Map(TOUR_STEPS.map((step) => [step.id, step]));
    for (const id of ["channels-binding-requests", "channels-customers"]) {
      expect(byId.get(id)).toMatchObject({
        page: ROUTES.CHANNELS,
        target: id,
        permission: Perm.channelsManage,
        optional: true,
      });
    }
    const ids = stepsForPage(ROUTES.CHANNELS, () => false).map((step) => step.id);
    expect(ids).not.toContain("channels-binding-requests");
    expect(ids).not.toContain("channels-customers");
  });
});

it("spotlights binding on the channels page, optional and gated on channels:manage", () => {
  const steps = TOUR_STEPS.filter((step) => step.page === ROUTES.CHANNELS);
  const ids = steps.map((step) => step.id);
  const binding = steps.find((step) => step.id === "channels-binding");

  expect(binding).toMatchObject({
    target: "channels-binding",
    permission: Perm.channelsManage,
    optional: true,
  });
  expect(ids.indexOf("channels-binding")).toBe(ids.indexOf("channels-diagnostics") + 1);
});

it("gives subscription settings their own help instead of hunting for the old profile card", () => {
  expect(stepsForPage(ROUTES.SETTINGS_SUBSCRIPTIONS, () => true).map((step) => step.id)).toEqual([
    "personal-subscription-accounts",
  ]);
});

it("opens configuration panels for optional help without expanding the required first-run tour", () => {
  expect(TOUR_STEPS.find((step) => step.id === "personal-console-navigation")).toMatchObject({
    activate: ["personal-console-expand", "personal-console-navigation-open"],
    optional: true,
  });
  expect(stepsForPage("/projects/project-1", () => true)).toContainEqual(
    expect.objectContaining({
      id: "project-resources",
      activate: "project-tab-resources",
      target: "project-resources",
      optional: true,
    }),
  );
  expect(visibleTourSteps(() => true).map((step) => step.id)).not.toContain("project-resources");
});
