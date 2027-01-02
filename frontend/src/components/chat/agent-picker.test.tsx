import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentPicker } from "./agent-picker";
import type { WorkflowRead } from "@/lib/workflows/types";
import type { Agent, AgentStatus } from "@/types/agents";

const listed = vi.fn<() => Agent[]>(() => []);
const selectedId = vi.fn<() => string | null>(() => null);
const defaultId = vi.fn<() => string | null>(() => null);
const select = vi.fn();
const setDefault = vi.fn();

const workflowsListed = vi.fn<() => WorkflowRead[]>(() => []);
const selectedWorkflowId = vi.fn<() => string | null>(() => null);
const selectWorkflow = vi.fn();
const mayRun = vi.fn(() => true);
const workflowsEnabled = vi.fn();
const knownRoutines = vi.fn<(agent: string | null) => object[]>(() => []);
const personalWatches = vi.fn<() => { agent_id: string }[]>(() => []);

vi.mock("@/hooks/use-triggers", () => ({
  useTriggers: (agent: string | null) => ({ triggers: knownRoutines(agent), error: null }),
}));
vi.mock("@/hooks/use-watches", () => ({
  useWatches: () => ({ watches: personalWatches(), error: null }),
}));

vi.mock("@/hooks", () => ({
  useAgents: () => ({
    agents: listed(),
    isLoading: loading,
    isFetching: loading || fetching,
    error: loadError,
    refetch,
  }),
  usePermissions: () => ({ can: () => mayRun() }),
  useWorkflows: ({ enabled }: { enabled: boolean }) => {
    workflowsEnabled(enabled);
    return { workflows: enabled ? workflowsListed() : [] };
  },
}));
vi.mock("@/stores", () => ({
  useAgentSelectionStore: (pick: (state: unknown) => unknown) =>
    pick({
      selectedAgentId: selectedId(),
      defaultAgentId: defaultId(),
      select,
      setDefault,
      selectedWorkflowId: selectedWorkflowId(),
      selectWorkflow,
    }),
  useConversationStore: (pick: (state: unknown) => unknown) =>
    pick({ currentConversationId: "c1" }),
}));

/** The page's query string - `?answerer=` hands over one agent. */
let search = "";
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(search) }));

let loading = false;
let loadError: Error | null = null;
const refetch = vi.fn();
/** A refetch in flight over data already on screen - the stale-while-revalidate window. */
let fetching = false;

const agent = (
  id: string,
  name: string,
  status: AgentStatus = "published",
  description: string | null = null,
): Agent => ({
  id,
  slug: name.toLowerCase(),
  name,
  description,
  status,
  visibility: "private",
  owner_user_id: null,
  current_version_id: status === "published" ? "v1" : null,
  can_run: true,
});

const PUBLISHED: Agent[] = [
  agent("a1", "Support", "published", "Answers customer questions."),
  agent("a2", "Sales"),
];

/** Opens the popover; every assertion below is about what is inside it. */
async function open(agents: Agent[] = PUBLISHED, selected: string | null = "a1") {
  listed.mockReturnValue(agents);
  selectedId.mockReturnValue(selected);
  render(<AgentPicker />);
  await userEvent.click(screen.getByRole("button", { name: /^Agent:/ }));
}

beforeEach(() => {
  vi.clearAllMocks();
  // clearAllMocks does not undo mockReturnValue - reset the default star
  // explicitly so one test's default does not leak into the next.
  defaultId.mockReturnValue(null);
  knownRoutines.mockReturnValue([]);
  personalWatches.mockReturnValue([]);
  loading = false;
  loadError = null;
  fetching = false;
});

