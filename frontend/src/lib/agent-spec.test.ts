import { describe, expect, it } from "vitest";

import {
  capabilityConfigErrors,
  CONTEXT_ID,
  DEFAULT_SUBAGENTS_CONFIG,
  delegationNameClashes,
  enableMcpToolSearch,
  duplicateDelegateIds,
  newSpecialist,
  pinStatus,
  readSubagentsConfig,
  SKILLS_ID,
  specialistNameError,
  SUBAGENTS_ID,
  VERSION_HISTORY_LIMIT,
  withCapability,
  withCapabilitySettings,
  withContextFiles,
  withResource,
  hasResource,
  KNOWLEDGE_ID,
  withSkills,
  withVisuals,
  CHARTS_ID,
  VISUALS_ID,
  unboundBinding,
} from "./agent-spec";
import type { AgentSpec, AgentVersion, CapabilityBindingSpec } from "@/types/agents";

function binding(
  id: string,
  overrides: Partial<CapabilityBindingSpec> = {},
): CapabilityBindingSpec {
  return {
    id,
    config: {},
    approval: "default",
    tool_approval: {},
    tool_overrides: {},
    secret_id: null,
    enabled: true,
    ...overrides,
  };
}

function spec(overrides: Partial<AgentSpec> = {}): AgentSpec {
  return {
    spec_version: 5,
    name: "Support",
    description: null,
    instructions: "",
    model_profile_id: null,
    model_settings: {},
    capabilities: [],
    collection_ids: [],
    skill_ids: [],
    context_ids: [],
    mcp_servers: [],
    budget: null,
    ...overrides,
  };
}

describe("withCapability", () => {
  it.each([KNOWLEDGE_ID, "conversation_search"])(
    "starts %s without prompting but preserves explicit policy",
    (id) => {
      const preview = unboundBinding(id);
      expect(preview.approval).toBe("never");
      expect(withCapability([], id, true)).toEqual([{ ...preview, enabled: true }]);
      const configured = binding(id, { approval: "required" });
      expect(withCapability([configured], id, true)).toEqual([configured]);
    },
  );

  it("uses the same default when attaching a knowledge base", () => {
    const added = withResource(spec(), { kind: "collection", id: "kb" });
    expect(added.capabilities).toContainEqual(
      expect.objectContaining({ id: KNOWLEDGE_ID, approval: "never" }),
    );
  });

  it("adds a binding that publishing will accept", () => {
    const [added] = withCapability([], "charts", true);

    expect(added).toMatchObject({
      id: "charts",
      enabled: true,
      secret_id: null,
      approval: "required",
    });
  });

  it.each(["default", "never", "required"] as const)(
    "preserves an existing %s approval",
    (approval) => {
      const configured = binding("charts", { approval });
      expect(withCapability([configured], "charts", true)).toEqual([configured]);
    },
  );

  it("leaves a capability that is already on exactly as it was", () => {
    // Otherwise asking for a state it is already in would silently reset
    // somebody's tool overrides and approval choices.
    const configured = binding("charts", {
      approval: "required",
      tool_approval: { create_chart: "never" },
    });

    expect(withCapability([configured], "charts", true)).toEqual([configured]);
  });

  it("removes the binding when switched off", () => {
    expect(withCapability([binding("charts"), binding("clock")], "charts", false)).toEqual([
      binding("clock"),
    ]);
  });
});

