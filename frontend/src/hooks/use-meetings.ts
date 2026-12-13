"use client";

import {
  skipToken,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  addNote,
  addTasks,
  askAboutMeeting,
  changeMeeting,
  chooseSummary,
  chooseVersion,
  correctLine,
  deleteMeeting,
  dismissTask,
  editSummary,
  editTask,
  eraseMeeting,
  followSeries,
  getCalendarSettings,
  getChat,
  getFileRemoval,
  getMeeting,
  getMeetingAssistant,
  getPreparation,
  getReadiness,
  getSummary,
  getSummaryComparison,
  getTranscript,
  isLive,
  leaveMeeting,
  listAttachments,
  listFileRemovals,
  listHistory,
  listMeetings,
  listParticipants,
  listShareProposal,
  listShares,
  listSummaries,
  listUpcoming,
  listVersions,
  mapSpeaker,
  redeliverSummary,
  removeAttachment,
  requestSummary,
  retryFileRemoval,
  sendBot,
  sendToCalendarCall,
  setCalendarSettings,
  setMeetingAssistant,
  shareMeeting,
  skipCalendarCall,
  transcribeAgain,
  unshareMeeting,
  type AssistantSettings,
  type CalendarSettings,
  type CalendarSettingsWrite,
  type ChatMessage,
  type DeliveryEffect,
  type FileRemoval,
  type LineCorrection,
  type MeetingChange,
  type MeetingDetail,
  type MeetingErase,
  type MeetingItem,
  type MeetingListPage,
  type MeetingPlatform,
  type SendBot,
  type SpeakerMapping,
  type SummaryPreset,
  type TaskCandidateEdit,
  type Transcript,
  type TranscriptLine,
} from "@/lib/meetings-api";
import { qk } from "@/lib/query-keys";

/** How often a meeting whose bot is in the call is read again. */
export const LIVE_REFRESH_MS = 5_000;

const holdsLive = (page: MeetingListPage) => page.items.some((meeting) => isLive(meeting.status));

/**
 * The meetings the person may read, newest first (#2093). Read again every few
 * seconds while a bot of theirs is on its way in or in a call, so its status moves.
 */
