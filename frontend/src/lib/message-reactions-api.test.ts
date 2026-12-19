import { describe, expect, it, vi } from "vitest";

const client = vi.hoisted(() => ({ put: vi.fn(), delete: vi.fn() }));
vi.mock("./api-client", () => ({ apiClient: client }));

import { addReaction, removeReaction } from "./message-reactions-api";

const heart = { emoji: "❤️", count: 1, mine: true, people: ["Kacper"] };

describe("message reactions", () => {
  it("puts the reader's emoji on a message, escaping every part of the path", async () => {
    client.put.mockResolvedValue({ items: [heart] });

    await expect(addReaction("c/1", "m 1", "❤️")).resolves.toEqual([heart]);
    expect(client.put).toHaveBeenCalledWith(
      `/conversations/c%2F1/messages/m%201/reactions/${encodeURIComponent("❤️")}`,
    );
  });

  it("takes it off and answers with what is left", async () => {
    client.delete.mockResolvedValue({ items: [] });

    await expect(removeReaction("c-1", "m-1", "👍")).resolves.toEqual([]);
    expect(client.delete).toHaveBeenCalledWith(
      `/conversations/c-1/messages/m-1/reactions/${encodeURIComponent("👍")}`,
    );
  });
});
