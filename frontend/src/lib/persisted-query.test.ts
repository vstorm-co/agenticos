import { describe, expect, it, vi } from "vitest";

import { persistedQuery } from "./persisted-query";

const DAY = 24 * 60 * 60 * 1000;

describe("persistedQuery", () => {
  it("starts empty, then serves the last answer with the time it was fetched", async () => {
    const options = persistedQuery(["providers", "catalog"], async () => ({ items: [1] }), DAY);
    expect(options.initialData()).toBeUndefined();

    vi.spyOn(Date, "now").mockReturnValue(1_000);
    await expect(options.queryFn()).resolves.toEqual({ items: [1] });

    const next = persistedQuery(["providers", "catalog"], async () => ({ items: [2] }), DAY);
    expect(next.initialData()).toEqual({ items: [1] });
    expect(next.initialDataUpdatedAt()).toBe(1_000);
    vi.restoreAllMocks();
  });

  it("drops an answer older than its age and keeps keys apart", async () => {
    const now = vi.spyOn(Date, "now").mockReturnValue(0);
    await persistedQuery(["a"], async () => "old", DAY).queryFn();
    now.mockReturnValue(DAY + 1);

    expect(persistedQuery(["a"], async () => "", DAY).initialData()).toBeUndefined();
    expect(persistedQuery(["b"], async () => "", DAY).initialData()).toBeUndefined();
    vi.restoreAllMocks();
  });

  it("is a plain query when storage refuses to write", async () => {
    vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    const options = persistedQuery(["c"], async () => "fresh", DAY);

    await expect(options.queryFn()).resolves.toBe("fresh");
    expect(options.initialData()).toBeUndefined();
    vi.restoreAllMocks();
  });
});
