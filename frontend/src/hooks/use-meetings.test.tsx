import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  addTasks: vi.fn(),
  askAboutMeeting: vi.fn(),
  chooseSummary: vi.fn(),
  chooseVersion: vi.fn(),
  correctLine: vi.fn(),
  editSummary: vi.fn(),
  listHistory: vi.fn(),
  listSummaries: vi.fn(),
  mapSpeaker: vi.fn(),
  requestSummary: vi.fn(),
  redeliverSummary: vi.fn(),
  deleteMeeting: vi.fn(),
  dismissTask: vi.fn(),
  eraseMeeting: vi.fn(),
  followSeries: vi.fn(),
  getCalendarSettings: vi.fn(),
  getChat: vi.fn(),
  getMeeting: vi.fn(),
  getSummary: vi.fn(),
  getReadiness: vi.fn(),
  getPreparation: vi.fn(),
  getSummaryComparison: vi.fn(),
  getFileRemoval: vi.fn(),
  listFileRemovals: vi.fn(),
  retryFileRemoval: vi.fn(),
  getTranscript: vi.fn(),
  leaveMeeting: vi.fn(),
  transcribeAgain: vi.fn(),
  listMeetings: vi.fn(),
  listParticipants: vi.fn(),
  listUpcoming: vi.fn(),
  listVersions: vi.fn(),
  sendBot: vi.fn(),
  sendToCalendarCall: vi.fn(),
  setCalendarSettings: vi.fn(),
  skipCalendarCall: vi.fn(),
  editTask: vi.fn(),
  changeMeeting: vi.fn(),
  listShares: vi.fn(),
  listShareProposal: vi.fn(),
  shareMeeting: vi.fn(),
  unshareMeeting: vi.fn(),
  listAttachments: vi.fn(),
  addNote: vi.fn(),
  removeAttachment: vi.fn(),
  getMeetingAssistant: vi.fn(),
  setMeetingAssistant: vi.fn(),
}));
vi.mock("@/lib/meetings-api", async (original) => ({
  ...(await original<typeof import("@/lib/meetings-api")>()),
  ...api,
}));

import type { ChatMessage, MeetingDetail } from "@/lib/meetings-api";
import {
  followChat,
  followTranscript,
  LIVE_REFRESH_MS,
  useCalendarSettings,
  useFileRemoval,
  useFileRemovals,
  useMeeting,
  useMeetingActions,
  useMeetingHistory,
  useMeetingOwner,
  useMeetingPreparation,
  useMeetingReadiness,
  useMeetings,
  useRetryFileRemoval,
  useSendBot,
  useSummaryComparison,
  useSummaryVersions,
  useTranscriptVersions,
  useUpcomingMeetings,
} from "./use-meetings";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const meeting = (overrides: Partial<MeetingDetail> = {}) =>
  ({ id: "m1", status: "ended", current_summary: null, ...overrides }) as MeetingDetail;
const page = (items: MeetingDetail[], total = items.length) => ({ items, total });

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("useMeetings", () => {
  it("is empty until the list arrives", async () => {
    api.listMeetings.mockResolvedValue(page([meeting()]));
    const { result } = renderHook(() => useMeetings(), { wrapper });

    expect(result.current.meetings).toEqual([]);
    await waitFor(() => expect(result.current.meetings).toEqual([meeting()]));
    expect(result.current.total).toBe(1);
    expect(result.current.hasMore).toBe(false);
  });

  it("reads older meetings a page at a time, each shown once", async () => {
    const newest = Array.from({ length: 50 }, (_, i) => meeting({ id: `m${i}` }));
    // A meeting sent meanwhile pushes the last of the first page onto the second.
    api.listMeetings.mockImplementation(async (skip = 0) =>
      skip === 0 ? page(newest, 52) : page([meeting({ id: "m49" }), meeting({ id: "old" })], 52),
    );
    const { result } = renderHook(() => useMeetings(), { wrapper });
    await waitFor(() => expect(result.current.hasMore).toBe(true));

    act(() => result.current.loadMore());

    await waitFor(() => expect(result.current.meetings).toHaveLength(51));
    expect(api.listMeetings).toHaveBeenLastCalledWith(50);
    expect(result.current.meetings.at(-1)?.id).toBe("old");
    expect(result.current.hasMore).toBe(false);
  });

  it("reads the list again while a bot is in a call, and not once none is", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.listMeetings.mockResolvedValue(page([meeting({ status: "in_call" })]));
    renderHook(() => useMeetings(), { wrapper });
    await waitFor(() => expect(api.listMeetings).toHaveBeenCalledTimes(1));

    api.listMeetings.mockResolvedValue(page([meeting()]));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(api.listMeetings).toHaveBeenCalledTimes(2));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));

    expect(api.listMeetings).toHaveBeenCalledTimes(2);
  });
});

