import { describe, expect, it, vi } from "vitest";

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}));
vi.mock("./api-client", () => ({ apiClient: client }));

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
  getMeetingAccount,
  connectMeetingAccount,
  disconnectMeetingAccount,
  listSummaries,
  listUpcoming,
  listVersions,
  mapSpeaker,
  platformOf,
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
} from "./meetings-api";

describe("the meetings API", () => {
  it("lists the meetings a person may read", async () => {
    client.get.mockResolvedValueOnce({ items: [{ id: "m1" }], total: 1 });

    expect(await listMeetings()).toEqual({ items: [{ id: "m1" }], total: 1 });
    expect(client.get).toHaveBeenCalledWith("/meetings", { params: { skip: "0", limit: "50" } });

    client.get.mockResolvedValueOnce({ items: [], total: 1 });
    await listMeetings(50);
    expect(client.get).toHaveBeenLastCalledWith("/meetings", {
      params: { skip: "50", limit: "50" },
    });
  });

  it("lists, reads and tries again the removals of deleted recordings' files", async () => {
    client.get.mockResolvedValue([]);
    client.post.mockResolvedValue({});

    await listFileRemovals();
    await getFileRemoval("r1");
    await retryFileRemoval("r1");

    expect(client.get).toHaveBeenCalledWith("/meetings/file-removals");
    expect(client.get).toHaveBeenCalledWith("/meetings/file-removals/r1");
    expect(client.post).toHaveBeenCalledWith("/meetings/file-removals/r1/retry");
  });

  it("compares a summary with the one read", async () => {
    await getSummaryComparison("m1", 2);

    expect(client.get).toHaveBeenCalledWith("/meetings/m1/summaries/2/comparison");
  });

  it("asks whether a bot would join, for the agent and platform known", async () => {
    client.get.mockResolvedValue({ ready: true, checks: [] });

    await getReadiness(null, null);
    await getReadiness("a1", "teams");

    expect(client.get).toHaveBeenCalledWith("/meetings/readiness", { params: {} });
    expect(client.get).toHaveBeenCalledWith("/meetings/readiness", {
      params: { agent_id: "a1", platform: "teams" },
    });
  });

  it("tells a link's platform by its host alone", () => {
    expect(platformOf(" https://meet.google.com/abc-defg-hij ")).toBe("google_meet");
    expect(platformOf("https://teams.microsoft.com/l/meetup-join/x")).toBe("teams");
    expect(platformOf("https://teams.live.com/meet/123")).toBe("teams");
    expect(platformOf("https://zoom.us/j/1")).toBeNull();
    expect(platformOf("not a link")).toBeNull();
  });

  it("reads one meeting and what it captured by its id", async () => {
    client.get.mockResolvedValue({});

    await getMeeting("m1");
    await getTranscript("m1");
    await getSummary("m1");
    await getChat("m1");
    await listParticipants("m1");

    expect(client.get.mock.calls.map(([path]) => path)).toEqual(
      expect.arrayContaining([
        "/meetings/m1",
        "/meetings/m1/transcript",
        "/meetings/m1/summary",
        "/meetings/m1/chat",
        "/meetings/m1/participants",
      ]),
    );
  });

  it("reads only the transcript lines and chat messages added after a seq", async () => {
    client.get.mockResolvedValue({});

    await getTranscript("m1", null, 4);
    await getChat("m1", 3);

    expect(client.get).toHaveBeenCalledWith("/meetings/m1/transcript", {
      params: { after: "4" },
    });
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/chat", { params: { after: "3" } });
  });

  it("lists the transcript versions, reads one, and picks the one read", async () => {
    client.get.mockResolvedValue({});
    client.patch.mockResolvedValue({});

    await listVersions("m1");
    await getTranscript("m1", 2);
    await chooseVersion("m1", 2, 7);

    expect(client.get).toHaveBeenCalledWith("/meetings/m1/versions");
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/transcript", {
      params: { version: "2" },
    });
    expect(client.patch).toHaveBeenCalledWith("/meetings/m1", {
      expected_revision: 7,
      current_version: 2,
    });
  });

  it("lists the summaries, reads one, and asks for, edits and picks the one read", async () => {
    client.get.mockResolvedValue({});
    client.post.mockResolvedValue({});
    client.patch.mockResolvedValue({});

    await listSummaries("m1");
    await getSummary("m1", 2);
    await requestSummary("m1");
    await redeliverSummary("m1", 1, "notification");
    await editSummary("m1", 3, "Agreed.", ["Ship"]);
    await chooseSummary("m1", 2, 4);

    expect(client.get).toHaveBeenCalledWith("/meetings/m1/summaries");
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/summary", { params: { number: "2" } });
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/summaries");
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/summaries/1/redeliver", {
      effect: "notification",
    });
    expect(client.patch).toHaveBeenCalledWith("/meetings/m1/summary", {
      expected_revision: 3,
      body: "Agreed.",
      decisions: ["Ship"],
    });
    expect(client.patch).toHaveBeenCalledWith("/meetings/m1", {
      expected_revision: 4,
      current_summary: 2,
    });
  });

  it("corrects a line, names a speaker and reads the corrections", async () => {
    client.get.mockResolvedValue([]);
    client.patch.mockResolvedValue({});
    client.put.mockResolvedValue({});

    await correctLine("m1", 3, 5, { text: "Fixed" });
    await mapSpeaker("m1", 5, { speaker: "Ana", name: "Ana Ruiz", email: null });
    await listHistory("m1");

    expect(client.patch).toHaveBeenCalledWith("/meetings/m1/transcript/3", {
      expected_revision: 5,
      text: "Fixed",
    });
    expect(client.put).toHaveBeenCalledWith("/meetings/m1/speakers", {
      expected_revision: 5,
      speaker: "Ana",
      name: "Ana Ruiz",
      email: null,
    });
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/history");
  });

  it("sends a bot, makes it leave, deletes the meeting and works its action items", async () => {
    client.post.mockResolvedValue({});
    client.patch.mockResolvedValue({});
    client.delete.mockResolvedValue(undefined);
    const body = {
      url: "https://meet.google.com/abc-defg-hij",
      agent_id: null,
      project_id: null,
      instructions: null,
      request_key: "k",
    };

    await sendBot(body);
    await leaveMeeting("m1");
    await deleteMeeting("m1");
    await eraseMeeting("m1", { audio: false, transcript: true, summary: false, records: false });
    await addTasks("m1", ["c1", "c2"]);
    await dismissTask("m1", "c1");
    await askAboutMeeting("m1");
    await transcribeAgain("m1");

    expect(client.post).toHaveBeenCalledWith("/meetings", body);
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/transcribe");
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/ask");
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/leave");
    expect(client.delete).toHaveBeenCalledWith("/meetings/m1");
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/erase", {
      audio: false,
      transcript: true,
      summary: false,
      records: false,
    });
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/tasks", { candidate_ids: ["c1", "c2"] });
    expect(client.patch).toHaveBeenCalledWith("/meetings/m1/tasks/c1", { state: "dismissed" });
  });

  it("changes what only the owner decides: project, sharing, notes and settings", async () => {
    client.get.mockResolvedValue([]);
    client.post.mockResolvedValue({});
    client.put.mockResolvedValue({});
    client.patch.mockResolvedValue({});
    client.delete.mockResolvedValue(undefined);
    const settings = { instructions: "Short." };

    await editTask("m1", "c1", { title: "Ship", assignee_name: "", due_on: null });
    await changeMeeting("m1", 3, { project_id: "p1", remember_project_for_series: true });
    await getMeetingAccount();
    expect(client.get).toHaveBeenCalledWith("/meetings/google-account");
    await connectMeetingAccount();
    expect(client.post).toHaveBeenCalledWith("/meetings/google-account/sign-in", {});
    await disconnectMeetingAccount("a1");
    expect(client.delete).toHaveBeenCalledWith("/meetings/google-account/a1");
    await listShares("m1");
    await listShareProposal("m1");
    await shareMeeting("m1", "u2");
    await unshareMeeting("m1", "u2");
    await listAttachments("m1");
    await addNote("m1", "Agenda", "1. Budget");
    await removeAttachment("m1", "a1");
    await getMeetingAssistant("m1");
    await setMeetingAssistant("m1", settings);

    expect(client.patch).toHaveBeenCalledWith("/meetings/m1/tasks/c1", {
      title: "Ship",
      assignee_name: "",
      due_on: null,
    });
    expect(client.patch).toHaveBeenCalledWith("/meetings/m1", {
      expected_revision: 3,
      project_id: "p1",
      remember_project_for_series: true,
    });
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/shares");
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/share-proposal");
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/shares", { user_id: "u2" });
    expect(client.delete).toHaveBeenCalledWith("/meetings/m1/shares/u2");
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/attachments");
    expect(client.post).toHaveBeenCalledWith("/meetings/m1/attachments", {
      kind: "note",
      title: "Agenda",
      note: "1. Budget",
    });
    expect(client.delete).toHaveBeenCalledWith("/meetings/m1/attachments/a1");
    expect(client.get).toHaveBeenCalledWith("/meetings/m1/assistant");
    expect(client.put).toHaveBeenCalledWith("/meetings/m1/assistant", settings);
  });

  it("reads the calendar and sends or skips a bot for one of its calls", async () => {
    client.get.mockResolvedValue({});
    client.post.mockResolvedValue({});
    client.put.mockResolvedValue({});
    const rule = { auto_join: "all" as const, agent_id: null };

    await listUpcoming();
    await getCalendarSettings();
    await setCalendarSettings(rule);
    await followSeries("a:s1", true);
    await sendToCalendarCall("a:e1");
    await skipCalendarCall("a:e2");

    expect(client.get).toHaveBeenCalledWith("/meetings/calendar");
    expect(client.get).toHaveBeenCalledWith("/meetings/calendar/settings");
    expect(client.put).toHaveBeenCalledWith("/meetings/calendar/settings", rule);
    expect(client.post).toHaveBeenCalledWith("/meetings/calendar/series", {
      series_key: "a:s1",
      follow: true,
    });
    expect(client.post).toHaveBeenCalledWith("/meetings/calendar/send", { event_key: "a:e1" });
    expect(client.post).toHaveBeenCalledWith("/meetings/calendar/skip", { event_key: "a:e2" });
  });

  it.each([
    ["joining", true],
    ["waiting", true],
    ["in_call", true],
    ["ended", false],
    ["failed", false],
  ] as const)("calls a bot that is %s live: %s", (status, live) => {
    expect(isLive(status)).toBe(live);
  });
});
