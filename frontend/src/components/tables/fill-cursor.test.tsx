import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { FillCursor } from "./fill-cursor";

const reduced = vi.hoisted(() => ({ value: false }));
vi.mock("@/hooks/use-reduced-motion", () => ({ useReducedMotion: () => reduced.value }));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({
    agents: [{ id: "a1", name: "Scout", slug: "scout", has_avatar: false, avatar_color: 3 }],
  }),
}));

const cursor = (overrides = {}) => ({ agentId: "a1", recordId: "r1", done: false, ...overrides });

beforeEach(() => {
  reduced.value = false;
});

it("names the agent on the cell it is filling, and says when it is finished", () => {
  const { container, rerender } = render(<FillCursor columnId="c1" cursor={cursor()} />);
  expect(screen.getByText("Scout")).toBeInTheDocument();
  expect(container.querySelector('[data-fill-cursor="filling"]')).not.toBeNull();

  rerender(<FillCursor columnId="c1" cursor={cursor({ done: true })} />);
  expect(container.querySelector('[data-fill-cursor="done"]')).not.toBeNull();
});

it("keeps the face of an agent the reader cannot see, without a name, and stands still on request", () => {
  reduced.value = true;
  const { container } = render(<FillCursor columnId="c1" cursor={cursor({ agentId: "gone" })} />);
  expect(container.querySelector("[data-fill-cursor]")).toHaveStyle({ opacity: "1" });
  expect(screen.queryByText("Scout")).toBeNull();
});