const said = (seq: number, second: number) => ({
  seq,
  source: "captions",
  speaker: "",
  name: "",
  text: `line ${seq}`,
  spoken_at: new Date(Date.UTC(2026, 11, 12, 9, 0, second)).toISOString(),
});
const message = (seq: number, answer: Partial<ChatMessage> = {}): ChatMessage => ({
  seq,
  sender: "Ann",
  text: `message ${seq}`,
  said_at: "2026-12-12T09:00:00Z",
  answer_status: null,
  reply: null,
  reply_sent: null,
  run_id: null,
  ...answer,
});

describe("followTranscript", () => {
  it("reads it whole until it has lines", async () => {
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });

    await followTranscript("m1", undefined);
    await followTranscript("m1", { version: 1, revision: 0, lines: [] });

    expect(api.getTranscript.mock.calls).toEqual([["m1"], ["m1"]]);
  });

  it("puts a minute heard late where it was said", async () => {
    const read = { version: 1, revision: 0, lines: [said(0, 0), said(1, 20)] };
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [said(2, 10)] });

    const next = await followTranscript("m1", read);

    expect(api.getTranscript).toHaveBeenCalledWith("m1", null, 1);
    expect(next.lines.map((line) => line.seq)).toEqual([0, 2, 1]);
  });

  it("keeps what it read when nothing was added", async () => {
    const read = { version: 1, revision: 0, lines: [said(0, 0)] };
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });

    expect(await followTranscript("m1", read)).toBe(read);
  });

  it("reads it whole again after a correction or another version", async () => {
    const read = { version: 1, revision: 0, lines: [said(0, 0)] };
    const whole = { version: 1, revision: 1, lines: [said(0, 0), said(1, 5)] };
    api.getTranscript
      .mockResolvedValueOnce({ version: 1, revision: 1, lines: [said(1, 5)] })
      .mockResolvedValueOnce(whole)
      .mockResolvedValueOnce({ version: 2, revision: 0, lines: [] })
      .mockResolvedValueOnce({ version: 2, revision: 0, lines: [said(0, 0)] });

    expect(await followTranscript("m1", read)).toBe(whole);
    expect((await followTranscript("m1", read)).version).toBe(2);
    expect(api.getTranscript).toHaveBeenNthCalledWith(2, "m1");
    expect(api.getTranscript).toHaveBeenNthCalledWith(4, "m1");
  });
});

describe("followChat", () => {
  it("reads it whole first, and while its first message waits for an answer", async () => {
    api.getChat.mockResolvedValue([]);

    await followChat("m1", undefined);
    await followChat("m1", [message(0, { answer_status: "queued" })]);

    expect(api.getChat.mock.calls).toEqual([["m1"], ["m1"]]);
  });

  it("reads again from the first message still waiting for its answer", async () => {
    const read = [
      message(0),
      message(1, { answer_status: "skipped" }),
      message(2, { answer_status: "answered", reply: "Yes.", reply_sent: true }),
      message(3, { answer_status: "answered", reply: "No.", reply_sent: null }),
      message(4),
    ];
    const answered = message(3, { answer_status: "answered", reply: "No.", reply_sent: true });
    api.getChat.mockResolvedValue([answered, message(4), message(5)]);

    const next = await followChat("m1", read);

    expect(api.getChat).toHaveBeenCalledWith("m1", 2);
    expect(next.map((one) => one.seq)).toEqual([0, 1, 2, 3, 4, 5]);
    expect(next[3]).toBe(answered);
  });

  it("reads only the messages after the last one when every one has settled", async () => {
    api.getChat.mockResolvedValue([]);

    expect(await followChat("m1", [message(0), message(1)])).toEqual([message(0), message(1)]);
    expect(api.getChat).toHaveBeenCalledWith("m1", 1);
  });
});

