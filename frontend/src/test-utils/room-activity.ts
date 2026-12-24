import type { RoomActivity, RoomMark, RoomPoll, RoomTask } from "@/types/room-activity";

const person = (id: string, name: string) => ({
  user_id: id,
  name,
  has_avatar: false,
  avatar_color: null,
});

export const ADA = person("u-ada", "Ada"); // i18n-exempt: fixture name, not copy
export const GRACE = person("u-grace", "Grace"); // i18n-exempt: fixture name, not copy

const WRITTEN = "2026-12-14T09:00:00Z";

export function activity(overrides: Partial<RoomActivity> = {}): RoomActivity {
  return {
    pins: [],
    decisions: [],
    polls: [],
    tasks: [],
    can_edit_tasks: true,
    scheduled: [],
    call: null,
    calls: [],
    readers: [],
    ...overrides,
  };
}

export function mark(overrides: Partial<RoomMark> = {}): RoomMark {
  return {
    message_id: "m-1",
    thread_id: null,
    author: ADA,
    agent_id: null,
    written_at: WRITTEN,
    kind: "pin",
    text: "The plan", // i18n-exempt: fixture, not copy
    marked_by: GRACE,
    marked_at: WRITTEN,
    ...overrides,
  };
}

export function poll(overrides: Partial<RoomPoll> = {}): RoomPoll {
  return {
    message_id: "m-1",
    question: "Lunch?",
    options: [
      { text: "Pizza", voters: [GRACE] },
      { text: "Sushi", voters: [] },
    ],
    multiple: false,
    closed: false,
    my_choices: [],
    can_close: true,
    ...overrides,
  };
}

export function task(overrides: Partial<RoomTask> = {}): RoomTask {
  return {
    task_id: "t-1",
    message_id: "m-1",
    title: "Call the printer", // i18n-exempt: fixture, not copy
    status: "planned",
    assignee: GRACE,
    agent_id: null,
    due_at: null,
    table_id: "tb-1",
    ...overrides,
  };
}
