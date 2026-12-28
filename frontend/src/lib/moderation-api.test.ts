import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "./api-client";
import {
  consentToAiProcessing,
  dismissContentReport,
  listBlockedMembers,
  listContentReports,
  readAiProcessing,
  removeReportedContent,
  reportMessage,
  unblockMember,
} from "./moderation-api";

vi.mock("./api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.post).mockResolvedValue({});
  vi.mocked(apiClient.get).mockResolvedValue({ items: [] });
});

describe("the moderation API", () => {
  it("reports a message on its own path, encoding the ids", async () => {
    const body = { reason: "spam" as const, note: null, block_author: true };
    await reportMessage("c/1", "m 1", body);
    expect(apiClient.post).toHaveBeenCalledWith("/conversations/c%2F1/messages/m%201/report", body);
  });

  it("lists reports in one status and decides one", async () => {
    await listContentReports("dismissed", 50);
    expect(apiClient.get).toHaveBeenCalledWith(
      "/content-reports?status=dismissed&skip=50&limit=50",
    );
    await dismissContentReport("r/1");
    expect(apiClient.post).toHaveBeenCalledWith("/content-reports/r%2F1/dismiss");
    await removeReportedContent("r-2");
    expect(apiClient.post).toHaveBeenCalledWith("/content-reports/r-2/remove-content");
  });

  it("reads the reader's blocks as a list and lifts one", async () => {
    const block = {
      user_id: "u-2",
      name: "Anna",
      has_avatar: false,
      avatar_color: null,
      email: "a@x.io",
      blocked_at: "2026-12-09",
    };
    vi.mocked(apiClient.get).mockResolvedValue({ items: [block] });
    expect(await listBlockedMembers()).toEqual([block]);
    expect(apiClient.get).toHaveBeenCalledWith("/users/me/blocks");
    await unblockMember("u-2");
    expect(apiClient.delete).toHaveBeenCalledWith("/users/me/blocks/u-2");
  });

  it("reads and records consent to AI processing", async () => {
    await readAiProcessing();
    expect(apiClient.get).toHaveBeenCalledWith("/users/me/ai-processing", {
      signal: expect.any(AbortSignal),
    });
    await consentToAiProcessing();
    expect(apiClient.post).toHaveBeenCalledWith("/users/me/ai-processing/consent");
  });
});