describe("withCapabilitySettings", () => {
  it.each([{}, { strategy: "auto" }])(
    "restores Tool search's published configuration (%j) after Auto → Keywords → Auto",
    (strategy) => {
      const config = { ...strategy, exclude_tools: ["second_tool", "first_tool"] };
      const published = [binding("clock"), binding("tool_search", { config }), binding("charts")];
      const keywords = binding("tool_search", { config: { ...config, strategy: "keywords" } });
      const automatic = binding("tool_search", { config: { ...config, strategy: "auto" } });
      // The published base stays the same across both autosaves.
      const edit = (draft: CapabilityBindingSpec[], change: CapabilityBindingSpec) =>
        withCapabilitySettings(draft, change, published);

      const changed = edit(published, keywords);
      expect(changed).toEqual([published[0], keywords, published[2]]);
      expect(edit(changed, automatic)).toStrictEqual(published);
    },
  );

  it("keeps an explicit strategy when changing another Tool search setting", () => {
    const published = binding("tool_search");
    const current = binding("tool_search", { config: { strategy: "auto" } });
    const updated = { ...current, config: { strategy: "auto", max_results: 3 } };

    expect(withCapabilitySettings([current], updated, [published])).toEqual([updated]);
  });

  it("does not strip an Auto setting from a newly added binding or another capability", () => {
    const toolSearch = binding("tool_search", { config: { strategy: "keywords" } });
    const toolSearchAuto = { ...toolSearch, config: { strategy: "auto" } };
    expect(withCapabilitySettings([toolSearch], toolSearchAuto, [])).toEqual([toolSearchAuto]);

    const other = binding("custom_search");
    const otherAuto = { ...other, config: { strategy: "auto" } };
    expect(withCapabilitySettings([other], otherAuto, [other])).toEqual([otherAuto]);
  });
});

describe("enableMcpToolSearch", () => {
  it("adds an enabled Tool search binding configured to defer MCP tools", () => {
    expect(enableMcpToolSearch([])).toEqual([
      binding("tool_search", { config: { defer_mcp_servers: true }, approval: "required" }),
    ]);
  });

  it("enables MCP deferral without resetting exclusions or other capability settings", () => {
    const clock = binding("clock");
    const configured = binding("tool_search", {
      enabled: false,
      approval: "required",
      config: {
        strategy: "local_bm25",
        defer_capabilities: true,
        defer_mcp_servers: false,
        exclude_capabilities: ["knowledge"],
        exclude_mcp_servers: ["github_work"],
        exclude_tools: ["renamed_search"],
      },
    });

    expect(enableMcpToolSearch([clock, configured])).toEqual([
      clock,
      {
        ...configured,
        enabled: true,
        config: { ...configured.config, defer_mcp_servers: true },
      },
    ]);
    expect(configured.enabled).toBe(false);
    expect(configured.config.defer_mcp_servers).toBe(false);
  });
});

describe("withSkills", () => {
  it("gives the agent the capability that can read the skill it just bound", () => {
    /**
     * The bug this exists for. `skill_ids` resolves skills into the run's
     * resources; the `skills` capability is what turns them into tools. Bound
     * without it, the skills were fetched and thrown away - an agent that
     * silently knew nothing.
     */
    const updated = withSkills(spec(), ["skill-1"]);

    expect(updated.skill_ids).toEqual(["skill-1"]);
    expect(updated.capabilities?.map((entry) => entry.id)).toEqual([SKILLS_ID]);
  });

  it("takes the capability away with the last skill", () => {
    // Left behind it is a capability whose tools answer "no skills", which is
    // worse than not having them: the model asks and is told nothing is there.
    const bound = spec({ skill_ids: ["skill-1"], capabilities: [binding(SKILLS_ID)] });

    const updated = withSkills(bound, []);

    expect(updated.skill_ids).toEqual([]);
    expect(updated.capabilities).toEqual([]);
  });

  it("does not disturb the other capabilities", () => {
    const bound = spec({ capabilities: [binding("charts", { approval: "required" })] });

    const updated = withSkills(bound, ["skill-1"]);

    expect(updated.capabilities?.map((entry) => entry.id)).toEqual(["charts", SKILLS_ID]);
    expect(updated.capabilities?.[0]).toMatchObject({ approval: "required" });
  });

  it("keeps a skills capability somebody configured by hand", () => {
    const configured = binding(SKILLS_ID, { approval: "required" });
    const bound = spec({ skill_ids: ["skill-1"], capabilities: [configured] });

    expect(withSkills(bound, ["skill-1", "skill-2"]).capabilities).toEqual([configured]);
  });
});

