import { describe, expect, it, vi } from "vitest";

const post = vi.hoisted(() => vi.fn());
vi.mock("./api-client", () => ({ apiClient: { post } }));

import { correctDraft } from "./draft-corrections-api";

describe("correctDraft", () => {
  it("keeps the person's version of one part and says whether a lesson is queued", async () => {
    post.mockResolvedValue({ lesson_queued: true });
    const body = { version: 2, field: 0, text: "Dear Ada," };

    await expect(correctDraft("c 1", "call/1", body)).resolves.toEqual({ lesson_queued: true });
    expect(post).toHaveBeenCalledWith("/conversations/c%201/drafts/call%2F1/corrections", body);
  });
});
