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
  /** Why transcribing the recording failed, when `final_status` is `failed`. */
  final_error: string | null;
  /** How many recorded minutes are kept. */
  audio_segments: number;
  audio_gap_ms: number;
  audio_deleted_at: string | null;
  transcript_erased_at: string | null;
  summary_erased_at: string | null;
  records_erased_at: string | null;
  /** The pass over the recording or a summary is still being written after the call. */
  processing: boolean;
  /** What the meeting holds now; a part deleted once can be made again and deleted again. */
  kept: MeetingErase;
  /** For its owner: removing a deleted recording's files, until a day after it finished. */
  file_removal: FileRemoval | null;
}

/**
 * Removing a deleted recording's files from storage, which happens after the delete:
 * `removing` until storage confirms they are gone, and `failed` once every attempt
 * failed, when the files stay stored until it is tried again.
 */
export interface FileRemoval {
  id: string;
  meeting_id: string;
  /** The whole meeting was deleted, not only its recording. */
  whole: boolean;
  meeting_created_at: string;
  status: "removing" | "done" | "failed";
  error: string | null;
  created_at: string;
  finished_at: string | null;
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
  /** The day it was promised for, as `YYYY-MM-DD`: a calendar day in no time zone. */
  due_on: string | null;
  /** The line of its summary's transcript version it was said in. */
  line_seq: number | null;
  clear: boolean;
  state: CandidateState;
  task_id: string | null;
  /** The task board's table it was written to. */
  task_table_id: string | null;
}

/** Why a summary added, posted and remembered nothing on its own. */
export type SummaryHold = "transcript_incomplete" | "changed";

export type SummaryPreset = "general" | "project" | "sales";

/** A place the first summary goes on its own, as the meeting's settings say. */
export type DeliveryEffect = "tasks" | "conversation" | "notification" | "memory";

/** Why a delivery had nothing to do, or was no longer the owner's to make. */
export type DeliverySkip =
  "nothing_to_add" | "conversation_unavailable" | "other_project" | "no_memory";

/** How delivering the first summary to one place went, its last attempt. */
export interface SummaryDelivery {
  effect: DeliveryEffect;
  status: "delivered" | "failed" | "skipped";
  /** Why it failed; for `skipped`, a `DeliverySkip`. */
  detail: string | null;
  at: string;
}

/** One summary: the assistant's, or a person's edit of one. */
export interface SummaryVersion {
  number: number;
  origin: "assistant" | "edit";
  status: "queued" | "running" | "ready" | "failed";
  preset: SummaryPreset | null;
  /** The transcript version it was written from. */
  transcript_version: number | null;
  /** The summary an edit was copied from. */
  based_on: number | null;
  held: SummaryHold | null;
  /** Where the first summary went on its own; empty for any other. */
  deliveries: SummaryDelivery[];
  error: string | null;
  created_at: string;
}

export interface Summary extends SummaryVersion {
  body: string;
  decisions: string[];
  /** The project the assistant thinks the meeting belongs to, for its owner to accept. */
  proposed_project_id: string | null;
  tasks: TaskCandidate[];
}

/** One side of a comparison: which summary, and the transcript version it was written from. */
export interface ComparedSummary {
  number: number;
  origin: SummaryVersion["origin"];
  preset: SummaryPreset | null;
  transcript_version: number | null;
  based_on: number | null;
  created_at: string;
}

/** A transcript line one version words differently from the other, or has alone. */
export interface ComparedLine {
  before_seq: number | null;
  before_speaker: string | null;
  before_text: string | null;
  after_seq: number | null;
  after_speaker: string | null;
  after_text: string | null;
}

export interface ComparedDecision {
  text: string;
  change: "added" | "removed";
  /** The transcript line it was agreed in, in `version`. */
  line: number | null;
  version: number | null;
}

export interface ComparedTaskSide {
  title: string;
  assignee_name: string | null;
  due_on: string | null;
  line: number | null;
  version: number | null;
}

/** An action item the two summaries hear differently, or only one of them hears. */
export type ComparedTask = {
  changed: BoardChange[];
  /** The board task the item is: either summary read leaves it as the board has it. */
  on_board: { title: string; status: string; due_at: string | null; task_table_id: string } | null;
} & (
  | { change: "added"; before: null; after: ComparedTaskSide }
  | { change: "removed"; before: ComparedTaskSide; after: null }
  | { change: "changed"; before: ComparedTaskSide; after: ComparedTaskSide }
);

