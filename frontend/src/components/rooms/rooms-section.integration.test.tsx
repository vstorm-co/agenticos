import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RoomsSection } from "./rooms-section";
import { COLLEAGUES, ME, room, wrapper } from "@/test-utils/rooms";
import { apiClient, ApiError } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useChatBandsStore } from "@/stores/chat-sidebar-store";
import { useOrgStore } from "@/stores/org-store";
import type { Room } from "@/types/room";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
let mayBrowsePeople = true;
let mayCreate = true;
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (permission: string) => (permission === "members:view" ? mayBrowsePeople : mayCreate),
    isLoading: false,
  }),
}));

let rooms: Room[] = [];
let colleagues = COLLEAGUES;

beforeEach(() => {
  vi.resetAllMocks();
  mayCreate = true;
  mayBrowsePeople = true;
  colleagues = COLLEAGUES;
  useChatBandsStore.setState({ folded: [] });
  rooms = [
    room({ id: "r-launch", name: "Launch", my_role: "owner" }),
    room({ id: "r-board", name: "Board", visibility: "private", my_role: "member" }),
    room({
      id: "r-lunch",
      name: "Lunch",
      description: "Where we eat",
      my_role: null,
      member_count: 7,
    }),
  ];
  useOrgStore.setState({ activeOrgId: "o-1" });
  useAuthStore.setState({ user: { id: ME } as never });
  vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) => {
    if (endpoint.startsWith("/rooms?")) {
      const params = new URLSearchParams(endpoint.split("?")[1]);
      const joined = params.get("joined") === "true";
      const listed = rooms.filter((item) => (item.my_role !== null) === joined);
      const skip = Number(params.get("skip"));
      return {
        items: listed.slice(skip, skip + Number(params.get("limit"))),
        total: listed.length,
      };
    }
    if (endpoint.startsWith("/orgs/o-1/members"))
      return { items: colleagues, total: colleagues.length };
    throw new Error(`unexpected GET ${endpoint}`);
  });
});

function renderSection(onOpenRoom = vi.fn(), currentConversationId: string | null = null) {
  render(
    <RoomsSection
      currentConversationId={currentConversationId}
      onOpenRoom={onOpenRoom}
      preferences={{ layout: {}, customized: false, onChange: vi.fn() }}
    />,
    {
      wrapper,
    },
  );
  return onOpenRoom;
}

/** Rooms are made and found behind one `+`. */
async function choose(name: string) {
  await userEvent.click(await screen.findByRole("button", { name: "Add a room" }));
  await userEvent.click(await screen.findByRole("menuitem", { name }));
}