describe("withContextFiles", () => {
  it("gives the agent the capability that injects and reads the file it just bound", () => {
    const updated = withContextFiles(spec(), ["ctx-1"]);

    expect(updated.context_ids).toEqual(["ctx-1"]);
    expect(updated.capabilities?.map((entry) => entry.id)).toEqual([CONTEXT_ID]);
  });

  it("takes the capability away with the last file", () => {
    const bound = spec({ context_ids: ["ctx-1"], capabilities: [binding(CONTEXT_ID)] });

    const updated = withContextFiles(bound, []);

    expect(updated.context_ids).toEqual([]);
    expect(updated.capabilities).toEqual([]);
  });

  it("does not disturb the other capabilities", () => {
    const bound = spec({ capabilities: [binding("charts", { approval: "required" })] });

    const updated = withContextFiles(bound, ["ctx-1"]);

    expect(updated.capabilities?.map((entry) => entry.id)).toEqual(["charts", CONTEXT_ID]);
    expect(updated.capabilities?.[0]).toMatchObject({ approval: "required" });
  });
});

/** One published version of a delegate, as its history reports it. */
function version(number: number): AgentVersion {
  return { id: `v${number}`, version: number, note: null, published_by_user_id: null };
}

describe("readSubagentsConfig", () => {
  it("fills in the shipped defaults for a binding switched on this session", () => {
    // A binding created by the picker carries `{}`. Reading depth 0 and no mode
    // out of it would describe an agent that will in fact delegate once,
    // synchronously.
    expect(readSubagentsConfig(binding(SUBAGENTS_ID))).toEqual(DEFAULT_SUBAGENTS_CONFIG);
  });

  it("keeps what the spec actually says", () => {
    const stored = binding(SUBAGENTS_ID, { config: { mode: "async", max_depth: 3 } });

    expect(readSubagentsConfig(stored)).toMatchObject({ mode: "async", max_depth: 3 });
    expect(readSubagentsConfig(stored).max_fanout).toBe(3);
  });

  it("reads an unbound capability as the defaults rather than throwing", () => {
    expect(readSubagentsConfig(undefined).inline).toEqual([]);
  });

  it("completes a specialist stored with only the fields its template set", () => {
    // The Claude Code template's specialists carry a name, a description,
    // instructions and a step limit; opening Delegation on such an agent read
    // `capabilities` of one and took the whole page down.
    const stored = binding(SUBAGENTS_ID, {
      config: { inline: [{ name: "explore", description: "d", instructions: "i", max_steps: 40 }] },
    });

    const [specialist] = readSubagentsConfig(stored).inline;

    expect(specialist).toEqual({
      ...newSpecialist(),
      name: "explore",
      description: "d",
      instructions: "i",
      max_steps: 40,
    });
  });
});

describe("specialistNameError", () => {
  it("refuses a name the model cannot address", () => {
    expect(specialistNameError("")).toBe("specialistNameBlank");
  });

  it("refuses what a tool argument cannot carry", () => {
    expect(specialistNameError("research topics")).toBe("specialistNamePattern");
    expect(specialistNameError("a".repeat(65))).toBe("specialistNameTooLong");
  });

  it("accepts the shape the backend's pattern accepts", () => {
    expect(specialistNameError("summarise_3-bullets")).toBeNull();
  });
});

describe("delegationNameClashes", () => {
  it("names what a delegate and a specialist both answer to", () => {
    // The model addresses a subagent by name, so the second of two shadows the
    // first and is never reached.
    const clashes = delegationNameClashes(
      ["researcher"],
      [{ ...newSpecialist(), name: "researcher" }],
    );

    expect([...clashes]).toEqual(["researcher"]);
  });

  it("does not treat two unnamed specialists as a clash", () => {
    // Both are blank because neither has been filled in yet, which is a form in
    // progress rather than a spec that cannot publish - the blank name is
    // already refused on its own.
    const clashes = delegationNameClashes([], [newSpecialist(), newSpecialist()]);

    expect(clashes.size).toBe(0);
  });

  it("says nothing about names that are all different", () => {
    expect(delegationNameClashes(["a"], [{ ...newSpecialist(), name: "b" }]).size).toBe(0);
  });
});