/** What reading another summary instead of the one read would change. */
export interface SummaryComparison {
  read: ComparedSummary;
  other: ComparedSummary;
  /** Null when both were written from the same transcript version. */
  transcript: {
    before_version: number;
    before_origin: string;
    after_version: number;
    after_origin: string;
    lines: ComparedLine[];
    /** Changed lines past those listed. */
    more: number;
  } | null;
  decisions: ComparedDecision[];
  kept_decisions: number;
  tasks: ComparedTask[];
  /** Items both hear alike. */
  same_tasks: number;
}

export const getSummaryComparison = (id: string, number: number) =>
  apiClient.get<SummaryComparison>(`${base(id)}/summaries/${number}/comparison`);

/** A correction of an action item before it is added; only the fields given change. */
export interface TaskCandidateEdit {
  title?: string;
  /** Empty clears the owner. */
  assignee_name?: string;
  due_on?: string | null;
}

/** A change to the meeting itself; only the fields given change. */
export interface MeetingChange {
  project_id?: string | null;
  remember_project_for_series?: boolean;
  leave_series?: boolean;
}

export interface MeetingShare {
  user_id: string;
  email: string;
  full_name: string | null;
  created_at: string;
}

/** A member recognized among the participants by e-mail who cannot read the meeting yet. */
export interface ShareProposal {
  user_id: string;
  email: string;
  full_name: string | null;
  names: string[];
}

export interface MeetingAttachment {
  id: string;
  kind: "note" | "file" | "meeting";
  title: string;
  note: string | null;
  chat_file_id: string | null;
  linked_meeting_id: string | null;
  created_at: string;
}

/** One scope's assistant settings; a field left `null` takes the wider scope's. */
export interface AssistantSettings {
  preset: SummaryPreset | null;
  instructions: string | null;
  auto_add_tasks: boolean | null;
  post_to_conversation: boolean | null;
  notify: boolean | null;
  remember_decisions: boolean | null;
}

export type AssistantToggle =
  "auto_add_tasks" | "post_to_conversation" | "notify" | "remember_decisions";

export type SettingsSource = "meeting" | "series" | "project" | "default";

export interface MeetingAssistant {
  own: AssistantSettings;
  effective: {
    preset: SummaryPreset;
    instructions: string[];
    sources: Partial<Record<AssistantToggle | "preset", SettingsSource>>;
  } & Record<AssistantToggle, boolean>;
}

/** A correction to the meeting, as its history keeps it. */
export interface Correction {
  revision: number;
  kind:
    "line" | "speaker" | "title" | "project" | "version" | "summary" | "summary_version" | "series";
  target: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  user_id: string | null;
  created_at: string;
}

/** A corrected line: its text, who said it, or both. */
export interface LineCorrection {
  text?: string;
  speaker?: string;
}

/** Who a speaker in the transcript is; an e-mail links them to the member who has it. */
export interface SpeakerMapping {
  speaker: string;
  name: string;
  email?: string | null;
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
  /** The captions' name for them; none for a calendar invitee nobody heard. */
  speaker: string | null;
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

/** The rule and its agent; the followed series change one at a time, with `followSeries`. */
export type CalendarSettingsWrite = Pick<CalendarSettings, "auto_join" | "agent_id">;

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
  /** The person declined it: no rule sends a bot, one they send still goes. */
  declined: boolean;
  /** Its organizer cancelled it: no bot goes. */
  cancelled: boolean;
  rule_sends_bot: boolean;
  join: CalendarJoin | null;
}

export interface UpcomingMeetings {
  items: UpcomingMeeting[];
  /** How many connected calendars were read. */
  calendars: number;
  errors: string[];
  /** Calendars with more calls than one read takes: the list may miss some. */
  incomplete: number;
  settings: CalendarSettings | null;
}

export interface SendBot {
  url: string;
  agent_id: string | null;
  /** The project the meeting goes to; null leaves it to the one its series remembers. */
  project_id: string | null;
  /** The same key returns the meeting it made, so a second click sends no second bot. */
  request_key: string;
}

export type MeetingPlatform = "google_meet" | "teams";

/** One thing a bot sent now depends on: `blocked` refuses the send, `warning` loses something. */
export interface ReadinessCheck {
  key: "sandbox" | "workers" | "capacity" | "agent" | "speech_to_text" | "join";
  status: "ok" | "warning" | "blocked";
  code: string;
  /** The limit a full `capacity` reached. */
  limit: number | null;
}

export interface MeetingReadiness {
  ready: boolean;
  checks: ReadinessCheck[];
}

/** The platform a link is on, as far as its host tells; the server checks the whole link. */
export function platformOf(url: string): MeetingPlatform | null {
  let host: string;
  try {
    host = new URL(url.trim()).hostname.toLowerCase();
  } catch {
    return null;
  }
  if (host === "meet.google.com") return "google_meet";
  return host.endsWith("teams.microsoft.com") || host.endsWith("teams.live.com") ? "teams" : null;
}

