import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { BriefingAgent } from "./briefing-agent";

const state = vi.hoisted(() => ({
  agentId: null as string | null,
  preferencesLoading: false,
  agentsLoading: false,
  preferenceError: null as Error | null,
  listError: null as Error | null,
  pending: false,
  save: vi.fn(),
  retry: vi.fn(),
}));

vi.mock("@/hooks/use-your-day", () => ({
  useBriefingPreferences: () => ({
    preferences: state.preferencesLoading
      ? undefined
      : { agent_id: state.agentId, muted_table_ids: [] },
    error: state.preferenceError,
    refetch: state.retry,
    save: { mutate: state.save, isPending: state.pending },
  }),
}));

vi.mock("@/hooks", () => ({
  useAgents: () => ({
    isLoading: state.agentsLoading,
    error: state.listError,
    agents: [
      { id: "sales", name: "Sales", status: "published", can_run: true },
      { id: "draft", name: "Draft", status: "draft", can_run: true },
      { id: "hidden", name: "Restricted", status: "published", can_run: false },
    ].map((agent) => ({
      ...agent,
      slug: agent.id,
      description: null,
      has_avatar: false,
      avatar_color: null,
    })),
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  state.agentId = null;
  state.preferencesLoading = state.agentsLoading = state.pending = false;
  state.preferenceError = state.listError = null;
});

it("offers only published agents the person can run for the private reply", async () => {
  render(<BriefingAgent />);
  const trigger = screen.getByRole("combobox", { name: "Main agent" });
  expect(trigger).toHaveTextContent("AgenticOS");
  expect(screen.queryByRole("button", { name: "Use AgenticOS" })).toBeNull();
  await userEvent.click(trigger);
  expect(screen.getAllByRole("option")).toHaveLength(1);
  await userEvent.click(screen.getByRole("option", { name: "Sales" }));
  expect(state.save).toHaveBeenCalledWith({ agentId: "sales" });
});

it("hides a revoked agent and lets the person return to AgenticOS", async () => {
  state.agentId = "sales";
  const { rerender } = render(<BriefingAgent />);
  expect(screen.getByRole("combobox")).toHaveTextContent("Sales");
  state.agentId = "hidden";
  rerender(<BriefingAgent />);
  expect(screen.getByRole("combobox")).toHaveTextContent("Agent unavailable");
  expect(screen.queryByText("Restricted")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Use AgenticOS" }));
  expect(state.save).toHaveBeenCalledWith({ agentId: null });
  state.pending = true;
  rerender(<BriefingAgent />);
  expect(screen.getByRole("combobox")).toBeDisabled();
  expect(screen.getByRole("button", { name: "Use AgenticOS" })).toBeDisabled();
});

it("waits for both the saved setting and the agent list", () => {
  state.preferencesLoading = true;
  const { rerender } = render(<BriefingAgent />);
  expect(screen.getByRole("combobox")).toBeDisabled();
  state.preferencesLoading = false;
  state.agentsLoading = true;
  rerender(<BriefingAgent />);
  expect(screen.getByRole("combobox")).toBeDisabled();
});

it("retries the preferences read without writing a default on either read failure", async () => {
  state.preferenceError = new Error("offline");
  const { rerender } = render(<BriefingAgent />);
  expect(screen.getByRole("alert")).toBeVisible();
  expect(screen.queryByRole("combobox")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.retry).toHaveBeenCalledOnce();
  state.preferenceError = null;
  state.listError = new Error("unavailable");
  rerender(<BriefingAgent />);
  expect(screen.getByRole("alert")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(state.save).not.toHaveBeenCalled();
});
