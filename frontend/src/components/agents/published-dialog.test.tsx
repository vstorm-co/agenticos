import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AgentDetail } from "@/types/agents";
import { PublishedDialog } from "./published-dialog";

vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));
vi.mock("@/components/triggers/trigger-form-dialog", () => ({
  TriggerFormDialog: ({
    agentId,
    initialTemplate,
    onOpenChange,
  }: {
    agentId: string;
    initialTemplate: { suggested_cadence: { cron_expression: string } };
    onOpenChange: (open: boolean) => void;
  }) => (
    <div role="dialog" aria-label={`Routine for ${agentId}`}>
      {initialTemplate.suggested_cadence.cron_expression}
      <button onClick={() => onOpenChange(true)}>Still open</button>
      <button onClick={() => onOpenChange(false)}>Leave</button>
    </div>
  ),
}));

const agent = (extra: Partial<AgentDetail> = {}) =>
  ({
    id: "a-1",
    slug: "offers",
    name: "Offers",
    visibility: "private",
    shared_user_count: 0,
    can_run: true,
    ...extra,
  }) as AgentDetail;
const act = { onShare: vi.fn(), onCheck: vi.fn(), onChat: vi.fn(), onClose: vi.fn() };

beforeEach(() => {
  vi.clearAllMocks();
});

describe("what to do with an agent just published", () => {
  it("opens the control for each step, and closes on Escape", async () => {
    render(<PublishedDialog agent={agent()} version={1} {...act} />);
    expect(screen.getByText("Version 1. Only you can use it for now.")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: /Share it with your team/ }));
    await userEvent.click(screen.getByRole("button", { name: /Check its answers/ }));
    await userEvent.click(screen.getByRole("button", { name: "Open in chat" }));
    expect(act.onShare).toHaveBeenCalledOnce();
    expect(act.onCheck).toHaveBeenCalledOnce();
    expect(act.onChat).toHaveBeenCalledOnce();
    expect(act.onClose).not.toHaveBeenCalled();

    await userEvent.keyboard("{Escape}");
    expect(act.onClose).toHaveBeenCalledOnce();
  });

  it("opens a routine set for Monday morning, and leaves with it", async () => {
    render(<PublishedDialog agent={agent()} version={1} {...act} />);
    await userEvent.click(screen.getByRole("button", { name: /Run it every Monday/ }));

    expect(screen.getByRole("dialog", { name: "Routine for a-1" })).toHaveTextContent("0 9 * * 1");
    await userEvent.click(screen.getByRole("button", { name: "Still open" }));
    expect(act.onClose).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Leave" }));
    expect(act.onClose).toHaveBeenCalledOnce();
  });

  it("leaves out what the person may not do, and says who can use it already", () => {
    render(
      <PublishedDialog
        agent={agent({ visibility: "org", can_run: false })}
        version={2}
        onChat={act.onChat}
        onClose={act.onClose}
      />,
    );
    expect(screen.getByText("Version 2. People it is shared with can use it now.")).toBeVisible();
    expect(screen.queryByRole("listitem")).toBeNull();
  });
});
