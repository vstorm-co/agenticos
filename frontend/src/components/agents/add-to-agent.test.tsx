import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { AddToAgent, AddToAgentPrompt } from "./add-to-agent";
import { useAddToAgentStore } from "@/stores";

const { can, agents, mutateAsync, push } = vi.hoisted(() => ({
  can: vi.fn(),
  agents: vi.fn(),
  mutateAsync: vi.fn(),
  push: vi.fn(),
}));

vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can }),
  useAgents: () => agents(),
  useAddToAgent: () => ({ mutateAsync, isPending: false }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), info: vi.fn(), error: vi.fn() } }));

const SUPPORT = {
  id: "a1",
  slug: "support",
  name: "Support",
  has_avatar: false,
  avatar_color: null,
};

function renderIt() {
  render(<AddToAgent resource={{ kind: "skill", id: "s1" }} name="refunds" />);
}

describe("AddToAgent", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    can.mockReturnValue(true);
    agents.mockReturnValue({ agents: [SUPPORT], isLoading: false });
  });

  it("is not offered to somebody who may not edit agents", () => {
    can.mockReturnValue(false);
    renderIt();
    expect(screen.queryByRole("button", { name: "Add to an agent" })).toBeNull();
  });

  it("opens a phone sheet that can be dismissed without changing the draft", async () => {
    vi.mocked(usePhoneLayout).mockReturnValue(true);
    try {
      render(<AddToAgent resource={{ kind: "skill", id: "s1" }} name="refunds" compactOnPhone />);
      expect(screen.getByText("Add to an agent")).toHaveClass("max-md:sr-only");
      await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));
      const sheet = screen.getByRole("dialog", { name: /refunds/ });
      expect(sheet).toContainElement(screen.getByRole("button", { name: /Support/ }));
      await userEvent.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(mutateAsync).not.toHaveBeenCalled();
    } finally {
      vi.mocked(usePhoneLayout).mockReturnValue(false);
    }
  });

  it("adds the resource to the picked agent's draft and says where to publish it", async () => {
    mutateAsync.mockResolvedValue({ already: false });
    renderIt();

    await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));
    await userEvent.click(screen.getByRole("button", { name: /Support/ }));

    expect(mutateAsync).toHaveBeenCalledWith({
      agentId: "a1",
      resource: { kind: "skill", id: "s1" },
    });
    const [message, options] = vi.mocked(toast.success).mock.calls[0]!;
    expect(message).toBe("refunds added to the draft of Support.");
    const action = options?.action as { onClick: () => void } | undefined;
    action?.onClick();
    expect(push).toHaveBeenCalledWith("/agents/a1");
  });

  it("says so when the agent already has it", async () => {
    mutateAsync.mockResolvedValue({ already: true });
    renderIt();

    await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));
    await userEvent.click(screen.getByRole("button", { name: /Support/ }));

    expect(toast.info).toHaveBeenCalledWith("Support already has refunds.", expect.anything());
  });

  it("marks the agents that already use it, and still offers them", async () => {
    agents.mockReturnValue({
      agents: [SUPPORT, { ...SUPPORT, id: "a2", slug: "sales", name: "Sales" }],
      isLoading: false,
    });
    render(<AddToAgent resource={{ kind: "skill", id: "s1" }} name="refunds" has={["a1"]} />);

    await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));

    expect(screen.getByRole("button", { name: /Support.*Uses it/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Sales" })).toBeEnabled();
  });

  it("keeps the list open after a refusal, which the mutation has already said", async () => {
    mutateAsync.mockRejectedValue(new Error("refused"));
    renderIt();

    await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));
    await userEvent.click(screen.getByRole("button", { name: /Support/ }));

    expect(toast.success).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Support/ })).toBeVisible();
  });

  it("offers to create an agent when there is none", async () => {
    agents.mockReturnValue({ agents: [], isLoading: false });
    renderIt();

    await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));
    await userEvent.click(screen.getByRole("button", { name: "Create an agent" }));

    expect(push).toHaveBeenCalledWith("/agents");
  });

  it("says it is loading the agents", async () => {
    agents.mockReturnValue({ agents: [], isLoading: true });
    renderIt();

    await userEvent.click(screen.getByRole("button", { name: "Add to an agent" }));

    expect(screen.getByText("Loading agents…")).toBeInTheDocument();
  });
});

describe("AddToAgentPrompt (#2072)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    can.mockReturnValue(true);
    agents.mockReturnValue({ agents: [SUPPORT], isLoading: false });
  });

  it("opens from the store, adds, and closes", async () => {
    mutateAsync.mockResolvedValue({ already: false });
    render(<AddToAgentPrompt />);
    expect(screen.queryByRole("dialog")).toBeNull();

    act(() =>
      useAddToAgentStore.getState().open({ resource: { kind: "context", id: "c1" }, name: "tone" }),
    );
    expect(screen.getByRole("heading", { name: "Add tone to an agent" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Support/ }));

    expect(mutateAsync).toHaveBeenCalledWith({
      agentId: "a1",
      resource: { kind: "context", id: "c1" },
    });
    expect(useAddToAgentStore.getState().offer).toBeNull();
  });

  it("closes without adding", async () => {
    render(<AddToAgentPrompt />);
    act(() =>
      useAddToAgentStore.getState().open({ resource: { kind: "skill", id: "s1" }, name: "x" }),
    );

    await userEvent.keyboard("{Escape}");

    expect(useAddToAgentStore.getState().offer).toBeNull();
    expect(mutateAsync).not.toHaveBeenCalled();
  });
});