describe("useMeeting", () => {
  it("reads what the meeting captured once it is there, and its summary once one is ready", async () => {
    api.getMeeting.mockResolvedValue(meeting({ current_summary: 2 }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([]);
    api.listParticipants.mockResolvedValue([]);
    api.getSummary.mockResolvedValue({ number: 2 });
    const { result } = renderHook(() => useMeeting("m1"), { wrapper });

    await waitFor(() => expect(result.current.summary.data).toEqual({ number: 2 }));
    expect(result.current.live).toBe(false);
    expect(api.getTranscript).toHaveBeenCalledWith("m1");
    expect(api.getChat).toHaveBeenCalledWith("m1");
    expect(api.listParticipants).toHaveBeenCalledWith("m1");
  });

  it("asks for no summary before one is ready, and follows a live bot", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getMeeting.mockResolvedValue(meeting({ status: "in_call" }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([]);
    api.listParticipants.mockResolvedValue([]);
    const { result } = renderHook(() => useMeeting("m1"), { wrapper });

    await waitFor(() => expect(result.current.live).toBe(true));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));

    await waitFor(() => expect(api.getMeeting.mock.calls.length).toBeGreaterThan(1));
    expect(api.getSummary).not.toHaveBeenCalled();
  });

  it("follows a deleted recording's files while they are removed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getMeeting
      .mockResolvedValueOnce(meeting({ file_removal: { status: "removing" } as never }))
      .mockResolvedValue(meeting({ file_removal: null }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([]);
    api.listParticipants.mockResolvedValue([]);
    renderHook(() => useMeeting("m1"), { wrapper });

    await waitFor(() => expect(api.getMeeting).toHaveBeenCalledTimes(1));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(api.getMeeting).toHaveBeenCalledTimes(2));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));

    expect(api.getMeeting).toHaveBeenCalledTimes(2);
  });

  it("reads the people while the bot hears speakers, and again when it leaves", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getMeeting.mockResolvedValue(meeting({ status: "in_call" }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([]);
    api.listParticipants.mockResolvedValue([]);
    const { result } = renderHook(() => useMeeting("m1"), { wrapper });
    await waitFor(() => expect(api.listParticipants).toHaveBeenCalledTimes(1));

    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(api.listParticipants).toHaveBeenCalledTimes(2));

    api.getMeeting.mockResolvedValue(meeting({ status: "ended" }));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(result.current.live).toBe(false));
    await waitFor(() => expect(api.listParticipants).toHaveBeenCalledTimes(3));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));
    expect(api.listParticipants).toHaveBeenCalledTimes(3);
  });

  it("follows the transcript while post-call writes land, then reads it once more", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getMeeting.mockResolvedValue(meeting({ processing: true, current_version: 1 }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([]);
    api.listParticipants.mockResolvedValue([]);
    renderHook(() => useMeeting("m1"), { wrapper });
    await waitFor(() => expect(api.getTranscript).toHaveBeenCalledTimes(1));

    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(api.getTranscript).toHaveBeenCalledTimes(2));

    // The last minute is written and the version read stays the same.
    api.getMeeting.mockResolvedValue(meeting({ processing: false, current_version: 1 }));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(api.getTranscript.mock.calls.length).toBeGreaterThan(2));
    const reads = api.getTranscript.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));
    expect(api.getTranscript.mock.calls.length).toBe(reads);
  });

  it("reads only what was added while it follows a live call", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getMeeting.mockResolvedValue(meeting({ status: "in_call", current_version: 1 }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [said(0, 0)] });
    api.getChat.mockResolvedValue([message(0)]);
    api.listParticipants.mockResolvedValue([]);
    const { result } = renderHook(() => useMeeting("m1"), { wrapper });
    await waitFor(() => expect(result.current.chat.data).toEqual([message(0)]));
    await waitFor(() => expect(result.current.transcript.data?.lines).toHaveLength(1));

    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [said(1, 5)] });
    api.getChat.mockResolvedValue([message(1)]);
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));

    await waitFor(() => expect(result.current.transcript.data?.lines).toHaveLength(2));
    await waitFor(() => expect(result.current.chat.data).toEqual([message(0), message(1)]));
    expect(api.getTranscript).toHaveBeenLastCalledWith("m1", null, 0);
    expect(api.getChat).toHaveBeenLastCalledWith("m1", 0);
  });

  it("follows the chat after the bot left until its last answer lands", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asked = { seq: 0, sender: "Ann", text: "Owner?", reply: null, reply_sent: null };
    api.getMeeting.mockResolvedValue(meeting());
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([{ ...asked, answer_status: "running" }]);
    api.listParticipants.mockResolvedValue([]);
    renderHook(() => useMeeting("m1"), { wrapper });
    await waitFor(() => expect(api.getChat).toHaveBeenCalledTimes(1));

    api.getChat.mockResolvedValue([{ ...asked, answer_status: "answered", reply: "Bob" }]);
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(api.getChat).toHaveBeenCalledTimes(2));

    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));
    expect(api.getChat).toHaveBeenCalledTimes(2);
  });

  it("keeps reading an ended meeting while its transcript or summary is being written", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getMeeting.mockResolvedValue(meeting({ processing: true, current_version: 1 }));
    api.getTranscript.mockResolvedValue({ version: 1, revision: 0, lines: [] });
    api.getChat.mockResolvedValue([]);
    api.listParticipants.mockResolvedValue([]);
    renderHook(() => useMeeting("m1"), { wrapper });
    await waitFor(() => expect(api.getTranscript).toHaveBeenCalledTimes(1));

    // The pass settles a second version and the summary is written.
    api.getMeeting.mockResolvedValue(meeting({ current_version: 2, current_summary: 1 }));
    api.getSummary.mockResolvedValue({ number: 1 });
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));

    await waitFor(() => expect(api.getTranscript).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(api.getSummary).toHaveBeenCalledTimes(1));
    const reads = api.getMeeting.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));
    expect(api.getMeeting.mock.calls.length).toBe(reads);
  });
});

