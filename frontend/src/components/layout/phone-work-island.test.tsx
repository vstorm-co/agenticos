import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { useAuthStore } from "@/stores";
import { useWorkingStore } from "@/stores/working-store";
import type { AgentRun } from "@/types/runs";
import { PhoneWorkIsland } from "./phone-work-island";

const state = vi.hoisted(() => ({
  phone: true,
  path: "/en/agents",
  runs: [] as Partial<AgentRun>[],
  asked: vi.fn(),
}));
vi.mock("next/navigation", () => ({ usePathname: () => state.path }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => state.phone }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({ agents: [{ id: "a1", name: "Ola", slug: "ola" }] }),
}));
vi.mock("@/hooks/use-runs", () => ({
  useRuns: (_agent: undefined, options: { enabled: boolean }) => {
    state.asked(options.enabled);
    return { runs: options.enabled ? state.runs : [], isLoading: false };
  },
}));

const run = (over: Partial<AgentRun> = {}): Partial<AgentRun> => ({
  id: "r1",
  agent_id: "a1",
  conversation_id: "c1",
  status: "running",
  started_at: new Date(Date.now() - 65_000).toISOString(),
  ...over,
});

beforeEach(() => {
  Object.assign(state, { phone: true, path: "/en/agents", runs: [] });
  state.asked.mockClear();
  useWorkingStore.getState().reset();
  useAuthStore.setState({ user: { id: "u1" } as never });
});

it("asks for nothing until a turn starts in this tab, then shows it and leads back", async () => {
  state.runs = [run(), run({ id: "r2", conversation_id: "c2" })];
  render(<PhoneWorkIsland />);
  expect(state.asked).not.toHaveBeenCalledWith(true);

  act(() => useWorkingStore.getState().start("c1", new Date().toISOString()));
  const pill = screen.getByRole("button", { name: "Ola: Working on your answer" });
  expect(pill).toHaveTextContent("1:05");
  await userEvent.click(pill);
  expect(screen.getByText("Working on your answer, and 1 more")).toBeVisible();
  expect(screen.getByRole("link", { name: "Open the chat" })).toHaveAttribute(
    "href",
    "/chat?id=c1",
  );
});

it("says when the answer waits for the person", () => {
  state.runs = [run({ status: "awaiting_approval", agent_id: "gone", started_at: null })];
  useWorkingStore.getState().start("c1", new Date().toISOString());
  render(<PhoneWorkIsland />);
  expect(screen.getByRole("button", { name: "Agent: Waits for you" })).toHaveTextContent(
    "Waits for you",
  );
});

it("stops asking once nothing is left, and stays out of the chat", () => {
  useWorkingStore.getState().start("c1", new Date().toISOString());
  const { container, rerender } = render(<PhoneWorkIsland />);
  expect(state.asked).toHaveBeenLastCalledWith(true);
  act(() => useWorkingStore.getState().stop("c1"));
  expect(state.asked).toHaveBeenLastCalledWith(false);

  state.runs = [run()];
  state.path = "/en/chat";
  act(() => useWorkingStore.getState().start("c1", new Date().toISOString()));
  rerender(<PhoneWorkIsland />);
  expect(container).toBeEmptyDOMElement();
});