describe("the rooms section", () => {
  it("allows creating a room without directory access or a directory request", async () => {
    mayBrowsePeople = false;
    renderSection();
    await choose("New room");
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Name")).toBeEnabled();
    expect(within(dialog).queryByText("Choose people")).toBeNull();
    expect(vi.mocked(apiClient.get).mock.calls.some(([url]) => url.includes("/members"))).toBe(
      false,
    );
  });

  it("offers a retry instead of hiding a failed room list", async () => {
    mayCreate = false;
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("offline"));
    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("Launch")).toBeVisible();
  });

  it("lists the rooms I am in, marks a private one, and opens the one I click", async () => {
    const onOpenRoom = renderSection(vi.fn(), "r-board");

    const list = await screen.findByRole("list", { name: "Rooms" });
    // By name, as the server orders them, whatever my role in each.
    const rows = await within(list).findAllByRole("listitem");
    expect(screen.getByRole("region", { name: "Rooms" })).toHaveAttribute("data-joined", "true");
    expect(rows.map((row) => row.textContent)).toEqual(["Launch", "Board"]);
    // A room I could join is not one of mine until I join it.
    expect(within(list).queryByText("Lunch")).toBeNull();
    expect(within(list).getByRole("img", { name: "Private" })).toBeVisible();
    // The lock is part of the row's name, so a screen reader says it before the room.
    expect(within(list).getByRole("button", { name: /^Private\s*Board$/ })).toHaveAttribute(
      "aria-current",
      "page",
    );

    await userEvent.click(within(list).getByRole("button", { name: "Launch" }));
    expect(onOpenRoom).toHaveBeenCalledWith("r-launch");
  });

  it("counts what I have not read in a room, says when it mentions me, and not in the open one", async () => {
    rooms = [
      room({ id: "r-launch", name: "Launch", unread_count: 3, mentioned: true }),
      room({ id: "r-board", name: "Board", unread_count: 1 }),
      room({ id: "r-quiet", name: "Quiet", unread_count: 0 }),
      room({ id: "r-open", name: "Open", unread_count: 5 }),
    ];
    renderSection(vi.fn(), "r-open");

    const list = await screen.findByRole("list", { name: "Rooms" });
    await within(list).findAllByRole("listitem");
    const counts = within(list).getAllByRole("status");
    expect(counts.map((count) => count.getAttribute("aria-label"))).toEqual([
      "3 unread messages, one mentions you",
      "1 unread message",
    ]);
    expect(counts.map((count) => count.textContent)).toEqual(["@3", "1"]);
  });

  it("shows who is in a room from its row", async () => {
    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: "Options for Launch" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Members" }));
    expect(await screen.findByRole("dialog", { name: "People in Launch" })).toBeVisible();
  });

  it("mutes a room from its row", async () => {
    vi.mocked(apiClient.put).mockResolvedValue(rooms[0]);
    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: "Options for Launch" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Mute notifications" }));
    await waitFor(() =>
      expect(apiClient.put).toHaveBeenCalledWith("/rooms/r-launch/muted", { muted: true }),
    );
  });

  it("offers a new room only to somebody who may create one", async () => {
    rooms = [];
    renderSection();
    expect(await screen.findByRole("region", { name: "Rooms" })).toHaveAttribute(
      "data-joined",
      "false",
    );
    await userEvent.click(await screen.findByRole("button", { name: "Add a room" }));
    expect(await screen.findByRole("menuitem", { name: "New room" })).toBeVisible();
  });

  it("hides the new room button from a viewer, who still reaches their rooms", async () => {
    mayCreate = false;
    renderSection();

    expect(await screen.findByRole("button", { name: "Launch" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Add a room" }));
    expect(await screen.findByRole("menuitem", { name: "Browse rooms" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "New room" })).toBeNull();
  });

  it("keeps the empty list visible and disables browsing for a viewer with nothing to join", async () => {
    mayCreate = false;
    rooms = [];
    renderSection();

    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(
        "/rooms?joined=false&skip=0&limit=10",
        expect.objectContaining({ organizationId: "o-1" }),
      ),
    );
    expect(await screen.findByText("No open rooms to join")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Add a room" }));
    expect(await screen.findByRole("menuitem", { name: "No open rooms to join" })).toHaveAttribute(
      "data-disabled",
    );
    expect(screen.queryByRole("menuitem", { name: "New room" })).toBeNull();
  });

  it("reuses the first directory page and keeps a later page reachable after a failure", async () => {
    rooms.push(
      ...Array.from({ length: 10 }, (_, index) =>
        room({ id: String(index), name: "Team " + index, my_role: null }),
      ),
    );
    const open = renderSection();
    await screen.findByText("Launch");
    await choose("Browse rooms");
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("Lunch");
    expect(
      vi.mocked(apiClient.get).mock.calls.filter(([url]) => url.startsWith("/rooms?")),
    ).toHaveLength(2);
    expect(dialog.queryByText("Team 9")).toBeNull();
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("offline"));
    await userEvent.click(dialog.getByRole("button", { name: "Next page" }));
    await userEvent.click(await dialog.findByRole("button", { name: /Retry/ }));
    expect(await dialog.findByText("Team 9")).toBeVisible();
    expect(dialog.queryByText("Lunch")).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Previous page" }));
    await dialog.findByText("Lunch");
    await userEvent.click(dialog.getByRole("button", { name: "Next page" }));
    await userEvent.click(await dialog.findByRole("button", { name: "Join Team 9" }));
    await waitFor(() => expect(open).toHaveBeenCalledWith("9"));
  });

  it("a viewer without a joined room can still discover their first one", async () => {
    mayCreate = false;
    rooms = [room({ id: "open", name: "Studio", my_role: null })];
    renderSection();
    await choose("Browse rooms");
    expect(await screen.findByRole("button", { name: "Join Studio" })).toBeVisible();
  });

  it("finds an open room, joins it and opens it", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ ...rooms[2], my_role: "member" });
    const onOpenRoom = renderSection();

    await choose("Browse rooms");
    const dialog = await screen.findByRole("dialog", { name: "Browse rooms" });
    expect(await within(dialog).findByText("Where we eat")).toBeVisible();
    expect(within(dialog).getByText("7 people")).toBeVisible();
    // Only the rooms I am not in are offered.
    expect(within(dialog).queryByText("Launch")).toBeNull();

    await userEvent.click(await within(dialog).findByRole("button", { name: "Join Lunch" }));

    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-lunch/join");
    await waitFor(() => expect(onOpenRoom).toHaveBeenCalledWith("r-lunch"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps the list open and says why when joining fails", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(404, "Room not found"));
    const onOpenRoom = renderSection();

    await choose("Browse rooms");
    const dialog = await screen.findByRole("dialog", { name: "Browse rooms" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Join Lunch" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(dialog).toBeVisible();
    expect(onOpenRoom).not.toHaveBeenCalled();
  });

  it("disables Browse without blocking room creation when there is nothing to join", async () => {
    rooms = rooms.slice(0, 2);
    renderSection();
    await screen.findByText("Launch");
    await userEvent.click(screen.getByRole("button", { name: "Add a room" }));
    expect(await screen.findByRole("menuitem", { name: "No open rooms to join" })).toHaveAttribute(
      "data-disabled",
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "New room" }));
    expect(await screen.findByRole("dialog", { name: "New room" })).toBeVisible();
  });

  it("allows retry when the directory failed to load", async () => {
    const serve = vi.mocked(apiClient.get).getMockImplementation()!;
    let refused = 0;
    vi.mocked(apiClient.get).mockImplementation(async (url, ...rest) => {
      // The first reading of what there is to join, which the directory opens with.
      if (url.startsWith("/rooms?joined=false") && refused++ === 0) throw new Error("offline");
      return serve(url, ...rest);
    });
    renderSection();
    await screen.findByText("Launch");
    await choose("Browse rooms");
    await userEvent.click(await screen.findByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("Lunch")).toBeVisible();
  });

  it.each([
    ["name", ["Board", "Launch", "Studio"]],
    ["reverse", ["Studio", "Launch", "Board"]],
    ["unread", ["Launch", "Studio", "Board"]],
    ["mentions", ["Studio", "Board", "Launch"]],
  ] as const)(
    "orders only joined rooms by %s without changing membership",
    async (order, expected) => {
      rooms = [
        room({ id: "a", name: "Board" }),
        room({ id: "b", name: "Launch", unread_count: 7 }),
        room({ id: "c", name: "Studio", unread_count: 1, mentioned: true }),
        room({ id: "d", name: "Public", my_role: null }),
      ];
      render(
        <RoomsSection
          currentConversationId={null}
          onOpenRoom={vi.fn()}
          preferences={{ layout: { roomOrder: order }, customized: true, onChange: vi.fn() }}
        />,
        {
          wrapper,
        },
      );
      const list = await screen.findByRole("list", { name: "Rooms" });
      await within(list).findByText("Studio");
      expect(
        within(list)
          .getAllByRole("listitem")
          .map((row) => expected.find((title) => row.textContent?.includes(title))),
      ).toEqual(expected);
    },
  );

  it("reveals a refused description even when advanced options were closed", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(422, "Invalid description", {
        error: {
          code: "VALIDATION_ERROR",
          message: "Invalid description",
          details: { fields: [{ field: "description", message: "Shorten this description" }] },
        },
      }),
    );
    renderSection();
    await choose("New room");
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText("Name"), "Design");
    expect(dialog.getByLabelText("Description")).not.toBeVisible();
    await userEvent.click(dialog.getByRole("button", { name: "Create room" }));
    await waitFor(() => expect(dialog.getByLabelText("Description")).toBeVisible());
    expect(dialog.getByRole("alert")).toBeVisible();
  });

  it("creates a private room with the people chosen and opens it", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(
      room({ id: "r-new", name: "Design", my_role: "owner" }),
    );
    const onOpenRoom = renderSection();

    await choose("New room");
    const dialog = await screen.findByRole("dialog", { name: "New room" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "  Design  ");
    const advanced = within(dialog).getByText("Advanced options");
    const description = within(dialog).getByLabelText("Description");
    expect(description).not.toBeVisible();
    await userEvent.click(advanced);
    expect(description).toBeVisible();
    await userEvent.type(description, "Mockups and reviews");
    await userEvent.click(advanced);
    expect(description).not.toBeVisible();
    await userEvent.click(within(dialog).getByRole("radio", { name: "Private" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose people" }));
    // I am in it already, as its owner, so I am not offered.
    expect(screen.queryByRole("option", { name: /Ada Lovelace/ })).toBeNull();
    await userEvent.click(
      screen.getByRole("option", { name: "New room: Grace Hopper (grace@acme.test)" }),
    );
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create room" }));

    expect(apiClient.post).toHaveBeenCalledWith("/rooms", {
      name: "Design",
      description: "Mockups and reviews",
      visibility: "private",
      member_ids: ["u-grace"],
    });
    await waitFor(() => expect(onOpenRoom).toHaveBeenCalledWith("r-new"));
  });

  it("lets a person chosen by mistake be dropped, and a new room be abandoned", async () => {
    renderSection();

    await choose("New room");
    const dialog = await screen.findByRole("dialog", { name: "New room" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose people" }));
    const grace = screen.getByRole("option", { name: "New room: Grace Hopper (grace@acme.test)" });
    await userEvent.click(grace);
    await userEvent.click(grace);
    await userEvent.keyboard("{Escape}");
    expect(within(dialog).getByRole("button", { name: "Choose people" })).toBeVisible();

    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("stays open while the room is being created, then closes on Escape", async () => {
    const answer = Promise.withResolvers<Room>();
    vi.mocked(apiClient.post).mockReturnValue(answer.promise);
    renderSection();

    await choose("New room");
    const dialog = await screen.findByRole("dialog", { name: "New room" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "Design");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create room" }));
    await userEvent.keyboard("{Escape}");
    expect(dialog).toBeVisible();

    answer.reject(new ApiError(500, "Server error"));
    await waitFor(() => expect(within(dialog).getByLabelText("Name")).toBeEnabled());
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("says under the people when the server refuses one of them", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(422, "Only people in this organization can be in its rooms", {
        error: {
          code: "VALIDATION_ERROR",
          message: "Only people in this organization can be in its rooms",
          details: {
            fields: [
              {
                field: "member_ids",
                message: "Only people in this organization can be in its rooms",
              },
            ],
          },
        },
      }),
    );
    renderSection();

    await choose("New room");
    const dialog = await screen.findByRole("dialog", { name: "New room" });
    await userEvent.type(within(dialog).getByLabelText("Name"), "Design");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create room" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Only people in this organization can be in its rooms",
    );
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("puts a taken name under the name, not in a toast", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(409, "A room with this name already exists"),
    );
    renderSection();

    await choose("New room");
    const dialog = await screen.findByRole("dialog", { name: "New room" });
    expect(within(dialog).getByRole("button", { name: "Create room" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Launch");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create room" }));

    expect(await within(dialog).findByText("A room with this name already exists")).toBeVisible();
    expect(within(dialog).getByLabelText("Name")).toHaveAttribute("aria-invalid", "true");
  });

  it("narrows the list to the rooms whose name I type", async () => {
    renderSection();
    await screen.findByText("Launch");

    await userEvent.type(screen.getByRole("searchbox"), "boa");

    expect(screen.getByText("Board")).toBeVisible();
    expect(screen.queryByText("Launch")).toBeNull();
  });

  it("folds, and says how many rooms are folded away", async () => {
    renderSection();

    await userEvent.click(await screen.findByRole("button", { name: /^Rooms/ }));
    expect(screen.getByRole("button", { name: /^Rooms\s*2$/ })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("keeps conversations with one person apart from rooms, unread first", async () => {
    const person = (id: string, name: string) => ({
      user_id: id,
      name,
      has_avatar: false,
      avatar_color: null,
    });
    rooms = [
      room({ id: "d-1", name: "Grace", direct: person("u-grace", "Grace") }),
      room({
        id: "d-2",
        name: "Linus",
        direct: person("u-linus", "Linus"),
        updated_at: "2026-12-20T09:00:00Z",
      }),
      // Opened and never written in, and one with a message still to read: neither
      // moves a name, or pressing it would take it from under the pointer.
      room({
        id: "d-3",
        name: "Zoe",
        direct: person("u-zoe", "Zoe"),
        created_at: "2026-12-29T09:00:00Z",
        unread_count: 1,
      }),
    ];
    const onOpen = vi.fn();
    mayBrowsePeople = false;
    renderSection(onOpen);
    const direct = await screen.findByRole("region", { name: "Direct messages" });
    await waitFor(() => expect(within(direct).getAllByRole("listitem")).toHaveLength(3));
    const names = within(direct).getAllByRole("listitem");
    expect(names[0]).toHaveTextContent("Linus");
    expect(names[2]).toHaveTextContent("Zoe");
    // Two people's conversation has no members to change and nothing to set.
    expect(within(direct).queryByRole("button", { name: /Options/ })).toBeNull();
    await userEvent.click(within(direct).getByRole("button", { name: /Grace/ }));
    expect(onOpen).toHaveBeenCalledWith("d-1");
  });

  it("lists everybody under the rooms, those I talk with first, and begins a conversation", async () => {
    const grace = { user_id: "u-linus", name: "Linus", has_avatar: false, avatar_color: null };
    rooms.push(
      room({ id: "d-1", name: "Linus", direct: grace, updated_at: "2026-12-20T09:00:00Z" }),
    );
    const onOpen = vi.fn();
    vi.mocked(apiClient.post).mockResolvedValue(room({ id: "d-3" }));
    renderSection(onOpen);
    const direct = within(await screen.findByRole("region", { name: "Direct messages" }));
    await direct.findByRole("button", { name: /Grace/ });
    // Linus is known already, so his conversation is his row; I am nobody to write to.
    expect(direct.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      expect.stringContaining("Linus"),
      expect.stringContaining("Grace Hopper"),
    ]);
    await userEvent.click(direct.getByRole("button", { name: /Linus/ }));
    expect(onOpen).toHaveBeenLastCalledWith("d-1");
    expect(apiClient.post).not.toHaveBeenCalledWith("/rooms/direct", expect.anything());
    await userEvent.click(direct.getByRole("button", { name: /Grace/ }));
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/direct", { user_id: "u-grace" });
    await waitFor(() => expect(onOpen).toHaveBeenLastCalledWith("d-3"));
  });

  it("finds a room or a person with one search, and says when nobody has the name", async () => {
    renderSection();
    const direct = within(await screen.findByRole("region", { name: "Direct messages" }));
    await direct.findByRole("button", { name: /Grace/ });
    const search = screen.getByRole("searchbox", { name: "Find a room or a person" });
    await userEvent.type(search, "grac");
    expect(direct.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByText("Launch")).toBeNull();
    await userEvent.type(search, "zz");
    expect(direct.getByText("Nobody by that name.")).toBeVisible();
  });

  it("shows ten people at a time, and starts another search from its first page", async () => {
    colleagues = [
      ...COLLEAGUES,
      ...Array.from({ length: 11 }, (_, index) => ({
        ...COLLEAGUES[1]!,
        user_id: `u-${index}`,
        full_name: `Person ${String(index).padStart(2, "0")}`,
      })),
    ];
    renderSection();
    const direct = within(await screen.findByRole("region", { name: "Direct messages" }));
    expect(await direct.findByText("1–10 of 13")).toBeVisible();
    expect(direct.getByRole("button", { name: "Previous page" })).toBeDisabled();
    await userEvent.click(direct.getByRole("button", { name: "Next page" }));
    expect(direct.getAllByRole("listitem")).toHaveLength(3);
    expect(direct.getByRole("button", { name: "Next page" })).toBeDisabled();
    await userEvent.click(direct.getByRole("button", { name: "Previous page" }));
    await userEvent.click(direct.getByRole("button", { name: "Next page" }));
    await userEvent.type(screen.getByRole("searchbox"), "person");
    expect(direct.getByText("1–10 of 11")).toBeVisible();
  });

  it("says why when a colleague cannot be written to", async () => {
    const onOpen = vi.fn();
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(404, "Not found"));
    renderSection(onOpen);
    const direct = within(await screen.findByRole("region", { name: "Direct messages" }));
    await userEvent.click(await direct.findByRole("button", { name: /Grace/ }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("says that people talk in a room now", async () => {
    rooms = [room({ id: "r-launch", name: "Launch", call_count: 2 })];
    renderSection();
    expect(await screen.findByRole("img", { name: "Voice call with 2 people" })).toBeVisible();
  });

  it("says nothing of direct messages to somebody who has none and may start none", async () => {
    mayCreate = false;
    renderSection();
    await screen.findByRole("button", { name: "Launch" });
    expect(screen.queryByRole("region", { name: "Direct messages" })).toBeNull();
  });
});

it("keeps the organization's own room on top, marked as everybody's", async () => {
  rooms.push(room({ id: "r-global", name: "Zebra", is_global: true, my_role: "member" }));
  renderSection();
  const mark = await screen.findByRole("img", { name: "Everybody in the organization" });
  const first = screen.getAllByRole("listitem")[0]!;
  expect(first).toContainElement(mark);
  expect(first).toHaveTextContent("Zebra");
});