describe("useMeetingActions", () => {
  it("leaves, adds and dismisses action items, and deletes the meeting", async () => {
    api.leaveMeeting.mockResolvedValue(meeting());
    api.addTasks.mockResolvedValue([]);
    api.dismissTask.mockResolvedValue({});
    api.deleteMeeting.mockResolvedValue({ id: "r1", status: "removing" });
    api.eraseMeeting.mockResolvedValue(meeting());
    api.askAboutMeeting.mockResolvedValue({ conversation_id: "c9", agent_id: null });
    api.chooseVersion.mockResolvedValue(meeting());
    api.transcribeAgain.mockResolvedValue(meeting());
    const { result } = renderHook(() => useMeetingActions(meeting({ revision: 4 })), { wrapper });
    const parts = { audio: true, transcript: false, summary: false, records: false };

    await result.current.leave.mutateAsync();
    await result.current.add.mutateAsync(["c1"]);
    await result.current.dismiss.mutateAsync("c2");
    await result.current.remove.mutateAsync();
    await result.current.erase.mutateAsync(parts);
    await result.current.ask.mutateAsync();
    await result.current.choose.mutateAsync(2);
    await result.current.transcribe.mutateAsync();

    expect(api.chooseVersion).toHaveBeenCalledWith("m1", 2, 4);
    expect(api.leaveMeeting).toHaveBeenCalledWith("m1");
    expect(api.addTasks).toHaveBeenCalledWith("m1", ["c1"]);
    expect(api.dismissTask).toHaveBeenCalledWith("m1", "c2");
    expect(api.deleteMeeting).toHaveBeenCalledWith("m1");
    expect(api.eraseMeeting).toHaveBeenCalledWith("m1", parts);
    expect(api.askAboutMeeting).toHaveBeenCalledWith("m1");
    expect(api.transcribeAgain).toHaveBeenCalledWith("m1");
  });

  it("makes each correction against the revision the owner saw", async () => {
    for (const call of [
      api.chooseSummary,
      api.requestSummary,
      api.editSummary,
      api.correctLine,
      api.mapSpeaker,
    ]) {
      call.mockResolvedValue({});
    }
    const { result } = renderHook(() => useMeetingActions(meeting({ revision: 4 })), { wrapper });
    const mapping = { speaker: "Ana", name: "Ana Ruiz", email: null };

    await result.current.chooseSummary.mutateAsync(2);
    await result.current.resummarize.mutateAsync("project");
    await result.current.editSummary.mutateAsync({ body: "Agreed.", decisions: [] });
    await result.current.correct.mutateAsync({ seq: 1, change: { text: "Fixed" } });
    await result.current.nameSpeaker.mutateAsync(mapping);

    expect(api.chooseSummary).toHaveBeenCalledWith("m1", 2, 4);
    expect(api.requestSummary).toHaveBeenCalledWith("m1", "project");
    expect(api.editSummary).toHaveBeenCalledWith("m1", 4, "Agreed.", []);
    expect(api.correctLine).toHaveBeenCalledWith("m1", 1, 4, { text: "Fixed" });
    expect(api.mapSpeaker).toHaveBeenCalledWith("m1", 4, mapping);
  });

  it("tries one failed delivery of a summary again", async () => {
    api.redeliverSummary.mockResolvedValue({});
    const { result } = renderHook(() => useMeetingActions(meeting()), { wrapper });

    await result.current.redeliver.mutateAsync({ number: 1, effect: "tasks" });

    expect(api.redeliverSummary).toHaveBeenCalledWith("m1", 1, "tasks");
  });

  it("corrects an action item before it is added", async () => {
    api.editTask.mockResolvedValue({});
    const { result } = renderHook(() => useMeetingActions(meeting()), { wrapper });
    const change = { title: "Book the big room", assignee_name: "", due_on: null };

    await result.current.editTask.mutateAsync({ candidateId: "c2", change });

    expect(api.editTask).toHaveBeenCalledWith("m1", "c2", change);
  });
});

