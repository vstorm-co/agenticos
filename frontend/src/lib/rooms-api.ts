/**
 * API client for rooms (#3902).
 *
 * Creating one needs `rooms:create`. Everything else is decided by membership on
 * the server: a room the caller may not see answers 404, the same as one that
 * does not exist, and only its owners manage it. What a room says is read through
 * `/conversations/{id}`, which admits its members.
 */

import { apiClient } from "./api-client";
import type { Room, RoomCreate, RoomList, RoomMemberList, RoomUpdate } from "@/types/room";

const room = (roomId: string) => `/rooms/${roomId}`;

/** Keep every joined room reachable from the sidebar, dashboard and chat header. */
export async function listRooms(
  organizationId: string | null,
  signal: AbortSignal,
): Promise<Room[]> {
  const read = (skip: number) =>
    apiClient.get<RoomList>(`/rooms?joined=true&skip=${skip}&limit=100`, {
      organizationId,
      signal,
    });
  const first = await read(0);
  const rooms = new Map(first.items.map((item) => [item.id, item]));
  // A concurrent join can shift the next page. Bound this refresh by the first
  // count and let the next invalidation collect any newly added rooms.
  let skip = first.items.length;
  while (skip > 0 && skip < first.total) {
    const next = await read(skip);
    if (!next.items.length) break;
    for (const item of next.items) rooms.set(item.id, item);
    skip += next.items.length;
  }
  return [...rooms.values()];
}

export const ROOM_PAGE_SIZE = 10;

export function listJoinableRooms(
  organizationId: string | null,
  page: number,
  signal: AbortSignal,
): Promise<RoomList> {
  return apiClient.get<RoomList>(
    `/rooms?joined=false&skip=${page * ROOM_PAGE_SIZE}&limit=${ROOM_PAGE_SIZE}`,
    { organizationId, signal },
  );
}

/** Refused with a 409 when another room in the organization has this name. */
export async function createRoom(input: RoomCreate): Promise<Room> {
  return apiClient.post<Room>("/rooms", input);
}

export async function updateRoom(roomId: string, input: RoomUpdate): Promise<Room> {
  return apiClient.patch<Room>(room(roomId), input);
}

/** Who is in a room; its members' to read. */
export async function listRoomMembers(roomId: string): Promise<RoomMemberList> {
  return apiClient.get<RoomMemberList>(`${room(roomId)}/members`);
}

/** Somebody already in the room stays as they are. */
export async function addRoomMembers(roomId: string, userIds: string[]): Promise<RoomMemberList> {
  return apiClient.post<RoomMemberList>(`${room(roomId)}/members`, { user_ids: userIds });
}

export async function removeRoomMember(roomId: string, userId: string): Promise<void> {
  await apiClient.delete(`${room(roomId)}/members/${userId}`);
}

/** Join an open room; somebody already in it is answered with the room. */
export async function joinRoom(roomId: string): Promise<Room> {
  return apiClient.post<Room>(`${room(roomId)}/join`);
}

/** Whether the reader's phone and browser tell them what is written in the room. */
export async function muteRoom(roomId: string, muted: boolean): Promise<Room> {
  return apiClient.put<Room>(`${room(roomId)}/muted`, { muted });
}

/** The owner leaving hands the room to whoever joined first. */
export async function leaveRoom(roomId: string): Promise<void> {
  await apiClient.post(`${room(roomId)}/leave`);
}

/** Every message that went with it: an agent's answer can be several. */
export async function removeRoomMessage(
  roomId: string,
  messageId: string,
  everyone: boolean,
): Promise<string[]> {
  const removed = await apiClient.delete<{ message_ids: string[] }>(
    room(roomId) + "/messages/" + encodeURIComponent(messageId) + "?everyone=" + String(everyone),
  );
  return removed.message_ids;
}

export interface RoomLinkDetails {
  title: string | null;
  description: string | null;
}

export function previewRoomLink(roomId: string, url: string): Promise<RoomLinkDetails> {
  return apiClient.post<RoomLinkDetails>(room(roomId) + "/link-preview", { url });
}
