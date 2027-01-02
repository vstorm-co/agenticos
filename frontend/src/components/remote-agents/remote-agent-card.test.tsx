import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { RemoteAgentCard } from "@/components/remote-agents/remote-agent-card";
import { chooseRowAction } from "@/test-utils/row-actions";
import type { ExternalAgent } from "@/types/external-agents";

const AGENT: ExternalAgent = {
  id: "x1",
  slug: "customs",
  name: "Customs desk",
  description: "Classifies goods",
  card_url: "https://partner.example/card",
  endpoint_url: "https://partner.example/a2a",
  secret_id: "s1",
  skills: ["Tariffs", "Origin", "Permits", "Duties", "Quotas"].map((name) => ({
    id: name,
    name,
    description: `About ${name}`,
    tags: [],
  })),
  can_manage: true,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: null,
};

it("names where the work goes, three skills and how many more there are", () => {
  render(
    <RemoteAgentCard
      agent={{ ...AGENT, can_manage: false }}
      host="partner.example"
      refreshing={false}
      onRefresh={vi.fn()}
      onRemove={vi.fn()}
    />,
  );
  expect(screen.getByText(/partner\.example/)).toBeInTheDocument();
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Tariffs",
    "Origin",
    "Permits",
    "+2",
  ]);
  expect(screen.getByTitle("Duties, Quotas")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

it("lets whoever manages it refresh or remove it from the card", async () => {
  const onRefresh = vi.fn();
  const onRemove = vi.fn();
  render(
    <RemoteAgentCard
      agent={AGENT}
      host="partner.example"
      refreshing={false}
      onRefresh={onRefresh}
      onRemove={onRemove}
    />,
  );
  await chooseRowAction("Customs desk", "Read the card again");
  await chooseRowAction("Customs desk", "Remove");
  expect(onRefresh).toHaveBeenCalledOnce();
  expect(onRemove).toHaveBeenCalledOnce();
});

it("does not repeat its own name as a skill", () => {
  render(
    <RemoteAgentCard
      agent={{
        ...AGENT,
        skills: [{ id: "self", name: AGENT.name, description: "The whole desk" }],
      }}
      host="partner.example"
      refreshing={false}
      onRefresh={vi.fn()}
      onRemove={vi.fn()}
    />,
  );
  expect(screen.getAllByText(AGENT.name)).toHaveLength(1);
});
