import type { ChatPerson } from "@/types/conversation";

/** Who finds a room: everybody in the organization, or only the people put in it. */
export type RoomVisibility = "open" | "private";

/** What a member may do in a room: its owners manage it, everybody in it reads it. */
export type RoomRole = "owner" | "member";

/**
 * A conversation people share by membership (#3902).
 *
 * Listed to its members and, while it is open and not archived, to anybody in
 * the organization who may join it. What it says is for its members only.
 */
export interface Room {
  id: string;
  name: string;
  description: string | null;
  visibility: RoomVisibility;
  is_archived: boolean;
  member_count: number;
  /** The reader's role in the room; null when they are not in it. */
  my_role: RoomRole | null;
  /** The room everybody in the organization is in; nobody leaves, closes or archives it. */
  is_global?: boolean;
  /** Messages since the reader last opened it, their own left out; 0 outside it. */
  unread_count: number;
  /** Whether one of those unread messages names the reader. */
  mentioned: boolean;
  /** Whether the reader's phone and browser stay quiet about it; one naming them is told anyway. */
  muted?: boolean;
  /** The other person, where this is a conversation between two; null for a room. */
  direct: ChatPerson | null;
  /** When the reader last opened it; null before the first time. */
  last_read_at: string | null;
  /** How many people talk in the room's voice call now; 0 without one. */
  call_count: number;
  created_at: string;
  updated_at: string | null;
}

export interface RoomList {
  items: Room[];
  total: number;
}

export interface RoomMember {
  person: ChatPerson;
  role: RoomRole;
  joined_at: string;
}

export interface RoomMemberList {
  items: RoomMember[];
  total: number;
}

export interface RoomCreate {
  name: string;
  description?: string | null;
  visibility: RoomVisibility;
  member_ids: string[];
}

/** Only the fields sent change; `is_archived` alone an administrator may change too. */
export interface RoomUpdate {
  name?: string;
  description?: string | null;
  visibility?: RoomVisibility;
  is_archived?: boolean;
}
