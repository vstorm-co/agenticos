/**
 * Meeting bots in the console (#2093): the meetings a person may read, one
 * meeting's transcript, summary, action items and chat, and the calls on their
 * own connected calendars with the bot due for each.
 */

import { apiClient } from "./api-client";

export type MeetingStatus = "joining" | "waiting" | "in_call" | "ended" | "failed";

export interface MeetingItem {
  id: string;
  title: string | null;
  platform: string;
  status: MeetingStatus;
  project_id: string | null;
  series_id: string | null;
  transcript_lines: number;
  created_at: string;
  joined_at: string | null;
  ended_at: string | null;
  /** The reader sent the bot, so they may correct and share it. */
  owned: boolean;
}

export interface MeetingDetail extends MeetingItem {
  url: string;
  guest_name: string;
  captions_on: boolean;
  chat_notice_sent: boolean | null;
  records_audio: boolean;
  answers_chat: boolean;
  shows_avatar: boolean;
  final_status: string | null;
  current_version: number;
  leave_reason: string | null;
  error: string | null;
  last_caption_at: string | null;
  stop_requested_at: string | null;
  revision: number;
  current_summary: number | null;
  audio_deleted_at: string | null;
  transcript_erased_at: string | null;
  summary_erased_at: string | null;
  records_erased_at: string | null;
  /** The pass over the recording or a summary is still being written after the call. */
  processing: boolean;
}

/** The parts of a meeting deleted for good while the meeting itself stays. */
export interface MeetingErase {
  audio: boolean;
  transcript: boolean;
  summary: boolean;
  records: boolean;
}

export interface MeetingAsk {
  conversation_id: string;
  agent_id: string | null;
}

export interface TranscriptLine {
  seq: number;
  source: string;
  speaker: string;
  /** Who the speaker is, as corrected. */
  name: string;
  text: string;
  spoken_at: string;
}

export interface Transcript {
  version: number;
  revision: number;
  lines: TranscriptLine[];
}

export type TranscriptOrigin = "live" | "final" | "edit";

/** A transcript version: the captions, a pass over the audio, or a corrected copy. */
export interface TranscriptVersion {
  number: number;
  origin: TranscriptOrigin;
  status: "building" | "ready" | "failed";
  lines: number;
  based_on: number | null;
  created_at: string;
}

export type CandidateState = "proposed" | "added" | "dismissed";

export interface TaskCandidate {
  id: string;
  title: string;
  details: string;
  assignee_name: string | null;
  due_at: string | null;
  clear: boolean;
  state: CandidateState;
  task_id: string | null;
}

export interface Summary {
  number: number;
  status: "queued" | "running" | "ready" | "failed";
  body: string;
  decisions: string[];
  tasks: TaskCandidate[];
  error: string | null;
  created_at: string;
}

export interface ChatMessage {
  seq: number;
  sender: string | null;
  text: string;
  said_at: string;
  answer_status: "queued" | "running" | "answered" | "failed" | "skipped" | null;
  reply: string | null;
  reply_sent: boolean | null;
  run_id: string | null;
}

export interface Participant {
  id: string;
  name: string;
  email: string | null;
  user_id: string | null;
  source: string;
}

export type AutoJoin = "off" | "all" | "not_one_on_one" | "selected";

export interface CalendarSettings {
  auto_join: AutoJoin;
  agent_id: string | null;
  series_keys: string[];
  synced_at: string | null;
  sync_error: string | null;
}

export type CalendarSettingsWrite = Pick<
  CalendarSettings,
  "auto_join" | "agent_id" | "series_keys"
>;

export type CalendarJoinStatus = "scheduled" | "sent" | "skipped" | "cancelled" | "failed";

export interface CalendarJoin {
  id: string;
  event_key: string;
  status: CalendarJoinStatus;
  source: "manual" | "rule";
  meeting_id: string | null;
  error: string | null;
}

