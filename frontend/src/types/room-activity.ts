import type { TaskStatus } from "@/lib/tasks-api";
import type { ChatPerson } from "@/types/conversation";

export type RoomMarkKind = "pin" | "decision";

/** A message in the room, as much of it as a list pointing at it needs. */
export interface RoomMessageRef {
  message_id: string;
  /** The message heading the thread it is in; null on the room's own line. */
  thread_id: string | null;
  author: ChatPerson | null;
  agent_id: string | null;
  written_at: string;
}

export interface RoomMark extends RoomMessageRef {
  kind: RoomMarkKind;
  text: string;
  marked_by: ChatPerson | null;
  marked_at: string;
}

export interface RoomPoll {
  message_id: string;
  question: string;
  options: { text: string; voters: ChatPerson[] }[];
  multiple: boolean;
  closed: boolean;
  my_choices: number[];
  can_close: boolean;
}

export interface RoomTask {
  task_id: string;
  message_id: string;
  title: string;
  status: TaskStatus;
  assignee: ChatPerson | null;
  agent_id: string | null;
  due_at: string | null;
  table_id: string;
}

export interface RoomScheduledPost {
  id: string;
  content: string;
  send_at: string;
  /** Why it could not be sent when its time came. */
  refusal: string | null;
}

export interface RoomCallState {
  id: string;
  started_at: string;
  people: ChatPerson[];
  notes: string;
}

/** A call as the message about it shows it, going on or over. */
export interface RoomCallHeld {
  id: string;
  message_id: string;
  started_at: string;
  /** How long it lasted; null while it goes on, or where nobody saw it end. */
  minutes: number | null;
  people: ChatPerson[];
  notes: string;
}

/** Another member, and when they last had the room open. */
export interface RoomReader extends ChatPerson {
  read_at: string;
}

/** What a room keeps beside its messages, as this reader sees it. */
export interface RoomActivity {
  pins: RoomMark[];
  decisions: RoomMark[];
  polls: RoomPoll[];
  tasks: RoomTask[];
  /** Whether this reader may hand out and move tasks. */
  can_edit_tasks: boolean;
  /** The reader's own, soonest first. */
  scheduled: RoomScheduledPost[];
  call: RoomCallState | null;
  calls: RoomCallHeld[];
  readers: RoomReader[];
}

export interface RoomSearchHit extends RoomMessageRef {
  excerpt: string;
  files: string[];
}

export interface RoomCatchUp {
  since: string;
  message_count: number;
  people: ChatPerson[];
  agent_ids: string[];
  decisions: RoomMark[];
  for_you: RoomSearchHit[];
  files: RoomSearchHit[];
  polls: RoomPoll[];
  tasks: RoomTask[];
}

export interface RoomPollInput {
  question: string;
  options: string[];
  multiple: boolean;
}

export interface RoomTaskInput {
  title: string;
  assignee_user_id?: string;
  assignee_agent_id?: string;
}