describe("duplicateDelegateIds", () => {
  it("finds the agent pinned twice, which the spec itself refuses", () => {
    const twice = duplicateDelegateIds([
      { agent_id: "a1", agent_version_id: "v1" },
      { agent_id: "a1", agent_version_id: "v2" },
    ]);

    expect([...twice]).toEqual(["a1"]);
  });

  it("is empty for one pin each", () => {
    expect(
      duplicateDelegateIds([
        { agent_id: "a1", agent_version_id: "v1" },
        { agent_id: "a2", agent_version_id: "v1" },
      ]).size,
    ).toBe(0);
  });
});

/**
 * Where a pin stands against the delegate's own history.
 *
 * The most important thing this file computes: a pin is what keeps a delegate's
 * behaviour stable under a published parent, and the cost is that a fix to the
 * delegate does not arrive. Nothing else in the product would ever say so.
 */
describe("pinStatus", () => {
  it("says how many versions a pin is behind, and what the latest is", () => {
    const status = pinStatus([version(7), version(5), version(3)], "v3", "v7");

    expect(status).toEqual({ kind: "behind", version: 3, latest: 7, by: 4 });
  });

  it("recognises the pin that is already what the delegate publishes", () => {
    expect(pinStatus([version(2), version(1)], "v2", "v2")).toEqual({
      kind: "current",
      version: 2,
    });
  });

  it("calls a pin whose version is gone gone, because that fails the run", () => {
    // Never a quiet fall back to the current version: the reason to pin is that
    // nothing changes without a decision.
    expect(pinStatus([version(2)], "v1", "v2")).toEqual({ kind: "gone" });
  });

  it("will not call a pin gone when the history it read may be truncated", () => {
    // `list_versions` returns at most fifty, newest first. A pin older than
    // fifty publishes is absent from a complete-as-far-as-it-goes history, and
    // "deleted" and "off the end of the page" have different fixes.
    const full = Array.from({ length: VERSION_HISTORY_LIMIT }, (_, index) => version(index + 51));

    expect(pinStatus(full, "v1", "v100")).toEqual({ kind: "unknown" });
  });

  it("says nothing while the history has not been read", () => {
    expect(pinStatus([], "v1", "v2")).toEqual({ kind: "unknown" });
  });

  it("says nothing rather than guessing when the delegate publishes nothing", () => {
    // An agent unpublished since it was pinned has no current version to
    // compare against, and inventing one would report a stale pin as current.
    expect(pinStatus([version(1)], "v1", null)).toEqual({ kind: "unknown" });
  });
});
describe("capabilityConfigErrors", () => {
  const problem = (field: string) => ({ field, message: "Input should be <= 50" });

  it("keys a capability's own settings by the name its form renders", () => {
    // `SchemaForm` keys its errors by the bare field; the path is what says
    // which of the forms on the page that name belongs to.
    expect(
      capabilityConfigErrors([problem("capabilities.knowledge.config.default_top_k")], "knowledge"),
    ).toEqual({ default_top_k: "Input should be <= 50" });
  });

  it("leaves another capability's field alone", () => {
    // Every problem in a spec arrives in one flat list, and two capabilities
    // can hold a setting of the same name.
    expect(
      capabilityConfigErrors(
        [problem("capabilities.web_search.config.default_top_k")],
        "knowledge",
      ),
    ).toEqual({});
  });

  it("leaves a specialist's copy of the same capability alone", () => {
    // The Builder renders one form per specialist, configuring the same
    // capabilities as the parent - so the parent's card is not where a
    // delegate's mistake is marked.
    expect(
      capabilityConfigErrors(
        [problem("specialists.researcher.capabilities.knowledge.config.default_top_k")],
        "knowledge",
      ),
    ).toEqual({});
  });

  it("leaves a refusal about the whole blob to the problem list above the form", () => {
    // A rule about two settings at once names the config itself, and there is
    // no input to put that under.
    expect(capabilityConfigErrors([problem("capabilities.knowledge.config")], "knowledge")).toEqual(
      {},
    );
  });

  it("says nothing for the ordinary case, where no problem names an input", () => {
    expect(capabilityConfigErrors([], "knowledge")).toEqual({});
  });
});