export interface UpcomingMeeting {
  event_key: string;
  series_key: string | null;
  title: string | null;
  platform: string;
  url: string;
  starts_at: string;
  ends_at: string;
  attendees: string[];
  one_on_one: boolean;
  declined: boolean;
  rule_sends_bot: boolean;
  join: CalendarJoin | null;
}

export interface UpcomingMeetings {
  items: UpcomingMeeting[];
  /** How many connected calendars were read. */
  calendars: number;
  errors: string[];
  settings: CalendarSettings | null;
}

export interface SendBot {
  url: string;
  agent_id: string | null;
  /** The same key returns the meeting it made, so a second click sends no second bot. */
  request_key: string;
}

const base = (id: string) => `/meetings/${id}`;

export interface MeetingListPage {
  items: MeetingItem[];
  total: number;
}

/** How many meetings one page of the list holds. */
export const MEETING_PAGE_SIZE = 50;

export const listMeetings = (skip = 0) =>
  apiClient.get<MeetingListPage>("/meetings", {
    params: { skip: String(skip), limit: String(MEETING_PAGE_SIZE) },
  });

export const getMeeting = (id: string) => apiClient.get<MeetingDetail>(base(id));

export const sendBot = (body: SendBot) => apiClient.post<MeetingDetail>("/meetings", body);

export const leaveMeeting = (id: string) => apiClient.post<MeetingDetail>(`${base(id)}/leave`);

export const deleteMeeting = (id: string) => apiClient.delete<void>(base(id));

export const eraseMeeting = (id: string, parts: MeetingErase) =>
  apiClient.post<MeetingDetail>(`${base(id)}/erase`, parts);

export const askAboutMeeting = (id: string) => apiClient.post<MeetingAsk>(`${base(id)}/ask`);

/** The version read, or the one numbered `version`. */
export function getTranscript(id: string, version?: number) {
  const params = version === undefined ? undefined : { version: String(version) };
  return apiClient.get<Transcript>(`${base(id)}/transcript`, { params });
}

export const listVersions = (id: string) =>
  apiClient.get<TranscriptVersion[]>(`${base(id)}/versions`);

/** Make `version` the one everybody reads; refused once the meeting moved past `revision`. */
export const chooseVersion = (id: string, version: number, revision: number) =>
  apiClient.patch<MeetingDetail>(base(id), {
    expected_revision: revision,
    current_version: version,
  });

export const getSummary = (id: string) => apiClient.get<Summary>(`${base(id)}/summary`);

export const getChat = (id: string) => apiClient.get<ChatMessage[]>(`${base(id)}/chat`);

export const listParticipants = (id: string) =>
  apiClient.get<Participant[]>(`${base(id)}/participants`);

export const addTasks = (id: string, candidateIds: string[]) =>
  apiClient.post<TaskCandidate[]>(`${base(id)}/tasks`, { candidate_ids: candidateIds });

export const dismissTask = (id: string, candidateId: string) =>
  apiClient.patch<TaskCandidate>(`${base(id)}/tasks/${candidateId}`, { state: "dismissed" });

export const listUpcoming = () => apiClient.get<UpcomingMeetings>("/meetings/calendar");

export const getCalendarSettings = () =>
  apiClient.get<CalendarSettings>("/meetings/calendar/settings");

export const setCalendarSettings = (body: CalendarSettingsWrite) =>
  apiClient.put<CalendarSettings>("/meetings/calendar/settings", body);

export const sendToCalendarCall = (eventKey: string) =>
  apiClient.post<CalendarJoin>("/meetings/calendar/send", { event_key: eventKey });

export const skipCalendarCall = (eventKey: string) =>
  apiClient.post<CalendarJoin>("/meetings/calendar/skip", { event_key: eventKey });

/** The bot is on its way into the call or in it, so what it captures still changes. */
export function isLive(status: MeetingStatus): boolean {
  return status === "joining" || status === "waiting" || status === "in_call";
}
