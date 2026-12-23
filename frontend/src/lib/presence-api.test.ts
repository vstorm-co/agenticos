import { beforeEach, describe, expect, it, vi } from "vitest";

import { clearMyStatus, fetchPeoplePresence, setMyStatus } from "./presence-api";

const http = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

beforeEach(() => vi.clearAllMocks());

describe("setMyStatus", () => {
  it("sends the state, its end and the line of text, and answers what colleagues now see", async () => {
    const shown = {
      user_id: "me",
      state: "focus",
      until: "2026-12-09T17:00:00Z",
      text: "Writing the report",
    };
    http.put.mockResolvedValue(shown);

    await expect(
      setMyStatus({ state: "focus", until: "2026-12-09T17:00:00Z", text: "Writing the report" }),
    ).resolves.toEqual(shown);
    expect(http.put).toHaveBeenCalledWith("/me/status", {
      state: "focus",
      until: "2026-12-09T17:00:00Z",
      text: "Writing the report",
    });
  });

  it("refuses an answer that is not a presence", async () => {
    http.put.mockResolvedValue({ user_id: "me", state: "focus" });

    await expect(
      setMyStatus({ state: "focus", until: "2026-12-09T17:00:00Z", text: null }),
    ).rejects.toThrow();
  });
});

describe("fetchPeoplePresence", () => {
  it("reads a meeting with the time it ends and nothing about it", async () => {
    const meeting = {
      user_id: "anna",
      state: "meeting",
      until: "2026-12-09T11:30:00Z",
      text: null,
    };
    http.get.mockResolvedValue({ items: [meeting] });

    await expect(fetchPeoplePresence(["anna"])).resolves.toEqual([meeting]);
  });

  it("refuses a meeting with no end", async () => {
    http.get.mockResolvedValue({ items: [{ user_id: "anna", state: "meeting", text: null }] });

    await expect(fetchPeoplePresence(["anna"])).rejects.toThrow();
  });
});

describe("clearMyStatus", () => {
  it("removes the status in the active organization", async () => {
    http.delete.mockResolvedValue(undefined);

    await clearMyStatus();
    expect(http.delete).toHaveBeenCalledWith("/me/status");
  });
});
