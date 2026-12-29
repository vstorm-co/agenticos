import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  addRoomMembers,
  createRoom,
  joinRoom,
  leaveRoom,
  listRoomMembers,
  listRooms,
  removeRoomMember,
  updateRoom,
} from "./rooms-api";
import { apiClient } from "./api-client";

vi.mock("./api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

const ROOM = {
  id: "r-1",
  name: "Launch",
  description: null,
  visibility: "open",
  is_archived: false,
  member_count: 2,
  my_role: "owner",
  created_at: "2026-12-14T00:00:00Z",
  updated_at: null,
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the rooms API", () => {
  it("reads only the caller's joined rooms", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [ROOM], total: 1 });

    const signal = new AbortController().signal;
    await expect(listRooms("org", signal)).resolves.toEqual([ROOM]);
    expect(apiClient.get).toHaveBeenCalledWith("/rooms?joined=true&skip=0&limit=100", {
      organizationId: "org",
      signal,
    });
  });

  it("keeps later rooms, removes duplicates and stops if the last page disappears", async () => {
    const signal = new AbortController().signal;
    const later = { ...ROOM, id: "r-2" };
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: [ROOM], total: 4 })
      .mockResolvedValueOnce({ items: [ROOM, later], total: 4 })
      .mockResolvedValueOnce({ items: [], total: 0 });
    await expect(listRooms("org", signal)).resolves.toEqual([ROOM, later]);
    expect(apiClient.get).toHaveBeenLastCalledWith("/rooms?joined=true&skip=3&limit=100", {
      organizationId: "org",
      signal,
    });
  });

  it("creates a room with its first members", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(ROOM);
    const input = { name: "Launch", visibility: "private" as const, member_ids: ["u-2"] };

    await expect(createRoom(input)).resolves.toEqual(ROOM);
    expect(apiClient.post).toHaveBeenCalledWith("/rooms", input);
  });

  it("changes only what it is sent", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({ ...ROOM, is_archived: true });

    await updateRoom("r-1", { is_archived: true });
    expect(apiClient.patch).toHaveBeenCalledWith("/rooms/r-1", { is_archived: true });
  });

  it("reads, adds and removes a room's members by the room's id", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(apiClient.post).mockResolvedValue({ items: [], total: 0 });

    await listRoomMembers("r-1");
    await addRoomMembers("r-1", ["u-2", "u-3"]);
    await removeRoomMember("r-1", "u-2");

    expect(apiClient.get).toHaveBeenCalledWith("/rooms/r-1/members");
    expect(apiClient.post).toHaveBeenCalledWith("/rooms/r-1/members", {
      user_ids: ["u-2", "u-3"],
    });
    expect(apiClient.delete).toHaveBeenCalledWith("/rooms/r-1/members/u-2");
  });

  it("joins and leaves a room through its own routes", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(ROOM);

    await expect(joinRoom("r-1")).resolves.toEqual(ROOM);
    await leaveRoom("r-1");

    expect(apiClient.post).toHaveBeenNthCalledWith(1, "/rooms/r-1/join");
    expect(apiClient.post).toHaveBeenNthCalledWith(2, "/rooms/r-1/leave");
  });
});