export function useMeetings() {
  const query = useInfiniteQuery({
    queryKey: qk.meetings.list(),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => listMeetings(pageParam),
    // An offset page: the next one starts after every meeting read so far.
    getNextPageParam: (last, pages) => {
      const read = pages.reduce((sum, page) => sum + page.items.length, 0);
      return last.items.length > 0 && read < last.total ? read : undefined;
    },
    refetchInterval: (current) =>
      current.state.data?.pages.some(holdsLive) ? LIVE_REFRESH_MS : false,
  });
  // A meeting sent while older pages load shifts them by one; it is shown once.
  const seen = new Set<string>();
  const meetings: MeetingItem[] = [];
  for (const meeting of (query.data?.pages ?? []).flatMap((page) => page.items)) {
    if (seen.has(meeting.id)) continue;
    seen.add(meeting.id);
    meetings.push(meeting);
  }
  return {
    meetings,
    total: query.data?.pages.at(-1)?.total ?? 0,
    hasMore: query.hasNextPage,
    loadMore: () => void query.fetchNextPage(),
    isLoadingMore: query.isFetchingNextPage,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}

/** Whether a question to the bot is still waiting for its answer. */
function answering(messages: ChatMessage[] | undefined): boolean {
  return !!messages?.some(
    (message) =>
      !message.reply && (message.answer_status === "queued" || message.answer_status === "running"),
  );
}

/** In the order the lines were said: a minute heard late is added after what followed it. */
function bySaid(a: TranscriptLine, b: TranscriptLine): number {
  return Date.parse(a.spoken_at) - Date.parse(b.spoken_at) || a.seq - b.seq;
}

/**
 * The transcript read so far, brought up to date with only the lines added since. A
 * correction or another version changes what was read, so then it is read whole.
 */
export async function followTranscript(
  id: string,
  read: Transcript | undefined,
): Promise<Transcript> {
  if (!read?.lines.length) return getTranscript(id);
  const last = read.lines.reduce((top, line) => Math.max(top, line.seq), 0);
  const added = await getTranscript(id, null, last);
  if (added.version !== read.version || added.revision !== read.revision) return getTranscript(id);
  if (!added.lines.length) return read;
  return { ...added, lines: [...read.lines, ...added.lines].sort(bySaid) };
}

/** A message nothing will change any more: not a question, or one whose answer was posted. */
function settled(message: ChatMessage): boolean {
  if (message.answer_status === null || message.answer_status === "skipped") return true;
  return message.reply_sent !== null;
}

/**
 * The chat read so far, brought up to date: the messages from the first one still waiting
 * for its answer are read again, with every message written since.
 */
export async function followChat(
  id: string,
  read: ChatMessage[] | undefined,
): Promise<ChatMessage[]> {
  if (!read) return getChat(id);
  const open = read.findIndex((message) => !settled(message));
  const kept = open === -1 ? read : read.slice(0, open);
  const last = kept.at(-1);
  if (!last) return getChat(id);
  return [...kept, ...(await getChat(id, last.seq))];
}

/**
 * One meeting, read again while its bot is live or what the call leaves is still being
 * written; the transcript and chat follow it, and a new transcript version is read afresh.
 * While they follow it, each read brings only what was added; any other read is whole.
 */

export function useMeeting(id: string) {
  const client = useQueryClient();
  const meeting = useQuery({
    queryKey: qk.meetings.detail(id),
    queryFn: () => getMeeting(id),
    refetchInterval: (current) =>
      current.state.data &&
      (isLive(current.state.data.status) ||
        current.state.data.processing ||
        current.state.data.file_removal?.status === "removing")
        ? LIVE_REFRESH_MS
        : false,
  });
  const live = meeting.data ? isLive(meeting.data.status) : false;
  const every = live ? LIVE_REFRESH_MS : false;
  // Minutes the captions missed are still written into it after the call: it follows them
  // while anything is being written, and is read once more when nothing is.
  const writing = live || !!meeting.data?.processing;
  const transcriptKey = [
    ...qk.meetings.transcript(id),
    meeting.data?.current_version ?? null,
    writing,
  ];
  const transcript = useQuery({
    queryKey: transcriptKey,
    queryFn: () =>
      writing
        ? followTranscript(id, client.getQueryData<Transcript>(transcriptKey))
        : getTranscript(id),
    enabled: !!meeting.data,
    refetchInterval: writing ? LIVE_REFRESH_MS : false,
  });
  // An answer still being written lands after the bot left: the chat follows it, and is
  // read once more when the bot leaves.
  const chatKey = [...qk.meetings.chat(id), live];
  const chat = useQuery({
    queryKey: chatKey,
    queryFn: () =>
      live ? followChat(id, client.getQueryData<ChatMessage[]>(chatKey)) : getChat(id),
    enabled: !!meeting.data,
    refetchInterval: (current) => (live || answering(current.state.data) ? LIVE_REFRESH_MS : false),
  });
  // Captions add the speakers they name, so the people follow a live bot and are read
  // once more when it leaves.
  const participants = useQuery({
    queryKey: [...qk.meetings.participants(id), live],
    queryFn: () => listParticipants(id),
    enabled: !!meeting.data,
    refetchInterval: every,
  });
  // There is no summary to read until one is ready; a newer one is read afresh.
  const summaryNumber = meeting.data?.current_summary ?? null;
  const summary = useQuery({
    queryKey: [...qk.meetings.summary(id), summaryNumber],
    queryFn: () => getSummary(id),
    enabled: summaryNumber !== null,
  });
  return { meeting, transcript, chat, participants, summary, live };
}

/**
 * The transcript's versions, and the lines of the one `shown` when it is not the one read.
 * Read again once the pass after the call or a correction makes another.
 */
export function useTranscriptVersions(meeting: MeetingDetail, shown: number | null) {
  const versions = useQuery({
    queryKey: [...qk.meetings.versions(meeting.id), meeting.current_version, meeting.final_status],
    queryFn: () => listVersions(meeting.id),
  });
  const transcript = useQuery({
    queryKey: [...qk.meetings.transcript(meeting.id), "version", shown],
    queryFn: () => getTranscript(meeting.id, shown),
    enabled: shown !== null,
  });
  return { versions: versions.data ?? [], transcript };
}

/**
 * Every summary, the newest attempt included even when it failed or is still being
 * written, and the one `shown` when it is not the one read. Read again while one is
 * being written, and whenever the meeting moves on.
 */
export function useSummaryVersions(meeting: MeetingDetail, shown: number | null) {
  const summaries = useQuery({
    queryKey: [...qk.meetings.summaries(meeting.id), meeting.revision, meeting.processing],
    queryFn: () => listSummaries(meeting.id),
    refetchInterval: (current) =>
      current.state.data?.some((each) => each.status === "queued" || each.status === "running")
        ? LIVE_REFRESH_MS
        : false,
  });
  const summary = useQuery({
    queryKey: [...qk.meetings.summary(meeting.id), "number", shown],
    queryFn: () => getSummary(meeting.id, shown),
    enabled: shown !== null,
  });
  return { summaries: summaries.data ?? [], summary };
}

/** What reading summary `number` instead of the one read would change; asked only while
 * the reader is comparing, and again whenever the meeting moves on. */
export function useSummaryComparison(meeting: MeetingDetail, number: number | null) {
  return useQuery({
    queryKey: [...qk.meetings.comparison(meeting.id), number, meeting.revision],
    queryFn: number === null ? skipToken : () => getSummaryComparison(meeting.id, number),
  });
}

/** The meeting's corrections, newest first, read again whenever the meeting moves on. */
export function useMeetingHistory(meeting: MeetingDetail) {
  return useQuery({
    queryKey: [...qk.meetings.history(meeting.id), meeting.revision],
    queryFn: () => listHistory(meeting.id),
  });
}

/** What the meeting's owner does with it; every change reads the meeting again. */
export function useMeetingActions(meeting: MeetingDetail) {
  const client = useQueryClient();
  const settle = {
    onSettled: () => client.invalidateQueries({ queryKey: qk.meetings.detail(meeting.id) }),
  };
  const leave = useMutation({ mutationFn: () => leaveMeeting(meeting.id), ...settle });
  const add = useMutation({
    mutationFn: (candidateIds: string[]) => addTasks(meeting.id, candidateIds),
    ...settle,
  });
  const dismiss = useMutation({
    mutationFn: (candidateId: string) => dismissTask(meeting.id, candidateId),
    ...settle,
  });
  const editItem = useMutation({
    mutationFn: ({ candidateId, change }: { candidateId: string; change: TaskCandidateEdit }) =>
      editTask(meeting.id, candidateId, change),
    ...settle,
  });
  const remove = useMutation({
    mutationFn: () => deleteMeeting(meeting.id),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.meetings.list() }),
  });
  // The detail key prefixes the transcript, summary, chat and people, all of which
  // a deleted part may have taken with it.
  const erase = useMutation({
    mutationFn: (parts: MeetingErase) => eraseMeeting(meeting.id, parts),
    ...settle,
  });
  // Anyone who reads the meeting may ask about it; the new chat joins their list.
  const ask = useMutation({
    mutationFn: () => askAboutMeeting(meeting.id),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.conversations.all() }),
  });
  // The owner picks the version everybody reads; the summary still names the one it read.
  const choose = useMutation({
    mutationFn: (version: number) => chooseVersion(meeting.id, version, meeting.revision),
    ...settle,
  });
  const transcribe = useMutation({ mutationFn: () => transcribeAgain(meeting.id), ...settle });
  // Each correction names the revision it was made against, so one made over another
  // person's newer change is refused rather than written over it.
  const chooseSummaryNumber = useMutation({
    mutationFn: (number: number) => chooseSummary(meeting.id, number, meeting.revision),
    ...settle,
  });
  const resummarize = useMutation({
    mutationFn: (preset: SummaryPreset | null) => requestSummary(meeting.id, preset),
    ...settle,
  });
  const redeliver = useMutation({
    mutationFn: ({ number, effect }: { number: number; effect: DeliveryEffect }) =>
      redeliverSummary(meeting.id, number, effect),
    ...settle,
  });
  const editSummaryText = useMutation({
    mutationFn: ({ body, decisions }: { body: string; decisions: string[] }) =>
      editSummary(meeting.id, meeting.revision, body, decisions),
    ...settle,
  });
  const correct = useMutation({
    mutationFn: ({ seq, change }: { seq: number; change: LineCorrection }) =>
      correctLine(meeting.id, seq, meeting.revision, change),
    ...settle,
  });
  const nameSpeaker = useMutation({
    mutationFn: (mapping: SpeakerMapping) => mapSpeaker(meeting.id, meeting.revision, mapping),
    ...settle,
  });
  return {
    leave,
    add,
    dismiss,
    editTask: editItem,
    remove,
    erase,
    ask,
    choose,
    transcribe,
    chooseSummary: chooseSummaryNumber,
    resummarize,
    redeliver,
    editSummary: editSummaryText,
    correct,
    nameSpeaker,
  };
}

