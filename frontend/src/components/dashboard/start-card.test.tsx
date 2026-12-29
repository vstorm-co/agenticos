import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Perm, type Permission } from "@/types/permissions";
import { StartCard } from "./start-card";
import { TipCard } from "./tip-card";

const state = vi.hoisted(() => ({
  held: new Set<string>(),
  start: { data: { dismissed: false, has_activity: true }, isLoading: false },
  save: vi.fn(),
  agents: [] as { owner_user_id: string }[],
  triggers: [] as unknown[],
  user: { id: "me", about: "", job_title: "" },
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.held.has(permission) }),
  useAgents: () => ({ agents: state.agents, isLoading: false }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ ...state.start, save: { mutate: state.save, isPending: false } }),
}));
vi.mock("@/hooks/use-mcp-connections", () => ({
  useMcpConnections: () => ({ connections: [], isLoading: false }),
}));
vi.mock("@/hooks/use-connected-accounts", () => ({
  useConnectedAccounts: () => ({ accounts: [{ id: "g" }], isLoading: false }),
}));
vi.mock("@/hooks/use-org-triggers", () => ({
  useOrgTriggers: () => ({ triggers: state.triggers, isLoading: false }),
}));
vi.mock("@/stores", () => ({
  useAuthStore: (pick: (from: { user: typeof state.user }) => unknown) =>
    pick({ user: state.user }),
}));

beforeEach(() => {
  state.held = new Set([Perm.agentsRun, Perm.agentsCreate, Perm.agentsView]);
  state.start = { data: { dismissed: false, has_activity: true }, isLoading: false };
  state.agents = [{ owner_user_id: "somebody" }];
  state.save.mockReset();
});

describe("the start card", () => {
  it("ticks off what the account holds and offers the first thing left", () => {
    render(<StartCard />);
    expect(screen.getByText("2 of 5")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start a chat ?\(done\)/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Connect a service ?\(done\)/ })).toBeInTheDocument();
    // One next step, with its reason and its button.
    expect(screen.getByText("Your role and work, so answers fit you.")).toBeInTheDocument();
    expect(screen.queryByText("Let an agent do a task on a schedule.")).toBeNull();
  });

  it("offers a reader only what they may do", () => {
    state.held = new Set();
    render(<StartCard />);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByText("Build an agent")).toBeNull();
  });

  it("can be put away for good", async () => {
    const { rerender, container } = render(<StartCard />);
    await userEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(state.save).toHaveBeenCalledWith({ dismissed: true });
    state.start.data.dismissed = true;
    rerender(<StartCard />);
    expect(container).toBeEmptyDOMElement();
  });

  it("holds its place while it is read", () => {
    state.start.isLoading = true;
    render(<StartCard />);
    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});

describe("the tip card", () => {
  it("moves to the next tip, and a hidden one stays hidden", async () => {
    const { unmount } = render(<TipCard />);
    expect(screen.getByText("Type @ in a chat")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next tip" }));
    expect(screen.getByText("Type / in a chat")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide the tip Type / in a chat" }));
    expect(screen.queryByText("Type / in a chat")).toBeNull();
    unmount();

    render(<TipCard />);
    await userEvent.click(screen.getByRole("button", { name: "Next tip" }));
    expect(screen.queryByText("Type / in a chat")).toBeNull();
  });

  it("shows a reader only tips they can follow, and goes away after the last", async () => {
    state.held = new Set();
    const { container } = render(<TipCard />);
    expect(screen.queryByText("Type @ in a chat")).toBeNull();
    while (screen.queryByRole("button", { name: /Hide the tip/ })) {
      await userEvent.click(screen.getByRole("button", { name: /Hide the tip/ }));
    }
    expect(container).toBeEmptyDOMElement();
  });

  it("reads anything unreadable in storage as nothing hidden", () => {
    window.localStorage.setItem("agenticos:discover-tips:dismissed", "{not json");
    const { unmount } = render(<TipCard />);
    expect(screen.getByText("Type @ in a chat")).toBeInTheDocument();
    unmount();
    window.localStorage.setItem("agenticos:discover-tips:dismissed", '"mentions"');
    render(<TipCard />);
    expect(screen.getByText("Type @ in a chat")).toBeInTheDocument();
  });

  it("still hides a tip for this visit when storage refuses it", async () => {
    const refuse = vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    render(<TipCard />);
    await userEvent.click(screen.getByRole("button", { name: /Hide the tip/ }));
    expect(screen.queryByText("Type @ in a chat")).toBeNull();
    refuse.mockRestore();
  });
});
