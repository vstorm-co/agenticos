import { describe, expect, it, vi } from "vitest";

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}));
vi.mock("./api-client", () => ({ apiClient: client }));

import {
  createWatch,
  deleteWatch,
  listWatchPresets,
  listWatches,
  listWatchesOfOthers,
  updateWatch,
} from "./watches-api";

describe("the watches API", () => {
  it("lists the person's watches and the presets, and writes each by its id", async () => {
    client.get.mockImplementation(async (path: string) => ({
      items: [{ id: path.endsWith("presets") ? "github-reviews" : "w1" }],
      total: 1,
    }));
    client.post.mockResolvedValue({ id: "w2" });
    client.patch.mockResolvedValue({ id: "w2" });
    client.delete.mockResolvedValue(undefined);

    expect(await listWatches()).toEqual([{ id: "w1" }]);
    expect(await listWatchPresets()).toEqual([{ id: "github-reviews" }]);
    const draft = {
      agent_id: "a-monitor",
      connection_id: "c1",
      preset_key: null,
      title: "Reviews",
      instructions: "Waiting on me",
      urgent: false,
      interval_minutes: 60,
    };
    await createWatch(draft);
    await updateWatch("w2", { is_active: false });
    await deleteWatch("w2");

    expect(client.post).toHaveBeenCalledWith("/me/watches", draft);
    expect(client.patch).toHaveBeenCalledWith("/me/watches/w2", { is_active: false });
    expect(client.delete).toHaveBeenCalledWith("/me/watches/w2");
  });

  it("gathers every page of other people's watches", async () => {
    const all = Array.from({ length: 101 }, (_, index) => ({ id: `w${index}` }));
    client.get.mockImplementation(async (path: string) => {
      const skip = Number(new URLSearchParams(path.split("?")[1]).get("skip"));
      return { items: all.slice(skip, skip + 100), total: all.length };
    });
    client.get.mockClear();

    expect(await listWatchesOfOthers()).toEqual(all);
    expect(client.get.mock.calls).toEqual([
      ["/watches?skip=0&limit=100"],
      ["/watches?skip=100&limit=100"],
    ]);

    all.length = 100;
    client.get.mockClear();
    expect(await listWatchesOfOthers()).toHaveLength(100);
    expect(client.get).toHaveBeenCalledOnce();
  });
});
