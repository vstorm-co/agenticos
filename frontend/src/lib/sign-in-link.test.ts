import { describe, expect, it, vi } from "vitest";

import { apiClient } from "./api-client";
import { requestSignInLink } from "./sign-in-link";

vi.mock("./api-client", () => ({ apiClient: { post: vi.fn() } }));

describe("asking for an emailed sign-in link", () => {
  it("names the address and where the link should land", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ message: "sent" });

    await requestSignInLink("person@example.com", "/onboarding");

    expect(apiClient.post).toHaveBeenCalledWith("/auth/magic-link/request", {
      email: "person@example.com",
      return_to: "/onboarding",
    });
  });

  it("lets a refusal surface", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("rate limited"));

    await expect(requestSignInLink("person@example.com", "/onboarding")).rejects.toThrow(
      "rate limited",
    );
  });
});