/**
 * What only the meeting's owner decides: its project and series, who it is shared
 * with, the notes the assistant reads, and the assistant's settings for it.
 */
export function useMeetingOwner(meeting: MeetingDetail) {
  const client = useQueryClient();
  const id = meeting.id;
  const settle = {
    onSettled: () => client.invalidateQueries({ queryKey: qk.meetings.detail(id) }),
  };
  const shares = useQuery({ queryKey: qk.meetings.shares(id), queryFn: () => listShares(id) });
  const proposal = useQuery({
    queryKey: [...qk.meetings.shares(id), "proposal"],
    queryFn: () => listShareProposal(id),
  });
  const attachments = useQuery({
    queryKey: qk.meetings.attachments(id),
    queryFn: () => listAttachments(id),
  });
  const assistant = useQuery({
    queryKey: qk.meetings.assistant(id),
    queryFn: () => getMeetingAssistant(id),
  });
  const change = useMutation({
    mutationFn: (patch: MeetingChange) => changeMeeting(id, meeting.revision, patch),
    ...settle,
  });
  const share = useMutation({
    mutationFn: (userId: string) => shareMeeting(id, userId),
    ...settle,
  });
  const unshare = useMutation({
    mutationFn: (userId: string) => unshareMeeting(id, userId),
    ...settle,
  });
  const note = useMutation({
    mutationFn: ({ title, text }: { title: string; text: string }) => addNote(id, title, text),
    ...settle,
  });
  const detach = useMutation({
    mutationFn: (attachmentId: string) => removeAttachment(id, attachmentId),
    ...settle,
  });
  const configure = useMutation({
    mutationFn: (settings: AssistantSettings) => setMeetingAssistant(id, settings),
    ...settle,
  });
  return {
    shares,
    proposal,
    attachments,
    assistant,
    change,
    share,
    unshare,
    note,
    detach,
    configure,
  };
}

