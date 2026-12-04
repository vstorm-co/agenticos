import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  ConversationFilters,
  DEFAULT_SORT,
  isConversationSort,
  splitSort,
} from "./conversation-filters";
import type { Agent } from "@/types/agents";

const listedAgents = vi.fn<() => Partial<Agent>[]>(() => []);

vi.mock("@/hooks", () => ({
  useAgents: () => ({ agents: listedAgents() }),
}));
vi.mock("@/components/agents/agent-avatar", () => ({
  AgentAvatar: ({ name }: { name: string }) => <span data-testid="avatar">{name}</span>,
}));

function mount(props: Partial<Parameters<typeof ConversationFilters>[0]> = {}) {
  const onAgentChange = vi.fn();
  const onSortChange = vi.fn();
  const onHideApiChange = vi.fn();
  const onViewChange = vi.fn();
  const onGroupedChange = vi.fn();
  render(
    <ConversationFilters
      view="active"
      onViewChange={onViewChange}
      agentId={null}
      onAgentChange={onAgentChange}
      sort={DEFAULT_SORT}
      onSortChange={onSortChange}
      hideApi={false}
      onHideApiChange={onHideApiChange}
      grouped
      onGroupedChange={onGroupedChange}
      {...props}
    />,
  );
  return { onAgentChange, onSortChange, onHideApiChange, onViewChange, onGroupedChange };
}

/** Everything but the search sits behind one button. */
async function openFilters() {
  await userEvent.click(screen.getByRole("button", { name: "Filter and sort" }));
}

describe("the sort value", () => {
  it("splits into the two parameters the route takes", () => {
    expect(splitSort("title:asc")).toEqual({ sortBy: "title", sortDir: "asc" });
  });

  it.each(["updated_at:desc", "updated_at:asc", "created_at:desc", "title:asc", "title:desc"])(
    "recognises %s as one it offers",
    (sort) => {
      expect(isConversationSort(sort)).toBe(true);
    },
  );

  it.each([
    // The admin listing sorts by these two, and this one may not: neither
    // column is on this page, and the route answers 422 for both.
    ["owner"],
    ["messages"],
    // A shape the sidebar never writes, from a hand-edited URL.
    ["title"],
    ["title:sideways"],
    [null],
  ])("refuses %s, so a hand-typed URL falls back rather than 422s", (sort) => {
    expect(isConversationSort(sort)).toBe(false);
  });
});

describe("the filter bar", () => {
  it("marks a narrowed list in the icon button's own corner", () => {
    mount({ compact: true, agentId: "a1" });
    const button = screen.getByRole("button", { name: "Filter and sort" });
    expect(button).toContainElement(screen.getByTestId("filters-narrowed"));
    expect(screen.getByTestId("filters-narrowed")).toHaveClass("absolute", "top-1.5", "right-1.5");
  });

  it("offers every agent the caller may see, retired ones included", async () => {
    // A thread answered by an agent that has since been archived is exactly the
    // one somebody comes to this filter looking for.
    listedAgents.mockReturnValue([
      { id: "a-1", slug: "analyst", name: "Analyst" },
      { id: "a-2", slug: "retired-support", name: "Retired support" },
    ]);
    mount();
    await openFilters();

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));

    expect(screen.getByRole("option", { name: /Analyst/ })).toBeVisible();
    expect(screen.getByRole("option", { name: /Retired support/ })).toBeVisible();
  });

  it("hands back the chosen agent's id", async () => {
    listedAgents.mockReturnValue([{ id: "a-1", slug: "analyst", name: "Analyst" }]);
    const { onAgentChange } = mount();
    await openFilters();

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: /Analyst/ }));

    expect(onAgentChange).toHaveBeenCalledWith("a-1");
  });

  it("hands back null for all of them, rather than the sentinel it renders", async () => {
    // A `Select` cannot hold an empty value, so "every agent" is the string
    // `all` on screen and the absence of a filter everywhere else.
    listedAgents.mockReturnValue([{ id: "a-1", slug: "analyst", name: "Analyst" }]);
    const { onAgentChange } = mount({ agentId: "a-1" });
    await openFilters();

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: "All agents" }));

    expect(onAgentChange).toHaveBeenCalledWith(null);
  });

  it("says what the agent filter means, only while one is applied", async () => {
    listedAgents.mockReturnValue([{ id: "a-1", slug: "analyst", name: "Analyst" }]);
    mount();
    await openFilters();
    expect(screen.queryByText("Threads this agent answered in")).not.toBeInTheDocument();
  });

  it("says so beside the picker once an agent narrows the list", async () => {
    listedAgents.mockReturnValue([{ id: "a-1", slug: "analyst", name: "Analyst" }]);
    mount({ agentId: "a-1" });
    await openFilters();
    expect(screen.getByText("Threads this agent answered in")).toBeVisible();
  });

  it("marks its button when the ordering differs from the default", () => {
    mount({ hideApi: true, sort: "title:asc" });
    const button = screen.getByRole("button", { name: "Filter and sort" });
    expect(button.querySelector("span[aria-hidden]")).not.toBeNull();
  });

  it("leaves its button unmarked with the default API conversations hidden", () => {
    mount({ hideApi: true });
    const button = screen.getByRole("button", { name: "Filter and sort" });
    expect(button.querySelector("span[aria-hidden]")).toBeNull();
  });

  it("switches to the archive from behind the button", async () => {
    const { onViewChange } = mount();
    await openFilters();
    await userEvent.click(screen.getByRole("radio", { name: "Archived" }));
    expect(onViewChange).toHaveBeenCalledWith("archived");
  });

  it("hands back a sort the route will accept", async () => {
    const { onSortChange } = mount();
    await openFilters();

    await userEvent.click(screen.getByRole("combobox", { name: "Sort" }));
    await userEvent.click(screen.getByRole("option", { name: "Title A–Z" }));

    expect(onSortChange).toHaveBeenCalledWith("title:asc");
    expect(isConversationSort(onSortChange.mock.calls[0]?.[0])).toBe(true);
  });
});

