import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui";
import type { Period } from "@/lib/dashboard/period";
import type { Room } from "@/types/room";
import { RoomsWidget } from "./rooms";

const useRoomsMock = vi.fn();
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => true }),
}));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("@/hooks/use-rooms", () => ({
  useRooms: (...args: unknown[]) => useRoomsMock(...args),
}));

const PERIOD: Period = { preset: "30d", from: "2026-11-17", to: "2026-12-17" };

function room(overrides: Partial<Room>): Room {
  return {
    id: "r-1",
    name: "Launch",
    description: null,
    visibility: "open",
    is_archived: false,
    member_count: 3,
    my_role: "member",
    unread_count: 0,
    mentioned: false,
    direct: null,
    last_read_at: null,
    call_count: 0,
    created_at: "2026-12-01T09:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

function rooms(list: Room[], extra: Partial<{ isLoading: boolean; error: unknown }> = {}) {
  useRoomsMock.mockReturnValue({
    rooms: list,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
    ...extra,
  });
}

function widget() {
  return render(
    <TooltipProvider>
      <RoomsWidget title="Rooms" period={PERIOD} seeAll="/room" />
    </TooltipProvider>,
  );
}

/** The rooms' own links: the card's frame adds a "See all" beside them. */
function roomLinks() {
  return within(screen.getByRole("list")).getAllByRole("link");
}

describe("RoomsWidget", () => {
  beforeEach(() => vi.clearAllMocks());

  it("puts the rooms that name the reader first, then the most unread, each a link to the room", () => {
    rooms([
      room({ id: "r-quiet", name: "Board", unread_count: 0 }),
      room({ id: "r-busy", name: "Launch", unread_count: 7 }),
      room({ id: "r-named", name: "Design", unread_count: 1, mentioned: true }),
    ]);
    widget();

    const links = roomLinks();
    const [named, busy, quiet] = links as [HTMLElement, HTMLElement, HTMLElement];
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/room?id=r-named",
      "/room?id=r-busy",
      "/room?id=r-quiet",
    ]);
    expect(within(named.closest("li")!).getByRole("status")).toHaveAccessibleName(
      "1 unread message, it mentions you",
    );
    expect(within(busy.closest("li")!).getByRole("status")).toHaveAccessibleName(
      "7 unread messages",
    );
    expect(within(quiet.closest("li")!).queryByRole("status")).toBeNull();
    expect(within(quiet.closest("li")!).getByText("3 people")).toBeInTheDocument();
  });

  it("leaves out the open rooms the reader is not in and the archived ones, and shows four", () => {
    rooms([
      room({ id: "r-joinable", name: "Joinable", my_role: null }),
      room({ id: "r-archived", name: "Archived", is_archived: true }),
      ...["A", "B", "C", "D", "E"].map((name) => room({ id: `r-${name}`, name })),
    ]);
    widget();

    expect(screen.queryByText("Joinable")).toBeNull();
    expect(screen.queryByText("Archived")).toBeNull();
    expect(roomLinks()).toHaveLength(4);
  });

  it("says a room is private", () => {
    rooms([room({ visibility: "private" })]);
    widget();

    expect(screen.getByText("Private · 3 people")).toBeInTheDocument();
  });

  it("says what a room is when the reader is in none", () => {
    rooms([room({ my_role: null })]);
    widget();

    expect(screen.getByText("You're not in any room yet")).toBeInTheDocument();
  });

  it("offers a retry when the rooms could not be read", async () => {
    const refetch = vi.fn();
    useRoomsMock.mockReturnValue({
      rooms: [],
      isLoading: false,
      error: new Error("down"),
      refetch,
    });
    widget();

    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("draws a skeleton while the rooms load", () => {
    rooms([], { isLoading: true });
    widget();

    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
  });
});