describe("the chat's agent picker", () => {
  it("offers a retry instead of reporting an empty list after a load failure", async () => {
    loadError = new Error("Offline");
    await open([], "thread-agent");
    expect(screen.getByRole("status")).toHaveTextContent("Could not load agents");
    expect(screen.queryByText(/No published agents yet/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledOnce();
    expect(select).not.toHaveBeenCalled();
  });

  it("does not replace a thread agent with a stale fallback on refresh failure", async () => {
    loadError = new Error("Offline");
    await open(PUBLISHED, "thread-agent");
    expect(select).not.toHaveBeenCalled();
    expect(screen.getByText("Support")).toBeVisible();
  });

  it("skips published agents without run access", async () => {
    await open([{ ...agent("denied", "Denied"), can_run: false }, ...PUBLISHED], null);
    expect(screen.queryByText("Denied")).not.toBeInTheDocument();
    expect(select).toHaveBeenCalledWith("a1");
  });

  it("names the agent on the trigger, so it is readable without opening", async () => {
    // It was a tab inside a settings popover: the most consequential choice in
    // the conversation, two clicks away and invisible until you got there.
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue("a1");

    render(<AgentPicker />);

    expect(screen.getByRole("button", { name: "Agent: Support" })).toBeInTheDocument();
  });

  it("shows the agent's face on the trigger", () => {
    // Radix only swaps in the <img> once the image has loaded, which jsdom
    // never does - so what is assertable here is that the avatar mounted for
    // this agent on the trigger.
    listed.mockReturnValue([{ ...PUBLISHED[0]!, has_avatar: true }]);
    selectedId.mockReturnValue("a1");

    render(<AgentPicker />);

    const trigger = screen.getByRole("button", { name: "Agent: Support" });
    expect(trigger.querySelector('[data-agent-avatar="a1"]')).not.toBeNull();
  });

  it("counts routines and watches for the current agent and opens their filtered list", async () => {
    knownRoutines.mockImplementation((id) => (id === "a1" ? [{}] : []));
    personalWatches.mockReturnValue([{ agent_id: "a1" }, { agent_id: "a2" }]);
    await open();

    expect(screen.getByRole("button", { name: "Agent: Support" })).toHaveAttribute(
      "aria-description",
      "2 routines",
    );
    expect(screen.getByRole("link", { name: "2 routines" })).toHaveAttribute(
      "href",
      "/routines?agent=a1",
    );
    knownRoutines.mockReset().mockReturnValue([]);
  });

  it("does not offer a general assistant - only the published agents", async () => {
    // The chat runs the organization's agents, and nothing else. A row for
    // "no agent" would be an offer the backend cannot honestly serve.
    await open();

    expect(screen.queryByText(/General assistant/)).not.toBeInTheDocument();
    const options = screen.getAllByRole("radio");
    expect(options).toHaveLength(2);
    expect(options[0]).toHaveAccessibleName(/Support/);
    expect(options[1]).toHaveAccessibleName(/Sales/);
  });

  it("lists agents by face and name, without a description cut mid-word", async () => {
    await open();

    expect(screen.queryByText("Answers customer questions.")).not.toBeInTheDocument();
  });

  it("resolves an empty selection to the first published agent", async () => {
    // The store starts at null (or points at an agent that was unpublished);
    // the composer must never send into a void, so the picker claims the
    // first published agent as soon as the list arrives.
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue(null);

    render(<AgentPicker />);

    expect(select).toHaveBeenCalledWith("a1");
  });

  it("resolves an empty selection to the starred default, not the first agent", async () => {
    // The default exists precisely so a fresh browser or a new chat does not
    // land on whoever happens to be first in the list.
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue(null);
    defaultId.mockReturnValue("a2");

    render(<AgentPicker />);

    expect(select).toHaveBeenCalledWith("a2");
  });

  it("ignores a starred default that is no longer published", async () => {
    // An unpublished default cannot answer; falling back to the first
    // published agent keeps the composer addressed to someone real.
    listed.mockReturnValue([agent("d1", "Half-built", "draft"), ...PUBLISHED]);
    selectedId.mockReturnValue(null);
    defaultId.mockReturnValue("d1");

    render(<AgentPicker />);

    expect(select).toHaveBeenCalledWith("a1");
  });

  it("stars an agent as default without selecting it", async () => {
    await open(PUBLISHED, "a1");

    await userEvent.click(screen.getByRole("button", { name: "Set Sales as default agent" }));

    expect(setDefault).toHaveBeenCalledWith("a2");
    expect(select).not.toHaveBeenCalled();
  });

  it("unstars the current default", async () => {
    defaultId.mockReturnValue("a2");
    await open(PUBLISHED, "a1");

    await userEvent.click(screen.getByRole("button", { name: "Unset Sales as default agent" }));

    expect(setDefault).toHaveBeenCalledWith(null);
  });

  it("labels the default agent in the list", async () => {
    defaultId.mockReturnValue("a2");
    await open(PUBLISHED, "a1");

    expect(screen.getByText("Default")).toBeInTheDocument();
  });

  it("does not auto-select while the list is still loading", async () => {
    // An empty list mid-flight is not "nothing published" - claiming an agent
    // from it would overwrite a valid stored selection with nothing.
    loading = true;
    listed.mockReturnValue([]);
    selectedId.mockReturnValue(null);

    render(<AgentPicker />);

    expect(select).not.toHaveBeenCalled();
  });

  it("does not replace a selection the list has not caught up with", async () => {
    // The Builder's "Open in chat" selects an agent and navigates. If that agent
    // was published a moment ago, the list this render sees is the previous one
    // being revalidated - so the id resolves to nothing, and falling back here
    // would hand the conversation to a different agent than the one asked for.
    fetching = true;
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue("a9-just-published");

    render(<AgentPicker />);

    expect(select).not.toHaveBeenCalled();
  });

  it("still fills in an empty choice while the list is being revalidated", async () => {
    // The guard above is about *replacing* a choice. Having made none is the
    // ordinary first visit, and leaving the composer addressed to nobody
    // through every background refetch is not a fix for anything.
    fetching = true;
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue(null);

    render(<AgentPicker />);

    expect(select).toHaveBeenCalledWith("a1");
  });

  it("marks the selected agent and only that one", async () => {
    await open(PUBLISHED, "a2");

    const [support, sales] = screen.getAllByRole("radio");
    expect(support).toHaveAttribute("aria-checked", "false");
    expect(sales).toHaveAttribute("aria-checked", "true");
  });

  it("reports the agent that was picked", async () => {
    await open(PUBLISHED, "a2");

    await userEvent.click(screen.getByText("Support"));

    expect(select).toHaveBeenCalledWith("a1");
  });

  it("opens straight onto the agents, with no footnote over them", async () => {
    // A line about when a switch takes effect sat above the list; the owner
    // called it redundant, and the list is what the menu is for.
    await open();

    expect(screen.queryByText(/Applies from your next message/)).toBeNull();
    expect(screen.queryByText(/Who answers this conversation/)).toBeNull();
  });

  it("offers neither a draft nor an archived agent", async () => {
    // Neither has a published version, so the backend refuses to run one.
    // Listing it here would turn the picker into a trap.
    await open([
      agent("d1", "Half-built", "draft"),
      agent("r1", "Retired", "archived"),
      ...PUBLISHED,
    ]);

    expect(screen.queryByText("Half-built")).not.toBeInTheDocument();
    expect(screen.queryByText("Retired")).not.toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(2);
  });

  it("offers nothing when nothing has been published", async () => {
    await open([], null);

    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(screen.getByText(/No published agents yet/)).toBeInTheDocument();
  });

  it("does not claim there is nothing published while the list is still loading", async () => {
    loading = true;

    listed.mockReturnValue([]);
    selectedId.mockReturnValue(null);
    render(<AgentPicker />);
    expect(screen.queryByText(/No published agents yet/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Loading…" })).toBeDisabled();
  });
});

const workflow = (id: string, name: string, overrides: Partial<WorkflowRead> = {}) =>
  ({
    id,
    name,
    description: null,
    status: "published",
    current_version_id: "v1",
    live_trigger: "trigger.chat",
    ...overrides,
  }) as WorkflowRead;

describe("workflows in the chat's picker", () => {
  beforeEach(() => {
    workflowsListed.mockReturnValue([
      workflow("w1", "Lead triage", { description: "Scores new leads." }),
      workflow("w2", "Drafted", { current_version_id: null }),
      workflow("w3", "Retired", { status: "archived" }),
      // Live, but it starts from a webhook: the chat's door does not run it.
      workflow("w4", "Inbound", { live_trigger: "trigger.webhook" }),
    ]);
    selectedWorkflowId.mockReturnValue(null);
    mayRun.mockReturnValue(true);
  });

  it("offers the workflows with a live version, and hands the chat to one", async () => {
    await open();
    const group = screen.getByRole("radiogroup", { name: "Workflows" });
    expect(group.textContent).toContain("Lead triage");
    // Names only: a description was cut mid-word in a popover this narrow.
    expect(group.textContent).not.toContain("Scores new leads.");
    expect(group.textContent).not.toContain("Drafted");
    expect(group.textContent).not.toContain("Retired");
    expect(group.textContent).not.toContain("Inbound");
    await userEvent.click(screen.getByRole("radio", { name: /Lead triage/ }));
    expect(selectWorkflow).toHaveBeenCalledWith("w1");
  });

  it("finds runnable workflows in the phone sheet and clears search before dismissing", async () => {
    listed.mockReturnValue(
      Array.from({ length: 7 }, (_, index) => agent(String(index), `Agent ${index}`)),
    );
    selectedId.mockReturnValue("0");
    const onOpenChange = vi.fn();
    render(
      <AgentPicker
        header={{
          title: "New chat",
          label: "Chat controls",
          attention: false,
          open: true,
          onOpenChange,
          actions: <span>Conversation actions</span>,
        }}
      />,
    );
    const searchBox = screen.getByPlaceholderText("Search");
    await userEvent.type(searchBox, "new leads");
    expect(screen.getAllByRole("radio")).toHaveLength(1);
    expect(screen.queryByText("No matches")).not.toBeInTheDocument();
    expect(screen.getByText("Conversation actions")).not.toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(screen.getByText("Conversation actions")).toBeVisible();
    await userEvent.type(searchBox, "Inbound");
    expect(screen.getByText("No matches")).toBeVisible();
    await userEvent.clear(searchBox);
    await userEvent.type(searchBox, "triage{ArrowDown}");
    expect(screen.getByRole("radio", { name: "Lead triage" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(selectWorkflow).toHaveBeenCalledWith("w1");
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });

  it("names the workflow on the trigger once it answers, and unmarks the agent", async () => {
    selectedWorkflowId.mockReturnValue("w1");
    await open();
    expect(screen.getByRole("button", { name: "Agent: Lead triage" })).toBeTruthy();
    expect(screen.getByRole("radio", { name: /Lead triage/ }).getAttribute("aria-checked")).toBe(
      "true",
    );
    expect(screen.getByRole("radio", { name: /Support/ }).getAttribute("aria-checked")).toBe(
      "false",
    );
  });

  it("asks for no workflows when the member may not run them", async () => {
    mayRun.mockReturnValue(false);
    await open();
    expect(workflowsEnabled).toHaveBeenLastCalledWith(false);
    expect(screen.queryByRole("radiogroup", { name: "Workflows" })).toBeNull();
  });
});

describe("a link asking for one agent", () => {
  beforeEach(() => {
    search = "";
  });

  it("selects the agent a link names by its handle, over the default", async () => {
    search = "answerer=sales";
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue(null);
    render(<AgentPicker />);

    await waitFor(() => expect(select).toHaveBeenLastCalledWith("a2"));
  });

  it("accepts an id, and ignores an agent nobody may run here", async () => {
    search = "answerer=a1";
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue("a2");
    const { unmount } = render(<AgentPicker />);
    await waitFor(() => expect(select).toHaveBeenCalledWith("a1"));
    unmount();

    select.mockClear();
    search = "answerer=ghost";
    render(<AgentPicker />);
    expect(select).not.toHaveBeenCalled();
  });

  it("leaves the answering agent alone when history is filtered by another agent", () => {
    search = "agent=a1";
    listed.mockReturnValue(PUBLISHED);
    selectedId.mockReturnValue("a2");
    render(<AgentPicker />);
    expect(select).not.toHaveBeenCalled();
  });
});

it("opens without focusing a clipped agent outline and supports deliberate keyboard navigation", async () => {
  await open();
  expect(screen.getByRole("radiogroup")).toHaveFocus();
  await userEvent.keyboard("{ArrowDown}");
  expect(screen.getByRole("radio", { name: /Support/ })).toHaveFocus();
  await userEvent.keyboard("{End}");
  expect(screen.getByRole("radio", { name: /Sales/ })).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(select).toHaveBeenCalledWith("a2");
  await userEvent.keyboard("{Escape}");
  expect(screen.getByRole("button", { name: /^Agent:/ })).toHaveFocus();
});

it("keeps demo icons and choose-agent text off the loading trigger", () => {
  loading = true;
  listed.mockReturnValue([]);
  selectedId.mockReturnValue(null);
  render(<AgentPicker />);
  const trigger = screen.getByRole("button", { name: "Loading…" });
  expect(trigger).toBeDisabled();
  expect(trigger).toHaveAttribute("aria-busy", "true");
  expect(trigger.querySelector(".lucide-bot")).toBeNull();
  expect(screen.getByTestId("agent-picker-loading-icon")).toBeVisible();
  expect(screen.getByTestId("agent-picker-loading-name")).toBeVisible();
});

it("defaults to the authentic AgenticOS even before a model is connected", async () => {
  const starter = {
    ...agent("starter", "AgenticOS", "draft"),
    is_starter: true,
    setup_required: true,
  };
  listed.mockReturnValue([agent("architect", "Architect"), starter]);
  selectedId.mockReturnValue(null);
  render(<AgentPicker />);
  await waitFor(() => expect(select).toHaveBeenCalledWith("starter"));
});
it("does not offer a setup draft without its run permission", () => {
  listed.mockReturnValue([
    {
      ...agent("starter", "AgenticOS", "draft"),
      is_starter: true,
      setup_required: true,
      can_run: false,
    },
  ]);
  selectedId.mockReturnValue(null);
  render(<AgentPicker />);
  expect(select).not.toHaveBeenCalled();
});

it("searches descriptions and departments without changing selection", async () => {
  await open([
    {
      ...agent("a1", "Support", "published", "Answers customer questions."),
      my_departments: ["Service"],
    },
    agent("a2", "Sales"),
  ]);
  const input = screen.getByPlaceholderText("Search agents");
  await userEvent.type(input, "customer");
  expect(screen.getAllByRole("radio")).toHaveLength(1);
  expect(screen.getByRole("radio", { name: /Support/ })).toBeVisible();
  await userEvent.clear(input);
  expect(screen.queryByRole("combobox")).toBeNull();
  await userEvent.type(input, "service");
  expect(screen.getAllByRole("radio")).toHaveLength(1);
  expect(select).not.toHaveBeenCalled();
});

it("previews the answerer in the phone title and closes after choosing another agent", async () => {
  listed.mockReturnValue(PUBLISHED);
  selectedId.mockReturnValue("a1");
  const onOpenChange = vi.fn();
  const header = {
    title: "New chat",
    label: "Chat controls",
    attention: false,
    open: false,
    onOpenChange,
    actions: <span>Conversation actions</span>,
  };
  const { rerender } = render(<AgentPicker header={header} />);
  const trigger = screen.getByRole("button", { name: "Support · Chat controls" });
  expect(trigger).toHaveTextContent(/^Support$/);
  await userEvent.click(trigger);
  expect(onOpenChange).toHaveBeenLastCalledWith(true);
  rerender(<AgentPicker header={{ ...header, open: true }} />);
  expect(screen.getByText("Conversation actions")).toBeVisible();
  await userEvent.click(screen.getByRole("radio", { name: /Sales/ }));
  expect(select).toHaveBeenCalledWith("a2");
  expect(onOpenChange).toHaveBeenLastCalledWith(false);
});