describe("useMeetingOwner", () => {
  it("reads what the owner decides and changes it against the revision they saw", async () => {
    api.listShares.mockResolvedValue([{ user_id: "u2" }]);
    api.listShareProposal.mockResolvedValue([]);
    api.listAttachments.mockResolvedValue([]);
    api.getMeetingAssistant.mockResolvedValue({ own: {}, effective: {} });
    for (const call of [
      api.changeMeeting,
      api.shareMeeting,
      api.unshareMeeting,
      api.addNote,
      api.removeAttachment,
      api.setMeetingAssistant,
    ]) {
      call.mockResolvedValue({});
    }
    const { result } = renderHook(() => useMeetingOwner(meeting({ revision: 3 })), { wrapper });
    const settings = {
      preset: "sales" as const,
      instructions: null,
      auto_add_tasks: true,
      post_to_conversation: null,
      notify: null,
      remember_decisions: null,
    };

    await waitFor(() => expect(result.current.shares.data).toEqual([{ user_id: "u2" }]));
    await result.current.change.mutateAsync({ leave_series: true });
    await result.current.share.mutateAsync("u3");
    await result.current.unshare.mutateAsync("u2");
    await result.current.note.mutateAsync({ title: "Agenda", text: "1. Budget" });
    await result.current.detach.mutateAsync("a1");
    await result.current.configure.mutateAsync(settings);

    expect(api.changeMeeting).toHaveBeenCalledWith("m1", 3, { leave_series: true });
    expect(api.shareMeeting).toHaveBeenCalledWith("m1", "u3");
    expect(api.unshareMeeting).toHaveBeenCalledWith("m1", "u2");
    expect(api.addNote).toHaveBeenCalledWith("m1", "Agenda", "1. Budget");
    expect(api.removeAttachment).toHaveBeenCalledWith("m1", "a1");
    expect(api.setMeetingAssistant).toHaveBeenCalledWith("m1", settings);
  });
});

