import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { UnreadChatsCount, UnreadRoomsCount } from "./unread-count";
import { apiClient } from "@/lib/api-client";
import { useOrgStore } from "@/stores/org-store";
import { room, wrapper } from "@/test-utils/rooms";
import type { Room } from "@/types/room";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn() } };
});

let rooms: Room[];
let chats: number;

beforeEach(() => {
  useOrgStore.setState({ activeOrgId: "o-1" });
  rooms = [];
  chats = 0;
  vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
    path === "/conversations/unread-count"
      ? { count: chats }
      : { items: rooms, total: rooms.length },
  );
});

it("counts the chats with a new answer, and stops at 99", async () => {
  chats = 120;
  render(<UnreadChatsCount collapsed={false} />, { wrapper });
  expect(await screen.findByLabelText("120 chats with new answers")).toHaveTextContent("99+");
});

it("adds up the rooms' unread messages, leaving out archived and muted ones", async () => {
  rooms = [
    room({ unread_count: 3, muted: true, mentioned: true }),
    room({ id: "r-2", unread_count: 2 }),
    room({ id: "r-3", unread_count: 9, is_archived: true }),
  ];
  const { unmount } = render(<UnreadRoomsCount collapsed={false} />, { wrapper });
  expect(await screen.findByLabelText("2 unread messages")).toHaveTextContent("2");
  unmount();
  render(<UnreadRoomsCount collapsed />, { wrapper });
  expect(await screen.findByLabelText("2 unread messages")).toBeEmptyDOMElement();
});

it("says nothing when all is read", async () => {
  const { container } = render(<UnreadRoomsCount collapsed={false} />, { wrapper });
  await vi.waitFor(() => expect(apiClient.get).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});
