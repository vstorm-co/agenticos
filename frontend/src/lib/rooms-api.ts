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

/** The rooms the caller is in, and the open ones they may join, by name. */
export async function listRooms(): Promise<RoomList> {
  return apiClient.get<RoomList>("/rooms");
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

/** The owner leaving hands the room to whoever joined first. */
export async function leaveRoom(roomId: string): Promise<void> {
  await apiClient.post(`${room(roomId)}/leave`);
}
