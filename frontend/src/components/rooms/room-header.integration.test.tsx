import type { ReactNode } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RoomHeader } from "./room-header";
import { activity } from "@/test-utils/room-activity";
import { COLLEAGUES, ME, member, room, wrapper as Queries } from "@/test-utils/rooms";
import {
  ChatWorkspaceProvider,
  useRequiredChatWorkspace,
} from "@/components/chat/chat-workspace-context";
import { apiClient } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { useRoomCallStore } from "@/stores/room-call-store";
import type { Agent } from "@/types/agents";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const scout = { id: "a-1", slug: "scout", name: "Scout", has_avatar: false } as Agent;
const grace = { user_id: "u-grace", name: "Grace Hopper", has_avatar: false, avatar_color: null };

function wrapper({ children }: { children: ReactNode }) {
  return (
    <Queries>
      <ChatWorkspaceProvider room shared>
        {children}
      </ChatWorkspaceProvider>
    </Queries>
  );
}

function OpenPanel() {
  return <output data-testid="open-panel">{useRequiredChatWorkspace().activePanel}</output>;
}

beforeEach(() => {
  vi.resetAllMocks();
  useOrgStore.setState({ activeOrgId: "o-1" });
  useAuthStore.setState({ user: { id: ME } as never });
  vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) => {
    if (endpoint === "/rooms/r-launch/members") {
      const people = [
        member(ME, "Ada Lovelace", "owner"),
        member("u-grace", "Grace Hopper"),
        member("u-linus", "Linus Torvalds"),
      ];
      return { items: people, total: people.length };
    }
    if (endpoint.startsWith("/orgs/o-1/members")) return { items: COLLEAGUES, total: 3 };
    if (endpoint === "/rooms/r-launch/activity") return activity();
    throw new Error(`unexpected GET ${endpoint}`);
  });
});

