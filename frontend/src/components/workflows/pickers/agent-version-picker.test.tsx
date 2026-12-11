import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentVersionPicker, type AgentVersionRef } from "./agent-version-picker";

const useAgentsMock = vi.fn();
const useAllAgentVersionsMock = vi.fn();

vi.mock("@/hooks", () => ({
  useAgents: () => useAgentsMock(),
  useAllAgentVersions: (agentId: string | null) => useAllAgentVersionsMock(agentId),
}));

const AGENTS = [
  {
    id: "a1",
    slug: "support",
    name: "Support",
    description: "Answers tickets",
    current_version_id: "v2",
  },
  { id: "a2", slug: "billing", name: "Billing", description: null, current_version_id: null },
];
const VERSIONS = [
  { id: "v1", version: 1, note: null },
  { id: "v2", version: 2, note: "Shorter answers", created_at: "2026-09-30T10:00:00Z" },
];

beforeEach(() => {
  vi.clearAllMocks();
  useAgentsMock.mockReturnValue({ agents: AGENTS, isLoading: false });
  useAllAgentVersionsMock.mockReturnValue({ versions: VERSIONS, isLoading: false });
});

function mount(value: AgentVersionRef, props: Partial<{ disabled: boolean; error: string }> = {}) {
  const onChange = vi.fn();
  render(<AgentVersionPicker value={value} onChange={onChange} {...props} />);
  return onChange;
}

