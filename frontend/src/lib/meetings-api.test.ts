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
  addTasks,
  askAboutMeeting,
  chooseVersion,
  deleteMeeting,
  dismissTask,
  eraseMeeting,
  getCalendarSettings,
  getChat,
  getMeeting,
  getSummary,
  getTranscript,
  isLive,
  leaveMeeting,
  listMeetings,
  listParticipants,
  listUpcoming,
  listVersions,
  sendBot,
  sendToCalendarCall,
  setCalendarSettings,
  skipCalendarCall,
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

  it("sends a bot, makes it leave, deletes the meeting and works its action items", async () => {
    client.post.mockResolvedValue({});
    client.patch.mockResolvedValue({});
    client.delete.mockResolvedValue(undefined);
    const body = { url: "https://meet.google.com/abc-defg-hij", agent_id: null, request_key: "k" };

    await sendBot(body);
    await leaveMeeting("m1");
    await deleteMeeting("m1");
    await eraseMeeting("m1", { audio: false, transcript: true, summary: false, records: false });
    await addTasks("m1", ["c1", "c2"]);
    await dismissTask("m1", "c1");
    await askAboutMeeting("m1");

    expect(client.post).toHaveBeenCalledWith("/meetings", body);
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

  it("reads the calendar and sends or skips a bot for one of its calls", async () => {
    client.get.mockResolvedValue({});
    client.post.mockResolvedValue({});
    client.put.mockResolvedValue({});
    const rule = { auto_join: "all" as const, agent_id: null, series_keys: [] };

    await listUpcoming();
    await getCalendarSettings();
    await setCalendarSettings(rule);
    await sendToCalendarCall("a:e1");
    await skipCalendarCall("a:e2");

    expect(client.get).toHaveBeenCalledWith("/meetings/calendar");
    expect(client.get).toHaveBeenCalledWith("/meetings/calendar/settings");
    expect(client.put).toHaveBeenCalledWith("/meetings/calendar/settings", rule);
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
