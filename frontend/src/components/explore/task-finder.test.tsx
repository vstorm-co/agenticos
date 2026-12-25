import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { CatalogItem } from "@/lib/explore";
import type { Agent } from "@/types/agents";
import { TaskFinder } from "./task-finder";

const ask = vi.hoisted(() => vi.fn());
vi.mock("@/hooks", () => ({ useAuth: () => ({ user: { full_name: "Ada Lovelace" } }) }));
vi.mock("@/hooks/use-ask-agenticos", () => ({ useAskAgenticOS: () => ask }));
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));

const visit = vi.fn();
const shortcuts = { pinned: [], recent: [], visit } as unknown as Parameters<
  typeof TaskFinder
>[0]["shortcuts"];

function entry(id: string, name: string, description: string, agent: Partial<Agent> = {}) {
  return {
    key: `agent:${id}`,
    name,
    description,
    departments: agent.my_departments ?? [],
    groups: [],
    organization: false,
    agent: { id, name, description, slug: id, ...agent },
  } as unknown as CatalogItem;
}

const items = [
  entry("hr", "Recruiter", "Writes job adverts."),
  entry("offers", "Offer assistant", "Compares supplier offers.", {
    my_departments: ["Finance"],
    starters: ["Compare the two offers I attach and list the differences"],
    starter_titles: {
      "Compare the two offers I attach and list the differences": "Compare two offers",
    },
  }),
];

beforeEach(() => vi.clearAllMocks());

it("recommends the person's own department first, each agent with its first message", async () => {
  render(<TaskFinder items={items} shortcuts={shortcuts} />);
  expect(screen.getByRole("heading", { name: "Recommended for Finance" })).toBeVisible();
  expect(
    screen.getAllByRole("listitem").map((item) => within(item).getByRole("heading").textContent),
  ).toEqual(["Offer assistant", "Recruiter"]);

  await userEvent.click(
    screen.getByRole("button", { name: "Offer assistant: Compare two offers" }),
  );
  expect(ask).toHaveBeenCalledExactlyOnceWith(
    "Compare the two offers I attach and list the differences",
    "offers",
  );
  expect(visit).toHaveBeenCalledExactlyOnceWith("agent:offers");
});

it("finds who does the task and takes the person's own words to them", async () => {
  render(<TaskFinder items={items} shortcuts={shortcuts} />);
  await userEvent.type(
    screen.getByRole("textbox", { name: "What do you want to get done, Ada?" }),
    "compare my offers{Enter}",
  );
  expect(screen.getByRole("heading", { name: "Can do this" })).toBeVisible();
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  await userEvent.click(within(screen.getByRole("listitem")).getByRole("button"));
  expect(ask).toHaveBeenCalledExactlyOnceWith("compare my offers", "offers");
});

it("says when nobody does it and hands the task to AgenticOS", async () => {
  render(<TaskFinder items={items} shortcuts={shortcuts} />);
  await userEvent.type(screen.getByRole("textbox"), "translate a contract{Enter}");
  expect(screen.getByRole("heading", { name: "No agent says it does this yet" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Ask AgenticOS" }));
  expect(ask).toHaveBeenCalledExactlyOnceWith("translate a contract");
});

it("asks nothing where there is no agent to use", () => {
  const { container } = render(<TaskFinder items={[]} shortcuts={shortcuts} />);
  expect(container).toBeEmptyDOMElement();
});
