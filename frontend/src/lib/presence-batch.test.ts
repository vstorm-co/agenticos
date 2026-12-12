import { beforeEach, describe, expect, it, vi } from "vitest";

import { loadPresence } from "./presence-batch";
import { PRESENCE_MAX_PEOPLE, type PersonPresence } from "./presence-api";

const http = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiClient: http }));

const available = (userId: string): PersonPresence => ({ user_id: userId, state: "available" });

/** The ids one request named, in order. */
function asked(call: number): string[] {
  const options = http.get.mock.calls[call]?.[1] as { params: [string, string][] };
  return options.params.map(([name, id]) => {
    expect(name).toBe("user_ids");
    return id;
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("loadPresence", () => {
  it("asks once for everyone asked for in the same task, each id once", async () => {
    http.get.mockImplementation(async (_path: string, options: { params: [string, string][] }) => ({
      items: options.params.map(([, id]) => available(id)),
    }));

    const answers = await Promise.all([
      loadPresence("anna"),
      loadPresence("kacper"),
      loadPresence("anna"),
    ]);

    expect(http.get).toHaveBeenCalledTimes(1);
    expect(http.get.mock.calls[0]?.[0]).toBe("/presence");
    expect(asked(0)).toEqual(["anna", "kacper"]);
    expect(answers.map((answer) => answer?.user_id)).toEqual(["anna", "kacper", "anna"]);
  });

  it("splits a crowd into requests the server accepts", async () => {
    http.get.mockResolvedValue({ items: [] });
    const ids = Array.from({ length: PRESENCE_MAX_PEOPLE + 1 }, (_, index) => `user-${index}`);

    await Promise.all(ids.map((id) => loadPresence(id)));

    expect(http.get).toHaveBeenCalledTimes(2);
    expect(asked(0)).toHaveLength(PRESENCE_MAX_PEOPLE);
    expect(asked(1)).toEqual([`user-${PRESENCE_MAX_PEOPLE}`]);
  });

  it("answers null for somebody the server left out", async () => {
    // Not a member of the organization: the server drops the id without a word.
    http.get.mockResolvedValue({ items: [available("anna")] });

    await expect(Promise.all([loadPresence("anna"), loadPresence("stranger")])).resolves.toEqual([
      available("anna"),
      null,
    ]);
  });

  it("keeps a status's end and its line of text", async () => {
    const focus = {
      user_id: "anna",
      state: "focus",
      until: "2026-12-09T14:00:00Z",
      text: "Writing the plan",
    };
    http.get.mockResolvedValue({ items: [focus] });

    await expect(loadPresence("anna")).resolves.toEqual(focus);
  });

  it("refuses an answer that is not presence", async () => {
    http.get.mockResolvedValue({ items: [{ user_id: "anna", state: "busy" }] });

    await expect(loadPresence("anna")).rejects.toThrow();
  });

  it("fails everyone waiting on a request that failed", async () => {
    http.get.mockRejectedValue(new Error("502"));

    const both = [loadPresence("anna"), loadPresence("kacper")];

    for (const answer of both) await expect(answer).rejects.toThrow("502");
  });

  it("asks again in the next task rather than reusing the last answer", async () => {
    http.get.mockResolvedValue({ items: [available("anna")] });

    await loadPresence("anna");
    await loadPresence("anna");

    expect(http.get).toHaveBeenCalledTimes(2);
  });
});