describe("AgentVersionPicker", () => {
  it("shows each agent's face and description, and which version is live", async () => {
    mount({ agent_id: "a1", version_id: "v1" });

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    expect(screen.getByRole("option", { name: /Support/ })).toHaveTextContent("Answers tickets");
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    const live = screen.getByRole("option", { name: /Version 2/ });
    expect(live).toHaveTextContent("Live");
    expect(live).toHaveTextContent("Shorter answers");
    expect(screen.getByRole("option", { name: /Version 1/ })).not.toHaveTextContent("Live");
  });

  it("choosing an agent clears the pinned version", async () => {
    const onChange = mount({ agent_id: "a1", version_id: "v1" });

    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: "Billing" }));

    expect(onChange).toHaveBeenCalledWith({ agent_id: "a2", version_id: null });
  });

  it("pins the published version when choosing an agent", async () => {
    const onChange = mount({ agent_id: "a2", version_id: null });
    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: /Support/ }));
    expect(onChange).toHaveBeenCalledWith({ agent_id: "a1", version_id: "v2" });
  });
  it("repairs a missing version only when requested", async () => {
    const onChange = mount({ agent_id: "a1", version_id: null });
    expect(onChange).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Use published version" }));
    expect(onChange).toHaveBeenCalledWith({ agent_id: "a1", version_id: "v2" });
  });
  it("pins the chosen version of the chosen agent", async () => {
    const onChange = mount({ agent_id: "a1", version_id: null });

    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    await userEvent.click(screen.getByRole("option", { name: /^Version 2/ }));

    expect(onChange).toHaveBeenCalledWith({ agent_id: "a1", version_id: "v2" });
  });

  it("offers the live version first and writes a live pin without a version", async () => {
    const onChange = mount({ agent_id: "a1", version_id: "v1" });
    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    const options = screen.getAllByRole("option");
    expect(options[0]).toHaveTextContent("Always the live version");
    await userEvent.click(options[0] as HTMLElement);
    expect(onChange).toHaveBeenCalledWith({ agent_id: "a1", follow_live: true });
    expect(onChange.mock.calls[0]?.[0]).not.toHaveProperty("version_id");
  });

  it("cannot follow the live version of an agent that has published nothing", async () => {
    mount({ agent_id: "a2", version_id: "v1" });
    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    expect(screen.getByRole("option", { name: "Always the live version" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("writes a fixed version without follow_live, also from a live pin", async () => {
    const onChange = mount({ agent_id: "a1", follow_live: true });
    await userEvent.click(screen.getByRole("combobox", { name: "Version" }));
    await userEvent.click(screen.getByRole("option", { name: /^Version 1/ }));
    expect(onChange).toHaveBeenCalledWith({ agent_id: "a1", version_id: "v1" });
    expect(onChange.mock.calls[0]?.[0]).not.toHaveProperty("follow_live");
  });

  it("shows a live pin as chosen, with no version warning or repair button", () => {
    mount({ agent_id: "a1", follow_live: true });
    expect(screen.getByRole("combobox", { name: "Version" })).toHaveTextContent(
      "Always the live version",
    );
    expect(screen.queryByRole("button", { name: "Use published version" })).toBeNull();
    expect(screen.queryByText(/Pick a version to pin/)).toBeNull();
  });

  it("still defaults a newly chosen agent to its current version, pinned", async () => {
    const onChange = mount({ agent_id: "a2", follow_live: true });
    await userEvent.click(screen.getByRole("combobox", { name: "Agent" }));
    await userEvent.click(screen.getByRole("option", { name: /Support/ }));
    expect(onChange).toHaveBeenCalledWith({ agent_id: "a1", version_id: "v2" });
  });

  it("keeps a pinned agent visible when it names no agent the caller can see", () => {
    mount({ agent_id: "gone", version_id: "v9" });

    expect(screen.getByText("The pinned agent is no longer available.")).toBeVisible();
    expect(screen.getByText("gone")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Version" })).toBeDisabled();
  });

  it("flags a chosen agent with no version pinned as unfinished", () => {
    mount({ agent_id: "a1", version_id: null });

    expect(screen.getByText("Pick a version to pin.")).toBeVisible();
  });

  it("warns when the pinned version names no version the agent still publishes", () => {
    mount({ agent_id: "a1", version_id: "v9" });

    expect(screen.getByText("The pinned version is no longer available.")).toBeVisible();
    expect(screen.getByText("v9")).toBeVisible();
  });

  it("shows no orphaned-version warning while the version list is still loading", () => {
    useAllAgentVersionsMock.mockReturnValue({ versions: [], isLoading: true });
    mount({ agent_id: "a1", version_id: "v9" });

    expect(screen.queryByText("The pinned version is no longer available.")).toBeNull();
  });

  it("keeps the version step disabled until an agent is chosen", () => {
    mount({ agent_id: null, version_id: null });

    expect(screen.getByRole("combobox", { name: "Version" })).toBeDisabled();
  });

  it("says so when the organization has no agents", () => {
    useAgentsMock.mockReturnValue({ agents: [], isLoading: false });
    mount({ agent_id: null, version_id: null });

    expect(screen.getByText("No agents to choose from.")).toBeVisible();
  });

  it("says so when the chosen agent has no published versions", () => {
    useAllAgentVersionsMock.mockReturnValue({ versions: [], isLoading: false });
    mount({ agent_id: "a1", version_id: null });

    expect(screen.getByText("This agent has no published versions yet.")).toBeVisible();
    expect(screen.queryByText("Pick a version to pin.")).toBeNull();
  });

  it("shows a field-scoped validation message", () => {
    mount({ agent_id: "a1", version_id: "v1" }, { error: "Required" });

    expect(screen.getByText("Required")).toBeVisible();
  });

  it("is inert for a caller who may not edit the workflow", () => {
    mount({ agent_id: "a1", version_id: "v1" }, { disabled: true });

    expect(screen.getByRole("combobox", { name: "Agent" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Version" })).toBeDisabled();
  });

  it("draws no empty or missing notices while the lists are still loading", () => {
    useAgentsMock.mockReturnValue({ agents: [], isLoading: true });
    useAllAgentVersionsMock.mockReturnValue({ versions: [], isLoading: true });
    mount({ agent_id: "a1", version_id: null });

    expect(screen.queryByText("No agents to choose from.")).toBeNull();
    expect(screen.queryByText("This agent has no published versions yet.")).toBeNull();
  });
});