/** Send a bot to a link; the list of meetings is read again with it in. */
export function useSendBot() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: SendBot) => sendBot(body),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.meetings.all() }),
  });
}

const removing = (removal: FileRemoval | undefined) => removal?.status === "removing";

/** The person's unfinished file removals, followed while any is still removing. */
export function useFileRemovals() {
  return useQuery({
    queryKey: qk.meetings.fileRemovals(),
    queryFn: listFileRemovals,
    refetchInterval: (current) => (current.state.data?.some(removing) ? LIVE_REFRESH_MS : false),
  });
}

/** One removal, followed until storage says how it went. */
export function useFileRemoval(id: string) {
  return useQuery({
    queryKey: qk.meetings.fileRemoval(id),
    queryFn: () => getFileRemoval(id),
    refetchInterval: (current) => (removing(current.state.data) ? LIVE_REFRESH_MS : false),
  });
}

/** Try a failed removal again; the lists and the meeting it belongs to follow it. */
export function useRetryFileRemoval() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => retryFileRemoval(id),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.meetings.all() }),
  });
}

/** Whether a bot sent now would join, read again as the agent or the link's platform changes. */
export function useMeetingReadiness(agentId: string | null, platform: MeetingPlatform | null) {
  return useQuery({
    queryKey: qk.meetings.readiness(agentId, platform),
    queryFn: () => getReadiness(agentId, platform),
  });
}

/** What the next meeting of this one's series starts from, and taking a meeting that
 * was matched to the series by mistake out of it, so its material leaves the preparation. */
export function useMeetingPreparation(id: string, enabled: boolean) {
  const client = useQueryClient();
  const preparation = useQuery({
    queryKey: qk.meetings.preparation(id),
    queryFn: () => getPreparation(id),
    enabled,
  });
  const detach = useMutation({
    mutationFn: ({ meetingId, revision }: { meetingId: string; revision: number }) =>
      changeMeeting(meetingId, revision, { leave_series: true }),
    onSettled: () => client.invalidateQueries({ queryKey: qk.meetings.all() }),
  });
  return { preparation, detach };
}

/** The calls on the person's connected calendars, and sending or keeping a bot from one. */
export function useUpcomingMeetings() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: qk.meetings.upcoming(), queryFn: listUpcoming });
  const settle = { onSettled: () => client.invalidateQueries({ queryKey: qk.meetings.all() }) };
  const send = useMutation({
    mutationFn: (eventKey: string) => sendToCalendarCall(eventKey),
    ...settle,
  });
  const skip = useMutation({
    mutationFn: (eventKey: string) => skipCalendarCall(eventKey),
    ...settle,
  });
  return {
    upcoming: query.data,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
    send,
    skip,
  };
}

/** The person's auto-join rule. */
export function useCalendarSettings() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: qk.meetings.calendarSettings(),
    queryFn: getCalendarSettings,
  });
  const saved = (settings: CalendarSettings) => {
    client.setQueryData(qk.meetings.calendarSettings(), settings);
    // Exact: the rule's own key sits under the calendar's, and was just set from the answer.
    return client.invalidateQueries({ queryKey: qk.meetings.upcoming(), exact: true });
  };
  const save = useMutation({
    mutationFn: (body: CalendarSettingsWrite) => setCalendarSettings(body),
    onSuccess: saved,
  });
  // One series at a time, so following two in quick succession keeps both.
  const follow = useMutation({
    mutationFn: ({ seriesKey, follow }: { seriesKey: string; follow: boolean }) =>
      followSeries(seriesKey, follow),
    onSuccess: saved,
  });
  return { settings: query.data, isLoading: query.isLoading, save, follow };
}
