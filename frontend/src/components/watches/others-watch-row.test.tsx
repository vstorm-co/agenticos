import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { OthersWatch } from "@/lib/watches-api";
import { OthersWatchRow } from "./others-watch-row";

const state = vi.hoisted(() => ({ allowed: true }));
vi.mock("@/hooks", () => ({
  useOrganizations: () => ({ activeOrg: { proactive_watches_enabled: state.allowed } }),
}));

const WATCH: OthersWatch = {
  id: "w1",
  owner_user_id: "ana",
  owner_name: "Ana Example",
  agent_id: "a1",
  agent_name: "Monitor",
  title: "Late payments",
  instructions: "Mail about an overdue invoice",
  interval_minutes: 180,
  is_active: true,
  last_run_at: null,
  created_at: "2026-12-01T09:00:00Z",
};

beforeEach(() => {
  state.allowed = true;
});

const shown = (changes: Partial<OthersWatch> = {}) => {
  const { unmount } = render(
    <ul>
      <OthersWatchRow watch={{ ...WATCH, ...changes }} />
    </ul>,
  );
  const text = screen.getByRole("listitem").textContent;
  unmount();
  return text;
};

it("names the owner, the agent, the words, how often it looks and that it is on", () => {
  const text = shown();
  for (const part of [
    "Late payments",
    "Mail about an overdue invoice",
    "Owner: Ana Example",
    "Agent: Monitor",
    "Every 3 hours · no completed check yet",
    "Only its owner can change or stop it.",
    "Active",
  ]) {
    expect(text).toContain(part);
  }
  expect(shown({ last_run_at: new Date().toISOString() })).toMatch(/Every 3 hours · looked /);
});

it("is called a watch for a reader who was not sent the owner's words", () => {
  expect(shown({ title: null, instructions: null })).toMatch(/^WatchOwner: Ana Example/);
});

it("says when it is paused, off for the organization or without an agent", () => {
  expect(shown({ is_active: false })).toMatch(/Paused$/);
  const orphan = { agent_id: null, agent_name: null };
  expect(shown(orphan)).toMatch(/^[^·]*Owner: Ana ExampleEvery .*Agent unavailable$/);
  expect(shown({ ...orphan, is_active: false })).toMatch(/Agent unavailable.*Paused$/);
  state.allowed = false;
  expect(shown()).toMatch(/Off for the organization$/);
});