describe("withResource", () => {
  it.each([
    ["skill", "skill_ids", SKILLS_ID],
    ["context", "context_ids", CONTEXT_ID],
    ["collection", "collection_ids", KNOWLEDGE_ID],
  ] as const)(
    "binds a %s and switches on the capability that reads it",
    (kind, field, capability) => {
      const bound = withResource(spec(), { kind, id: "r1" });

      expect(bound[field]).toEqual(["r1"]);
      expect(bound.capabilities.map((binding) => binding.id)).toContain(capability);
      expect(hasResource(bound, { kind, id: "r1" })).toBe(true);
    },
  );

  it("does not bind the same resource twice", () => {
    const once = withResource(spec(), { kind: "collection", id: "kb" });

    expect(withResource(once, { kind: "collection", id: "kb" }).collection_ids).toEqual(["kb"]);
    expect(hasResource(once, { kind: "skill", id: "kb" })).toBe(false);
  });

  it("binds one of the organization's MCP servers once, with every tool it allows", () => {
    const personal = {
      account: "personal" as const,
      catalog_key: "c1",
      allowed_tools: null,
      approval: "none" as const,
    };
    const bound = withResource({ ...spec(), mcp_servers: [personal] }, { kind: "mcp", id: "c1" });

    expect(bound.mcp_servers).toEqual([
      personal,
      { account: "organization", connection_id: "c1", allowed_tools: null, approval: "writes" },
    ]);
    expect(hasResource(bound, { kind: "mcp", id: "c1" })).toBe(true);
    expect(withResource(bound, { kind: "mcp", id: "c1" })).toBe(bound);
    // A personal binding to a service is not the organization's connection.
    expect(hasResource({ ...spec(), mcp_servers: [personal] }, { kind: "mcp", id: "c1" })).toBe(
      false,
    );
  });
});

describe("withVisuals", () => {
  const design = { id: "design", name: "visual-design" };

  it("brings the skill that teaches drawing, and the capability that reads it", () => {
    const updated = withVisuals(spec(), [{ id: "other", name: "code-review" }, design]);

    expect(updated.skill_ids).toEqual(["design"]);
    expect(updated.capabilities.map((entry) => entry.id)).toEqual([
      VISUALS_ID,
      CHARTS_ID,
      SKILLS_ID,
    ]);
  });

  it("binds nothing twice", () => {
    const updated = withVisuals(
      spec({ skill_ids: ["design"], capabilities: [binding(SKILLS_ID)] }),
      [design],
    );

    expect(updated.skill_ids).toEqual(["design"]);
    expect(updated.capabilities.map((entry) => entry.id)).toEqual([
      SKILLS_ID,
      VISUALS_ID,
      CHARTS_ID,
    ]);
  });

  it("leaves a charts binding the author switched off as it is", () => {
    const off = { ...binding(CHARTS_ID), enabled: false };
    const updated = withVisuals(spec({ capabilities: [off] }), []);

    expect(updated.capabilities).toEqual([off, expect.objectContaining({ id: VISUALS_ID })]);
  });

  it("still switches drawing on where the organization has no such skill", () => {
    const updated = withVisuals(spec({ skill_ids: ["x"] }), []);

    expect(updated.skill_ids).toEqual(["x"]);
    expect(updated.capabilities.map((entry) => entry.id)).toEqual([VISUALS_ID, CHARTS_ID]);
  });

  it("switches the Skills capability back on for a skill already bound", () => {
    const updated = withVisuals(spec({ skill_ids: [design.id] }), [design]);
    expect(updated.skill_ids).toEqual([design.id]);
    expect(updated.capabilities.find((binding) => binding.id === "skills")?.enabled).toBe(true);
  });
});

