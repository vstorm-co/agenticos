import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { RoutineDays } from "@/components/triggers/routine-days";

const state = vi.hoisted(() => ({ items: [] as unknown[] }));
const NOW = new Date(2026, 9, 14, 8);
vi.mock("@/hooks/use-local-clock", () => ({ useLocalClock: () => NOW }));
vi.mock("@/hooks/use-agenda", () => ({
  useAgenda: () => ({ data: { runs: { items: state.items } } }),
}));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

beforeEach(() => {
  state.items = [
    {
      id: "run-1",
      title: "Morning report",
      start: new Date(2026, 9, 15, 9, 30).toISOString(),
      run: { trigger_id: "t1", agent_id: "a1", agent_name: "Reporter" },
    },
  ];
});

it("opens a day's routines, says when a day is free, and goes back to the list", async () => {
  render(<RoutineDays>All routines</RoutineDays>);
  const days = screen.getAllByRole("button");
  expect(days).toHaveLength(7);
  await userEvent.click(days[1]!);
  const routine = screen.getByRole("link", { name: /Morning report.*09:30/ });
  expect(routine).toHaveAttribute("href", expect.stringContaining("routine=t1"));
  expect(screen.queryByText("All routines")).toBeNull();
  await userEvent.click(days[2]!);
  expect(screen.getByRole("status")).toHaveTextContent("Nothing runs that day.");
  await userEvent.click(days[2]!);
  expect(screen.getByText("All routines")).toBeInTheDocument();
});

it("leaves only the list when nothing is scheduled", () => {
  state.items = [];
  render(<RoutineDays>All routines</RoutineDays>);
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.getByText("All routines")).toBeInTheDocument();
});
