import { beforeEach, describe, expect, it, vi } from "vitest";

import { acceptStagedInvitation, stageInvitation } from "./invitation-staging";
import { apiClient } from "./api-client";
import { ApiError } from "./api-error";

vi.mock("./api-client", () => ({ apiClient: { post: vi.fn() } }));

beforeEach(() => vi.clearAllMocks());

describe("staging an invitation from the browser", () => {
  it("posts the token and answers the flow the staging was bound to", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      staged: true,
      flow: "0123456789abcdef0123456789abcdef",
    });

    await expect(stageInvitation("a-token")).resolves.toEqual({
      status: "staged",
      flow: "0123456789abcdef0123456789abcdef",
    });
    expect(apiClient.post).toHaveBeenCalledWith("/invitations/stage", { token: "a-token" });
  });

  it.each([
    ["a dead link", 404],
    ["a malformed token", 422],
  ])("answers a refusal for %s, which no retry can turn into a staging", async (_, status) => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(status, "refused"));

    await expect(stageInvitation("forged")).resolves.toEqual({ status: "refused" });
  });

  it.each([
    ["a rate limit", new ApiError(429, "slow down")],
    ["a server fault", new ApiError(503, "down")],
    ["a request timeout", new ApiError(408, "timeout")],
    ["no response at all", new TypeError("Failed to fetch")],
    ["its own deadline", new DOMException("timed out", "TimeoutError")],
  ])("answers unavailable for %s, leaving the link as good as it was", async (_, error) => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(error);

    await expect(stageInvitation("a-token")).resolves.toEqual({ status: "unavailable" });
  });

  it("lets a failure that is neither surface rather than calling it either", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new RangeError("a bug"));

    await expect(stageInvitation("a-token")).rejects.toThrow("a bug");
  });
});

describe("accepting a staged invitation", () => {
  it("posts to the pending accept naming the flow, which reads that cookie server-side", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ organization_id: "org-acme" });

    const joined = await acceptStagedInvitation("0123456789abcdef0123456789abcdef");

    expect(joined).toBe("org-acme");
    expect(apiClient.post).toHaveBeenCalledWith(
      "/invitations/pending/accept?flow=0123456789abcdef0123456789abcdef",
    );
  });

  it("still asks with no flow, and lets the miss surface", async () => {
    // A landing opened without its flow has nothing to redeem; the route answers a
    // miss and the card reports it as a refused invitation.
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("not found"));

    await expect(acceptStagedInvitation(null)).rejects.toThrow("not found");
    expect(apiClient.post).toHaveBeenCalledWith("/invitations/pending/accept");
  });

  it("lets a refusal surface rather than swallowing it", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("expired"));

    await expect(acceptStagedInvitation("0123456789abcdef0123456789abcdef")).rejects.toThrow(
      "expired",
    );
  });
});