it("starts newly enabled computer use on an explicit sandbox without rewriting existing routing", () => {
  expect(withCapability([], "computer_use", true)[0]?.config).toEqual({
    desktop: "sandbox",
    session_lifetime: "conversation",
    session_idle_seconds: 900,
  });
  const legacy = { ...binding("computer_use"), config: { desktop: "auto" } };
  expect(withCapability([legacy], "computer_use", true)).toEqual([legacy]);
});

it("shows and saves the same retention default for a newly granted browser", () => {
  const expected = { session_lifetime: "conversation", session_idle_seconds: 900 };
  expect(unboundBinding("browser_use").config).toEqual(expected);
  expect(withCapability([], "browser_use", true)[0]?.config).toEqual(expected);
  const legacy = binding("browser_use");
  expect(withCapability([legacy], "browser_use", true)).toEqual([legacy]);
});

describe("withdrawn delegation sharing", () => {
  it.each(["removed", "disabled"] as const)(
    "withdraws only the %s capability in the same edit",
    (edit) => {
      const shared = binding("subagents", {
        config: {
          share_with_delegates: ["charts", "clock", "old-orphan"],
          max_depth: 2,
        },
      });
      const charts = binding("charts", { config: { format: "svg" }, approval: "required" });
      const before = [shared, charts, binding("clock")];
      const after =
        edit === "removed"
          ? withCapability(before, "charts", false)
          : withCapabilitySettings(before, { ...charts, enabled: false }, undefined);
      expect(after.find((item) => item.id === "subagents")?.config).toEqual({
        share_with_delegates: ["clock", "old-orphan"],
        max_depth: 2,
      });
      expect(shared.config.share_with_delegates).toEqual(["charts", "clock", "old-orphan"]);
      expect(
        withCapability(after, "charts", false).find((item) => item.id === "subagents")?.config,
      ).toEqual(after.find((item) => item.id === "subagents")?.config);
      if (edit === "disabled")
        expect(after.find((item) => item.id === "charts")).toEqual({ ...charts, enabled: false });
    },
  );

  it.each([undefined, null, "charts", 23])(
    "leaves malformed legacy sharing untouched when removing another binding (%j)",
    (share) => {
      const delegation = binding("subagents", { config: { share_with_delegates: share } });
      expect(withCapability([delegation, binding("clock")], "clock", false)).toEqual([delegation]);
      expect(readSubagentsConfig(delegation).share_with_delegates).toEqual([]);
    },
  );

  it("preserves explicit sharing across unrelated settings and re-enablement", () => {
    const delegation = binding("subagents", { config: { share_with_delegates: ["charts"] } });
    const charts = binding("charts");
    expect(
      withCapabilitySettings([delegation, charts], { ...charts, approval: "never" }, undefined)[0],
    ).toBe(delegation);
    expect(withCapability([delegation, charts], "charts", true)).toEqual([delegation, charts]);
    expect(withCapability([delegation, charts], "clock", false)).toEqual([delegation, charts]);
  });

  it("reads only unique string IDs without rewriting stored mixed JSON", () => {
    const delegation = binding("subagents", {
      config: { share_with_delegates: ["charts", null, "charts", 42, "old"] },
    });
    expect(readSubagentsConfig(delegation).share_with_delegates).toEqual(["charts", "old"]);
    expect(delegation.config.share_with_delegates).toEqual(["charts", null, "charts", 42, "old"]);
  });
});
