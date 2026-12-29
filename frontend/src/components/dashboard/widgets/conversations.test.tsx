import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Period } from "@/lib/dashboard/period";
import type { Conversation } from "@/types";
import { ConversationsWidget } from "./conversations";

const recent = vi.hoisted(() => ({
  conversations: [] as unknown[],
  isLoading: false,
  error: null as unknown,
  refetch: vi.fn(),
}));
vi.mock("@/hooks", () => ({
  useRecentConversations: () => recent,
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/components/agents/conversation-agents", () => ({ ConversationAgents: () => null }));

const PERIOD: Period = { preset: "30d", from: "2026-07-07", to: "2026-08-05" };
const chat = (id: string, extra: Partial<Conversation>) => ({
  id,
  title: null,
  created_at: "2026-08-01T09:00:00Z",
  updated_at: null,
  ...extra,
});

beforeEach(() => {
  Object.assign(recent, { conversations: [], isLoading: false, error: null });
});

describe("the recent chats", () => {
  it("names who answered: an agent, a coding agent by its own name, or nobody", () => {
    recent.conversations = [
      chat("c1", { title: "Q3 report", agents: [{ name: "Support" }] as never }),
      chat("c2", { title: "Fix the build", coding_agents: ["claude_code"] as never }),
      chat("c3", {}),
    ];
    render(<ConversationsWidget title="Recent chats" period={PERIOD} />);
    expect(screen.getByText(/^Support, /)).toBeInTheDocument();
    expect(screen.getByText(/^Claude Code, /)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Q3 report/ })).toHaveAttribute("href", "/chat?id=c1");
    expect(screen.getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
  });

  it("retries a failed read rather than claiming there are none", () => {
    recent.error = new Error("down");
    render(<ConversationsWidget title="Recent chats" period={PERIOD} />);
    screen.getByRole("button", { name: "Try again" }).click();
    expect(recent.refetch).toHaveBeenCalledOnce();
  });
});
