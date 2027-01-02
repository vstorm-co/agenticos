/**
 * What a room keeps beside its messages (#3902): pins, decisions, polls, tasks,
 * messages waiting to be sent, search and the digest after an absence. The room's
 * members alone reach any of it, which the server decides.
 */

import { apiClient } from "./api-client";
import type { TaskStatus } from "./tasks-api";
import type { Room } from "@/types/room";
import type {
  RoomActivity,
  RoomCallState,
  RoomCatchUp,
  RoomMarkKind,
  RoomPollInput,
  RoomScheduledPost,
  RoomSearchHit,
  RoomTaskInput,
} from "@/types/room-activity";

const at = (roomId: string, path: string) => `/rooms/${roomId}/${path}`;

export function readRoomActivity(roomId: string, signal?: AbortSignal): Promise<RoomActivity> {
  return apiClient.get<RoomActivity>(at(roomId, "activity"), { signal });
}

export function searchRoom(
  roomId: string,
  query: string,
  skip: number,
  signal?: AbortSignal,
): Promise<{ items: RoomSearchHit[]; has_more: boolean }> {
  return apiClient.get(at(roomId, `search?q=${encodeURIComponent(query)}&skip=${skip}`), {
    signal,
  });
}

export function catchUpWithRoom(
  roomId: string,
  since: string,
  signal?: AbortSignal,
): Promise<RoomCatchUp> {
  return apiClient.get(at(roomId, `catch-up?since=${encodeURIComponent(since)}`), { signal });
}

export function markRoomMessage(
  roomId: string,
  messageId: string,
  kind: RoomMarkKind,
  text?: string,
): Promise<RoomActivity> {
  return apiClient.put(at(roomId, `messages/${messageId}/marks/${kind}`), { text });
}

export function unmarkRoomMessage(
  roomId: string,
  messageId: string,
  kind: RoomMarkKind,
): Promise<RoomActivity> {
  return apiClient.delete(at(roomId, `messages/${messageId}/marks/${kind}`));
}

export function startRoomPoll(roomId: string, poll: RoomPollInput): Promise<RoomActivity> {
  return apiClient.post(at(roomId, "polls"), poll);
}

/** The whole vote each time; an empty list takes it back. */
export function voteInRoom(
  roomId: string,
  messageId: string,
  choices: number[],
): Promise<RoomActivity> {
  return apiClient.put(at(roomId, `polls/${messageId}/vote`), { choices });
}

export function closeRoomPoll(roomId: string, messageId: string): Promise<RoomActivity> {
  return apiClient.post(at(roomId, `polls/${messageId}/close`));
}

export function makeRoomTask(
  roomId: string,
  messageId: string,
  task: RoomTaskInput,
): Promise<RoomActivity> {
  return apiClient.post(at(roomId, `messages/${messageId}/task`), task);
}

/** A task nobody has written about yet: its title is posted as the reader's message. */
export function addRoomTask(roomId: string, task: RoomTaskInput): Promise<RoomActivity> {
  return apiClient.post(at(roomId, "tasks"), task);
}

/** The same for a decision. */
export function addRoomDecision(roomId: string, text: string): Promise<RoomActivity> {
  return apiClient.post(at(roomId, "decisions"), { text });
}

export function setRoomTaskStatus(
  roomId: string,
  taskId: string,
  status: TaskStatus,
): Promise<RoomActivity> {
  return apiClient.put(at(roomId, `tasks/${taskId}/status`), { status });
}

/** Each answers with every message the reader has waiting in the room. */
export function scheduleRoomMessage(
  roomId: string,
  post: { content: string; mentioned_ids: string[]; send_at: string },
): Promise<RoomScheduledPost[]> {
  return apiClient.post(at(roomId, "scheduled"), post);
}

export function cancelRoomMessage(roomId: string, postId: string): Promise<RoomScheduledPost[]> {
  return apiClient.delete(at(roomId, `scheduled/${postId}`));
}

export function writeCallNotes(
  roomId: string,
  notes: string,
  writtenOver: string,
  callId: string,
): Promise<RoomCallState> {
  return apiClient.put(at(roomId, "call/notes"), {
    notes,
    written_over: writtenOver,
    call_id: callId,
  });
}

/**
 * The conversation with one colleague, begun if there is none; with `message`, also
 * said there in the reader's name. Its id makes a repeated request the same message.
 */
export function openDirectRoom(
  userId: string,
  message?: { text: string; id: string },
): Promise<Room> {
  return apiClient.post<Room>("/rooms/direct", {
    user_id: userId,
    ...(message ? { message: message.text, client_message_id: message.id } : {}),
  });
}