describe("a room's header (#3902)", () => {
  it("names the room, says what it is for, and who is in it, people and agents", async () => {
    render(
      <RoomHeader
        room={room({ description: "Friday's release", member_count: 3 })}
        present={[grace]}
        agents={[scout]}
        onAddAgent={vi.fn()}
      />,
      { wrapper },
    );

    expect(screen.getByRole("heading", { name: "Launch" })).toBeVisible();
    expect(screen.getByText("Friday's release")).toBeVisible();
    const faces = screen.getByRole("button", { name: "People in Launch" });
    expect(faces).toHaveAttribute("title", "3 people, 1 agent");
    expect(faces).toHaveTextContent("4");
    await waitFor(() => expect(faces.querySelectorAll("[data-room-face]")).toHaveLength(4));
    // Grace has the room open; the others are in it but not here.
    expect(faces.querySelectorAll("[data-here]")).toHaveLength(1);

    await userEvent.click(faces);
    expect(await screen.findByRole("dialog", { name: "People in Launch" })).toBeVisible();
  });

  it("starts naming an agent from Add an agent, and offers none to a reader who cannot write", async () => {
    const onAddAgent = vi.fn();
    const { rerender } = render(
      <RoomHeader room={room()} present={[]} agents={[]} onAddAgent={onAddAgent} />,
      { wrapper },
    );
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Add an agent" }));
    expect(onAddAgent).toHaveBeenCalledOnce();

    rerender(<RoomHeader room={room()} present={[]} agents={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    expect(await screen.findByRole("menuitem", { name: "Members" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Add an agent" })).toBeNull();
  });

  it("mutes the room, and says how to hear it again", async () => {
    vi.mocked(apiClient.put).mockResolvedValue(room({ muted: true }));
    const header = (muted: boolean) => (
      <RoomHeader room={room({ muted })} present={[]} agents={[]} />
    );
    const { rerender } = render(header(false), { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Mute notifications" }));
    expect(apiClient.put).toHaveBeenCalledWith("/rooms/r-launch/muted", { muted: true });
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Notifications muted"));

    rerender(header(true));
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Turn notifications on" }));
    expect(apiClient.put).toHaveBeenLastCalledWith("/rooms/r-launch/muted", { muted: false });
  });

  it("puts the room controls in the phone bar above the transcript", async () => {
    const phoneBar = document.createElement("span");
    document.body.append(phoneBar);
    const onAddAgent = vi.fn();
    try {
      render(
        <RoomHeader
          phoneBar={phoneBar}
          room={room()}
          present={[]}
          agents={[]}
          onAddAgent={onAddAgent}
        />,
        { wrapper },
      );
      expect(screen.queryByRole("heading", { name: "Launch" })).toBeNull();
      const options = screen.getByRole("button", { name: "Options for Launch" });
      expect(phoneBar).toContainElement(options);
      expect(options).toHaveTextContent("Launch");
      expect(options).toHaveTextContent("2 people");
      expect(options).toHaveClass("pointer-events-auto");
      await userEvent.click(options);
      expect(await screen.findByRole("menuitem", { name: "Members" })).toBeVisible();
      await userEvent.click(screen.getByRole("menuitem", { name: "Add an agent" }));
      expect(onAddAgent).toHaveBeenCalledOnce();
    } finally {
      phoneBar.remove();
    }
  });

  it("lets a member retry a failed room roster", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("offline"));
    render(<RoomHeader room={room()} present={[]} agents={[]} />, { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "People in Launch" }));
    const retry = await screen.findByRole("button", { name: /retry|try again/i });
    vi.mocked(apiClient.get).mockResolvedValue({ items: [member(ME, "Ada Lovelace")], total: 1 });
    await userEvent.click(retry);
    expect(await screen.findByText("Ada Lovelace")).toBeVisible();
  });

  it("offers a room's settings to its owner alone", async () => {
    const { unmount } = render(
      <RoomHeader
        room={room({ my_role: "owner", visibility: "private" })}
        present={[]}
        agents={[]}
      />,
      { wrapper },
    );
    expect(screen.getByRole("img", { name: "Private" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    expect(await screen.findByRole("menuitem", { name: "Settings" })).toBeVisible();
    await userEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    expect(await screen.findByRole("dialog", { name: "Launch settings" })).toBeVisible();
    unmount();

    render(<RoomHeader room={room()} present={[]} agents={[]} />, { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    expect(await screen.findByRole("menuitem", { name: "Members" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Settings" })).toBeNull();

    // A member still reaches who is in the room, and closes it again.
    await userEvent.click(screen.getByRole("menuitem", { name: "Members" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Grace Hopper");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("searches the room from its header, and calls from a phone's menu", async () => {
    const call = vi.fn();
    useRoomCallStore.setState({ join: call });
    const bar = document.body.appendChild(document.createElement("div"));
    const { unmount } = render(<RoomHeader room={room()} present={[]} agents={[]} />, { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "Search messages and files" }));
    expect(screen.getByRole("dialog", { name: "Search Launch" })).toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    unmount();
    render(<RoomHeader room={room()} present={[]} agents={[]} phoneBar={bar} />, { wrapper });
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Start a voice call" }));
    expect(call).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Search messages and files" }));
    expect(screen.getByRole("dialog", { name: "Search Launch" })).toBeVisible();
  });

  it("opens what the room keeps from a phone's menu", async () => {
    const bar = document.body.appendChild(document.createElement("div"));
    render(
      <>
        <RoomHeader room={room()} present={[]} agents={[]} phoneBar={bar} />
        <OpenPanel />
      </>,
      { wrapper },
    );
    await userEvent.click(screen.getByRole("button", { name: "Options for Launch" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Tasks, decisions and files" }));
    expect(screen.getByTestId("open-panel")).toHaveTextContent("tasks");
    bar.remove();
  });

  it("offers nothing to manage where only two people write", async () => {
    render(<RoomHeader room={room({ name: "Grace", direct: grace })} present={[]} agents={[]} />, {
      wrapper,
    });
    expect(screen.getByText("Only the two of you")).toBeVisible();
    expect(screen.queryByRole("button", { name: /People in/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Options for Grace" }));
    expect(screen.queryByRole("menuitem", { name: "Members" })).toBeNull();
  });
});
