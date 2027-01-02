import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { useAuthStore } from "@/stores/auth-store";

import { QuickAskGreeting } from "./quick-ask-greeting";

vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({ agents: [{ id: "a1", slug: "support", name: "Support", avatar_color: 3 }] }),
}));
const user = { id: "u", email: "ada@example.com", is_active: true, created_at: "2026-10-01" };
beforeEach(() => vi.useFakeTimers({ now: new Date(2027, 0, 2, 9) }));
afterEach(() => vi.useRealTimers());

it("greets the person by name beside whoever will answer", () => {
  useAuthStore.setState({ user: { ...user, full_name: "Ada Lovelace" } });
  const { container } = render(<QuickAskGreeting agentId="a1" />);
  expect(screen.getByText(/Good morning, Ada/)).toBeVisible();
  expect(container.querySelector('[data-agent-avatar="a1"]')).not.toBeNull();
});

it("greets without a name or a face when it knows neither", () => {
  useAuthStore.setState({ user });
  const { container } = render(<QuickAskGreeting agentId={null} />);
  expect(screen.getByText("How can I help today?")).toBeVisible();
  expect(container.querySelector("svg")).toBeNull();
});
