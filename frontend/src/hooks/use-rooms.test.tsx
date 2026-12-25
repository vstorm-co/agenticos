import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useRoomActions,
  useRoomDirectory,
  useRoomMembers,
  useRoomPeople,
  useRooms,
} from "./use-rooms";
import { apiClient, ApiError } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores/org-store";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const ROOM = {
  id: "r-1",
  name: "Launch",
  description: null,
  visibility: "open",
  is_archived: false,
  member_count: 1,
  my_role: "owner",
  created_at: "2026-12-14T00:00:00Z",
  updated_at: null,
};
const MEMBER = {
  person: { user_id: "u-1", name: "Ada", has_avatar: false, avatar_color: null },
  role: "owner",
  joined_at: "2026-12-14T00:00:00Z",
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.resetAllMocks();
  useOrgStore.setState({ activeOrgId: "o-1" });
  vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) =>
    endpoint === "/rooms?joined=true&skip=0&limit=100"
      ? { items: [ROOM], total: 1 }
      : { items: [MEMBER], total: 1 },
  );
});

describe("useRooms", () => {
  it("reads the reader's joined rooms", async () => {
    const { result } = renderHook(() => useRooms(), { wrapper });

    await waitFor(() => expect(result.current.rooms).toEqual([ROOM]));
    expect(apiClient.get).toHaveBeenCalledWith(
      "/rooms?joined=true&skip=0&limit=100",
      expect.objectContaining({ organizationId: "o-1" }),
    );
  });

  it("asks nothing while it is told not to", () => {
    const { result } = renderHook(() => useRooms({ enabled: false }), { wrapper });

    expect(result.current.rooms).toEqual([]);
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("hides cached room data and stops fetching when the organization turns Rooms off", () => {
    const client = new QueryClient();
    client.setQueryData(qk.organizations.list(), [{ id: "o-1", rooms_enabled: false }]);
    client.setQueryData(qk.rooms.list("o-1"), [ROOM]);
    client.setQueryData(qk.rooms.directory("o-1", 0), { items: [ROOM], total: 1 });
    client.setQueryData(qk.rooms.members("r-1", "o-1"), { items: [MEMBER], total: 1 });

    const { result } = renderHook(
      () => ({
        joined: useRooms(),
        directory: useRoomDirectory(0),
        members: useRoomMembers("r-1"),
        people: useRoomPeople("r-1"),
      }),
      {
        wrapper: ({ children }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      },
    );

    expect(result.current.joined.rooms).toEqual([]);
    expect(result.current.directory).toMatchObject({ rooms: [], total: 0 });
    expect(result.current.members.members).toEqual([]);
    expect(result.current.people.people.size).toBe(0);
    expect(result.current.people.readers).toEqual([]);
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("useRoomMembers", () => {
  it("reads who is in a room", async () => {
    const { result } = renderHook(() => useRoomMembers("r-1"), { wrapper });

    await waitFor(() => expect(result.current.members).toEqual([MEMBER]));
    expect(apiClient.get).toHaveBeenCalledWith("/rooms/r-1/members");
  });
});

describe("useRoomPeople", () => {
  it("keys the room's people by id, and says how far they have read", async () => {
    const readers = [{ ...MEMBER.person, read_at: "2026-12-14T00:00:00Z" }];
    vi.mocked(apiClient.get).mockImplementation(async (endpoint: string) =>
      endpoint === "/rooms/r-1/activity" ? { readers } : { items: [MEMBER], total: 1 },
    );
    const { result } = renderHook(() => useRoomPeople("r-1"), { wrapper });

    await waitFor(() => expect(result.current.people.get("u-1")).toEqual(MEMBER.person));
    await waitFor(() => expect(result.current.readers).toEqual(readers));
  });

  it("asks nothing outside a room", () => {
    const { result } = renderHook(() => useRoomPeople(undefined), { wrapper });

    expect(result.current.people.size).toBe(0);
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("useRoomActions", () => {
  it("creates a room, refreshes the list and says so", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(ROOM);
    const { result } = renderHook(() => ({ rooms: useRooms(), act: useRoomActions() }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.rooms.rooms).toHaveLength(1));

    await act(async () => {
      await result.current.act.create.mutateAsync({
        name: "Launch",
        visibility: "open",
        member_ids: [],
      });
    });

    expect(apiClient.post).toHaveBeenCalledWith("/rooms", {
      name: "Launch",
      visibility: "open",
      member_ids: [],
    });
    expect(
      vi
        .mocked(apiClient.get)
        .mock.calls.filter(([url]) => url === "/rooms?joined=true&skip=0&limit=100"),
    ).toHaveLength(2);
    expect(toast.success).toHaveBeenCalledWith("Room created");
  });

  it("saves, joins, adds, removes and leaves, each through the room's routes", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(ROOM);
    vi.mocked(apiClient.post).mockResolvedValue(ROOM);
    const { result } = renderHook(() => useRoomActions(), { wrapper });

    await act(async () => {
      await result.current.update.mutateAsync({ roomId: "r-1", input: { name: "Board" } });
      await result.current.join.mutateAsync("r-1");
      await result.current.addMembers.mutateAsync({ roomId: "r-1", userIds: ["u-2"] });
      await result.current.removeMember.mutateAsync({ roomId: "r-1", userId: "u-2" });
      await result.current.leave.mutateAsync("r-1");
    });

    expect(apiClient.patch).toHaveBeenCalledWith("/rooms/r-1", { name: "Board" });
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-1/join");
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-1/members", { user_ids: ["u-2"] });
    expect(apiClient.delete).toHaveBeenCalledWith("/rooms/r-1/members/u-2");
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-1/leave");
    expect(vi.mocked(toast.success).mock.calls.map(([message]) => message)).toEqual([
      "Room saved",
      "People added",
      "Removed from the room",
      "You left the room",
    ]);
  });

  it("says why the server refused a join or a change of people, and leaves a form's refusal to it", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(409, "A room with this name exists"));
    vi.mocked(apiClient.patch).mockRejectedValue(new ApiError(403, "Only the room's owners"));
    vi.mocked(apiClient.delete).mockRejectedValue(new ApiError(404, "Not in this room"));
    const { result } = renderHook(() => useRoomActions(), { wrapper });

    await act(async () => {
      const ignore = () => undefined;
      await result.current.create
        .mutateAsync({ name: "Launch", visibility: "open", member_ids: [] })
        .catch(ignore);
      await result.current.update
        .mutateAsync({ roomId: "r-1", input: { name: "B" } })
        .catch(ignore);
      await result.current.join.mutateAsync("r-1").catch(ignore);
      await result.current.addMembers
        .mutateAsync({ roomId: "r-1", userIds: ["u-2"] })
        .catch(ignore);
      await result.current.removeMember.mutateAsync({ roomId: "r-1", userId: "u-2" }).catch(ignore);
      await result.current.leave.mutateAsync("r-1").catch(ignore);
    });

    // Create and save are absent: their dialogs put the refusal under the field.
    expect(vi.mocked(toast.error).mock.calls.map(([message]) => message)).toEqual([
      "A room with this name exists",
      "A room with this name exists",
      "Not in this room",
      "A room with this name exists",
    ]);
    expect(toast.success).not.toHaveBeenCalled();
  });
});
