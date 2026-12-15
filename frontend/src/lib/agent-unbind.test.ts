import { beforeEach, describe, expect, it, vi } from "vitest";

import { removeFromDraft, withoutArchived } from "./agent-unbind";
import { apiClient } from "./api-client";
import { SUBAGENTS_ID } from "./agent-spec";
import type { AgentSpec } from "@/types/agents";

vi.mock("./api-client", () => ({ apiClient: { get: vi.fn(), put: vi.fn() } }));

function spec(overrides: Partial<AgentSpec> = {}): AgentSpec {
  return {
    name: "Support",
    skill_ids: ["s1", "s2"],
    skill_bindings: [{ skill_id: "s1", fork_id: "f1" }],
    collection_ids: ["k1", "k2"],
    mcp_servers: [
      { account: "organization", connection_id: "m1" },
      { account: "organization", connection_id: "m2" },
    ],
    capabilities: [
      {
        id: SUBAGENTS_ID,
        config: {
          inline: [
            { skill_ids: ["s1"], skill_bindings: [{ skill_id: "s1" }], collection_ids: ["k1"] },
            { skill_ids: ["s2"] },
          ],
        },
      },
    ],
    ...overrides,
  } as AgentSpec;
}

describe("withoutArchived", () => {
  it("takes a skill out of the agent and every specialist holding it", () => {
    const change = withoutArchived(spec(), { type: "skill", id: "s1" });

    expect(change.skill_ids).toEqual(["s2"]);
    expect(change.skill_bindings).toEqual([]);
    expect(change.capabilities?.[0]?.config.inline).toEqual([
      { skill_ids: [], skill_bindings: [], collection_ids: ["k1"] },
      { skill_ids: ["s2"] },
    ]);
  });

  it("reaches a specialist that binds the skill only through a fork, past other capabilities", () => {
    const forked = spec({
      capabilities: [
        { id: "web_search", config: {} },
        { id: SUBAGENTS_ID, config: { inline: [{ skill_bindings: [{ skill_id: "s1" }] }] } },
      ],
    } as Partial<AgentSpec>);

    const change = withoutArchived(forked, { type: "skill", id: "s1" });

    expect(change.capabilities).toEqual([
      { id: "web_search", config: {} },
      { id: SUBAGENTS_ID, config: { inline: [{ skill_ids: [], skill_bindings: [] }] } },
    ]);
  });

  it("takes a knowledge base out of the agent and its specialists", () => {
    const change = withoutArchived(spec(), { type: "knowledge_base", id: "k1" });

    expect(change.collection_ids).toEqual(["k2"]);
    expect(change.capabilities?.[0]?.config.inline).toEqual([
      { skill_ids: ["s1"], skill_bindings: [{ skill_id: "s1" }], collection_ids: [] },
      { skill_ids: ["s2"] },
    ]);
  });

  it("leaves the specialists alone when none holds the resource", () => {
    expect(withoutArchived(spec(), { type: "knowledge_base", id: "k2" })).toEqual({
      collection_ids: ["k1"],
    });
  });

  it("takes an organization MCP server out of the agent's servers", () => {
    expect(withoutArchived(spec(), { type: "mcp_connection", id: "m1" })).toEqual({
      mcp_servers: [{ account: "organization", connection_id: "m2" }],
    });
  });
});

describe("removeFromDraft", () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockReset();
    vi.mocked(apiClient.put).mockReset().mockResolvedValue({});
  });

  it("saves the draft without the resource, against the revision it read", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      draft_spec: spec({ capabilities: [] }),
      draft_revision: "abc",
    });

    await removeFromDraft("a1", { type: "mcp_connection", id: "m2" });

    expect(apiClient.get).toHaveBeenCalledWith("/agents/a1");
    expect(apiClient.put).toHaveBeenCalledWith("/agents/a1/draft", {
      spec: {
        ...spec({ capabilities: [] }),
        mcp_servers: [{ account: "organization", connection_id: "m1" }],
      },
      expected_revision: "abc",
    });
  });
});