describe("useSummaryVersions", () => {
  it("lists every summary, follows one being written, and reads another once shown", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.listSummaries
      .mockResolvedValueOnce([{ number: 1, status: "running" }])
      .mockResolvedValue([{ number: 1, status: "ready" }]);
    api.getSummary.mockResolvedValue({ number: 1, body: "Agreed." });
    const { result, rerender } = renderHook(
      ({ shown }: { shown: number | null }) => useSummaryVersions(meeting(), shown),
      { wrapper, initialProps: { shown: null as number | null } },
    );

    await waitFor(() => expect(result.current.summaries[0]?.status).toBe("running"));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(result.current.summaries[0]?.status).toBe("ready"));
    expect(api.getSummary).not.toHaveBeenCalled();

    rerender({ shown: 1 });
    await waitFor(() => expect(result.current.summary.data?.body).toBe("Agreed."));
    expect(api.getSummary).toHaveBeenCalledWith("m1", 1);
  });
});

describe("useMeetingHistory", () => {
  it("reads the corrections", async () => {
    api.listHistory.mockResolvedValue([{ revision: 1, kind: "line" }]);
    const { result } = renderHook(() => useMeetingHistory(meeting()), { wrapper });

    await waitFor(() => expect(result.current.data).toHaveLength(1));
    expect(api.listHistory).toHaveBeenCalledWith("m1");
  });
});

describe("useTranscriptVersions", () => {
  it("lists the versions, and reads another one's lines only once it is shown", async () => {
    api.listVersions.mockResolvedValue([{ number: 1 }, { number: 2 }]);
    api.getTranscript.mockResolvedValue({ version: 2, revision: 0, lines: [] });
    const { result, rerender } = renderHook(
      ({ shown }: { shown: number | null }) => useTranscriptVersions(meeting(), shown),
      { wrapper, initialProps: { shown: null as number | null } },
    );

    await waitFor(() => expect(result.current.versions).toHaveLength(2));
    expect(api.getTranscript).not.toHaveBeenCalled();

    rerender({ shown: 2 });
    await waitFor(() => expect(result.current.transcript.data?.version).toBe(2));
    expect(api.getTranscript).toHaveBeenCalledWith("m1", 2);
  });
});

describe("useSendBot", () => {
  it("sends a bot to a link", async () => {
    api.sendBot.mockResolvedValue(meeting());
    const { result } = renderHook(() => useSendBot(), { wrapper });
    const body = { url: "https://meet.google.com/abc-defg-hij", agent_id: null, request_key: "k" };

    await result.current.mutateAsync(body);

    expect(api.sendBot).toHaveBeenCalledWith(body);
  });
});

describe("file removals", () => {
  const removal = { id: "r1", status: "removing" };

  it("follows the person's unfinished removals while one is still removing", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.listFileRemovals.mockResolvedValueOnce([removal]).mockResolvedValue([]);
    const { result } = renderHook(() => useFileRemovals(), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual([removal]));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(result.current.data).toEqual([]));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));

    expect(api.listFileRemovals).toHaveBeenCalledTimes(2);
  });

  it("follows one removal until storage says how it went", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getFileRemoval
      .mockResolvedValueOnce(removal)
      .mockResolvedValue({ ...removal, status: "done" });
    const { result } = renderHook(() => useFileRemoval("r1"), { wrapper });

    await waitFor(() => expect(result.current.data?.status).toBe("removing"));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS));
    await waitFor(() => expect(result.current.data?.status).toBe("done"));
    await act(() => vi.advanceTimersByTimeAsync(LIVE_REFRESH_MS * 2));

    expect(api.getFileRemoval).toHaveBeenCalledTimes(2);
    expect(api.getFileRemoval).toHaveBeenCalledWith("r1");
  });

  it("tries a failed removal again", async () => {
    api.retryFileRemoval.mockResolvedValue(removal);
    const { result } = renderHook(() => useRetryFileRemoval(), { wrapper });

    await result.current.mutateAsync("r1");

    expect(api.retryFileRemoval).toHaveBeenCalledWith("r1");
  });
});

