import { render } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { AgentFace } from "./agent-face";

const { useAgents } = vi.hoisted(() => ({ useAgents: vi.fn() }));
vi.mock("@/hooks/use-agents", () => ({ useAgents }));

const face = () => {
  const { container } = render(<AgentFace agentId="a" className="size-9" />);
  return container;
};

beforeEach(() => useAgents.mockReset());

it("holds the place of a face until it is known whose it is", () => {
  useAgents.mockReturnValue({ agents: [], isLoading: true });
  const waiting = face();
  expect(waiting.querySelector(".skeleton")).toHaveClass("size-9", "rounded-full");
  expect(waiting.querySelector("[data-agent-avatar]")).toBeNull();
});

it("draws an agent the reader can no longer see from its id", () => {
  useAgents.mockReturnValue({ agents: [], isLoading: false });
  expect(face().querySelector("[data-agent-avatar=a]")).not.toBeNull();
});