describe("conversations opened over the API (#2122)", () => {
  it("hides them with one switch", async () => {
    const { onHideApiChange } = mount();
    await openFilters();
    const toggle = screen.getByRole("switch", { name: "Hide conversations opened over the API" });

    expect(toggle).toHaveAttribute("aria-checked", "false");
    await userEvent.click(toggle);
    expect(onHideApiChange).toHaveBeenCalledWith(true);
  });

  it("shows them again from the switched-on state", async () => {
    const { onHideApiChange } = mount({ hideApi: true });
    await openFilters();

    await userEvent.click(
      screen.getByRole("switch", { name: "Hide conversations opened over the API" }),
    );
    expect(onHideApiChange).toHaveBeenCalledWith(false);
  });
});

it("opens a compact header filter below the trigger rather than outside a phone sheet", async () => {
  mount({ compact: true });
  const trigger = screen.getByRole("button", { name: "Filter and sort" });
  expect(trigger).not.toHaveTextContent("Filter and sort");
  await userEvent.click(trigger);
  expect(screen.getByRole("dialog", { name: "Filter and sort" })).toHaveAttribute(
    "data-side",
    "bottom",
  );
});

it("moves between active and archived with one keyboard radio-group stop", async () => {
  const { onViewChange } = mount();
  await openFilters();
  const active = screen.getByRole("radio", { name: "Active" });
  active.focus();
  await userEvent.keyboard("{ArrowRight}");
  expect(onViewChange).toHaveBeenCalledWith("archived");
  expect(screen.getByRole("radio", { name: "Archived" })).toHaveFocus();
});

describe("the list's layout", () => {
  it("switches between project bands and one recency list from the same popover", async () => {
    const { onGroupedChange } = mount();
    await openFilters();
    await userEvent.click(screen.getByRole("switch", { name: "Group chats by project" }));
    expect(onGroupedChange).toHaveBeenCalledWith(false);
  });
});

describe("the status filter", () => {
  it("narrows to one status, to chats without one, or back to every chat", async () => {
    const onWorkStatusChange = vi.fn();
    mount({ workStatus: "done", onWorkStatusChange });
    await openFilters();

    const status = screen.getByRole("combobox", { name: "Status" });
    expect(status).toHaveTextContent("Done");
    await userEvent.click(status);
    await userEvent.click(screen.getByRole("option", { name: "No status" }));
    expect(onWorkStatusChange).toHaveBeenLastCalledWith("none");

    await userEvent.click(status);
    await userEvent.click(screen.getByRole("option", { name: "All statuses" }));
    expect(onWorkStatusChange).toHaveBeenLastCalledWith(null);
  });

  it("is left out where the list cannot filter by status", async () => {
    mount();
    await openFilters();

    expect(screen.queryByRole("combobox", { name: "Status" })).not.toBeInTheDocument();
  });
});