describe("useMeetingReadiness", () => {
  it("asks whether a bot would join as the agent, on the link's platform", async () => {
    api.getReadiness.mockResolvedValue({ ready: true, checks: [] });
    const { result } = renderHook(() => useMeetingReadiness("a1", "google_meet"), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual({ ready: true, checks: [] }));
    expect(api.getReadiness).toHaveBeenCalledWith("a1", "google_meet");
  });
});

describe("useSummaryComparison", () => {
  it("compares a summary with the one read only while one is picked", async () => {
    api.getSummaryComparison.mockResolvedValue({ same_tasks: 0 });
    const { result, rerender } = renderHook(
      ({ number }: { number: number | null }) => useSummaryComparison(meeting(), number),
      { wrapper, initialProps: { number: null as number | null } },
    );

    expect(api.getSummaryComparison).not.toHaveBeenCalled();
    rerender({ number: 2 });
    await waitFor(() => expect(result.current.data).toEqual({ same_tasks: 0 }));
    expect(api.getSummaryComparison).toHaveBeenCalledWith("m1", 2);
  });
});

describe("useMeetingPreparation", () => {
  it("reads what the series' next meeting starts from, and takes a meeting out of it", async () => {
    const prepared = { source: null, decisions: [], open: [], closed: [], suggested: [] };
    api.getPreparation.mockResolvedValue(prepared);
    api.changeMeeting.mockResolvedValue(meeting());
    const { result } = renderHook(() => useMeetingPreparation("m1", true), { wrapper });

    await waitFor(() => expect(result.current.preparation.data).toEqual(prepared));
    await result.current.detach.mutateAsync({ meetingId: "m0", revision: 3 });

    expect(api.getPreparation).toHaveBeenCalledWith("m1");
    expect(api.changeMeeting).toHaveBeenCalledWith("m0", 3, { leave_series: true });
  });

  it("asks nothing for a meeting outside a series", () => {
    renderHook(() => useMeetingPreparation("m1", false), { wrapper });

    expect(api.getPreparation).not.toHaveBeenCalled();
  });
});

describe("useUpcomingMeetings", () => {
  it("reads the calendar and sends or skips a call's bot", async () => {
    const upcoming = { items: [], calendars: 1, errors: [], incomplete: 0, settings: null };
    api.listUpcoming.mockResolvedValue(upcoming);
    api.sendToCalendarCall.mockResolvedValue({});
    api.skipCalendarCall.mockResolvedValue({});
    const { result } = renderHook(() => useUpcomingMeetings(), { wrapper });

    await waitFor(() => expect(result.current.upcoming).toEqual(upcoming));
    await result.current.send.mutateAsync("a:e1");
    await result.current.skip.mutateAsync("a:e2");

    expect(api.sendToCalendarCall).toHaveBeenCalledWith("a:e1");
    expect(api.skipCalendarCall).toHaveBeenCalledWith("a:e2");
  });
});

describe("useCalendarSettings", () => {
  it("reads and saves the auto-join rule, and follows one series at a time", async () => {
    const rule = { auto_join: "all" as const, agent_id: null };
    const read = { ...rule, series_keys: [], synced_at: null, sync_error: null };
    api.getCalendarSettings.mockResolvedValue(read);
    api.setCalendarSettings.mockResolvedValue(read);
    api.followSeries.mockResolvedValue({ ...read, series_keys: ["a:s1"] });
    api.listUpcoming.mockResolvedValue({
      items: [],
      calendars: 0,
      errors: [],
      incomplete: 0,
      settings: null,
    });
    const { result } = renderHook(() => useCalendarSettings(), { wrapper });

    await waitFor(() => expect(result.current.settings?.auto_join).toBe("all"));
    await result.current.save.mutateAsync(rule);

    expect(api.setCalendarSettings).toHaveBeenCalledWith(rule);
    await result.current.follow.mutateAsync({ seriesKey: "a:s1", follow: true });
    expect(api.followSeries).toHaveBeenCalledWith("a:s1", true);
    await waitFor(() => expect(result.current.settings?.series_keys).toEqual(["a:s1"]));
  });
});