/** Whether a bot sent as `agentId`, or the AgenticOS agent, would join and what it would do. */
export const getReadiness = (agentId: string | null, platform: MeetingPlatform | null) =>
  apiClient.get<MeetingReadiness>("/meetings/readiness", {
    params: {
      ...(agentId === null ? {} : { agent_id: agentId }),
      ...(platform === null ? {} : { platform }),
    },
  });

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

/** Transcribe the recording again after the pass over it failed or could not run. */
export const transcribeAgain = (id: string) =>
  apiClient.post<MeetingDetail>(`${base(id)}/transcribe`);

/** Delete the meeting; the removal returned says when its recording's files are gone. */
export const deleteMeeting = (id: string) => apiClient.delete<FileRemoval>(base(id));

/** The person's removals that have not finished, newest first. */
export const listFileRemovals = () => apiClient.get<FileRemoval[]>("/meetings/file-removals");

export const getFileRemoval = (id: string) =>
  apiClient.get<FileRemoval>(`/meetings/file-removals/${id}`);

/** Try a failed removal again. */
export const retryFileRemoval = (id: string) =>
  apiClient.post<FileRemoval>(`/meetings/file-removals/${id}/retry`);

export const eraseMeeting = (id: string, parts: MeetingErase) =>
  apiClient.post<MeetingDetail>(`${base(id)}/erase`, parts);

export const askAboutMeeting = (id: string) => apiClient.post<MeetingAsk>(`${base(id)}/ask`);

/** The version read, or the one numbered `version`. */
/** A version's lines; with `after`, only those added after line `after`. */
export function getTranscript(id: string, version?: number | null, after?: number) {
  const params: Record<string, string> = {};
  if (version != null) params.version = String(version);
  if (after !== undefined) params.after = String(after);
  return apiClient.get<Transcript>(`${base(id)}/transcript`, {
    params: Object.keys(params).length ? params : undefined,
  });
}

export const listVersions = (id: string) =>
  apiClient.get<TranscriptVersion[]>(`${base(id)}/versions`);

/** Make `version` the one everybody reads; refused once the meeting moved past `revision`. */
export const chooseVersion = (id: string, version: number, revision: number) =>
  apiClient.patch<MeetingDetail>(base(id), {
    expected_revision: revision,
    current_version: version,
  });

/** The summary read, or summary `number` when another one is looked at. */
export function getSummary(id: string, number?: number | null) {
  const params = number == null ? undefined : { number: String(number) };
  return apiClient.get<Summary>(`${base(id)}/summary`, { params });
}

export const listSummaries = (id: string) =>
  apiClient.get<SummaryVersion[]>(`${base(id)}/summaries`);

/** Make summary `number` the one everybody reads; refused once the meeting moved on. */
export const chooseSummary = (id: string, number: number, revision: number) =>
  apiClient.patch<MeetingDetail>(base(id), {
    expected_revision: revision,
    current_summary: number,
  });

/** Ask for another summary, to review beside the one read. */
export const requestSummary = (id: string, preset: SummaryPreset | null) =>
  apiClient.post<SummaryVersion>(`${base(id)}/summaries`, { preset });

/** Edit the summary read; the first edit copies it into a version of the owner's own. */
export const editSummary = (id: string, revision: number, body: string, decisions: string[]) =>
  apiClient.patch<Summary>(`${base(id)}/summary`, {
    expected_revision: revision,
    body,
    decisions,
  });

export const correctLine = (id: string, seq: number, revision: number, change: LineCorrection) =>
  apiClient.patch<TranscriptLine>(`${base(id)}/transcript/${seq}`, {
    expected_revision: revision,
    ...change,
  });

export const mapSpeaker = (id: string, revision: number, mapping: SpeakerMapping) =>
  apiClient.put<Participant>(`${base(id)}/speakers`, {
    expected_revision: revision,
    ...mapping,
  });

/** The meeting's corrections, newest first. */
export const listHistory = (id: string) => apiClient.get<Correction[]>(`${base(id)}/history`);

/** The call's chat; with `after`, only the messages after message `after`. */
export const getChat = (id: string, after?: number) =>
  apiClient.get<ChatMessage[]>(
    `${base(id)}/chat`,
    after === undefined ? undefined : { params: { after: String(after) } },
  );

export const listParticipants = (id: string) =>
  apiClient.get<Participant[]>(`${base(id)}/participants`);

/** Deliver once more the one place summary `number`'s delivery failed, and nothing else. */
export const redeliverSummary = (id: string, number: number, effect: DeliveryEffect) =>
  apiClient.post<Summary>(`${base(id)}/summaries/${number}/redeliver`, { effect });

