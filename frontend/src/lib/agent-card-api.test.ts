import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/lib/api-client";
import { fetchAgentCard, type AgentCard } from "./agent-card-api";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn() } }));
const card: AgentCard = {
  id: "agent-1",
  slug: "support",
  name: "Support",
  description: null,
  kind: "agent",
  status: "published",
  current_version_id: "version-1",
  current_version: 1,
  can_run: true,
  can_edit: false,
  can_publish: false,
  can_view_configuration: false,
  has_avatar: false,
  avatar_color: null,
  categories: [],
  tags: [],
  starters: [],
};
beforeEach(() => vi.clearAllMocks());

describe("the public agent card boundary", () => {
  it("reads operational identity and explicit authority without requesting a spec", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(card);
    expect(await fetchAgentCard(card.id)).toEqual(card);
    expect(apiClient.get).toHaveBeenCalledExactlyOnceWith(`/agents/${card.id}/card`);
  });

  it.each(["can_run", "can_edit", "can_publish", "can_view_configuration"])(
    "refuses a missing %s flag rather than assuming authority",
    async (field) => {
      const payload: Record<string, unknown> = { ...card };
      delete payload[field];
      vi.mocked(apiClient.get).mockResolvedValue(payload);
      await expect(fetchAgentCard(card.id)).rejects.toThrow();
    },
  );

  it.each(["can_run", "can_edit", "can_publish", "can_view_configuration"])(
    "refuses a string %s flag rather than treating it as truthy",
    async (field) => {
      vi.mocked(apiClient.get).mockResolvedValue({ ...card, [field]: "false" });
      await expect(fetchAgentCard(card.id)).rejects.toThrow();
    },
  );
});