export const addTasks = (id: string, candidateIds: string[]) =>
  apiClient.post<TaskCandidate[]>(`${base(id)}/tasks`, { candidate_ids: candidateIds });

export const dismissTask = (id: string, candidateId: string) =>
  apiClient.patch<TaskCandidate>(`${base(id)}/tasks/${candidateId}`, { state: "dismissed" });

export const editTask = (id: string, candidateId: string, change: TaskCandidateEdit) =>
  apiClient.patch<TaskCandidate>(`${base(id)}/tasks/${candidateId}`, change);

export type BoardChange = "title" | "assignee" | "due";

/** An action item the series' next meeting follows up, as the task board has it now. */
export interface PreparedItem {
  candidate_id: string;
  /** The task's title on the board; a suggestion's as heard. */
  title: string;
  heard_title: string;
  assignee_name: string | null;
  /** The task's status on the board; null for a suggestion. */
  status: string | null;
  due_at: string | null;
  heard_due_on: string | null;
  task_table_id: string | null;
  /** What people changed on the board since the item was added. */
  changed: BoardChange[];
}

/** The series' latest meeting with a summary, which its next meeting follows up. */
export interface PreparationSource {
  meeting_id: string;
  title: string | null;
  platform: string;
  created_at: string;
  summary_number: number;
  revision: number;
  /** The summary read is a person's edit. */
  by_person: boolean;
  /** The reader sent it, so may take it out of the series. */
  owned: boolean;
}

/** What the series' next meeting starts from: decisions, open tasks, and what changed. */
export interface MeetingPreparation {
  /** Null when no meeting of the series the reader may read has a summary. */
  source: PreparationSource | null;
  decisions: string[];
  open: PreparedItem[];
  closed: PreparedItem[];
  suggested: PreparedItem[];
}

export const getPreparation = (id: string) =>
  apiClient.get<MeetingPreparation>(`${base(id)}/preparation`);

/** Change the meeting's project or series; refused once the meeting moved past `revision`. */
export const changeMeeting = (id: string, revision: number, change: MeetingChange) =>
  apiClient.patch<MeetingDetail>(base(id), { expected_revision: revision, ...change });

export const listShares = (id: string) => apiClient.get<MeetingShare[]>(`${base(id)}/shares`);

export const listShareProposal = (id: string) =>
  apiClient.get<ShareProposal[]>(`${base(id)}/share-proposal`);

export const shareMeeting = (id: string, userId: string) =>
  apiClient.post<void>(`${base(id)}/shares`, { user_id: userId });

export const unshareMeeting = (id: string, userId: string) =>
  apiClient.delete<void>(`${base(id)}/shares/${userId}`);

export const listAttachments = (id: string) =>
  apiClient.get<MeetingAttachment[]>(`${base(id)}/attachments`);

export const addNote = (id: string, title: string, note: string) =>
  apiClient.post<MeetingAttachment>(`${base(id)}/attachments`, { kind: "note", title, note });

export const removeAttachment = (id: string, attachmentId: string) =>
  apiClient.delete<void>(`${base(id)}/attachments/${attachmentId}`);

export const getMeetingAssistant = (id: string) =>
  apiClient.get<MeetingAssistant>(`${base(id)}/assistant`);

export const setMeetingAssistant = (id: string, settings: AssistantSettings) =>
  apiClient.put<MeetingAssistant>(`${base(id)}/assistant`, settings);

export const listUpcoming = () => apiClient.get<UpcomingMeetings>("/meetings/calendar");

export const getCalendarSettings = () =>
  apiClient.get<CalendarSettings>("/meetings/calendar/settings");

export const setCalendarSettings = (body: CalendarSettingsWrite) =>
  apiClient.put<CalendarSettings>("/meetings/calendar/settings", body);

/** Follow one series with a `selected` rule, or stop; the others stay as they are. */
export const followSeries = (seriesKey: string, follow: boolean) =>
  apiClient.post<CalendarSettings>("/meetings/calendar/series", {
    series_key: seriesKey,
    follow,
  });

export const sendToCalendarCall = (eventKey: string) =>
  apiClient.post<CalendarJoin>("/meetings/calendar/send", { event_key: eventKey });

export const skipCalendarCall = (eventKey: string) =>
  apiClient.post<CalendarJoin>("/meetings/calendar/skip", { event_key: eventKey });

/** The bot is on its way into the call or in it, so what it captures still changes. */
export function isLive(status: MeetingStatus): boolean {
  return status === "joining" || status === "waiting" || status === "in_call";
}
