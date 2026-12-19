import { describe, expect, it, vi } from "vitest";

import { forgetPersisted, keepPersisted, persistedQuery } from "./persisted-query";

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

  it("reads a stored answer it cannot parse as nothing stored", () => {
    window.localStorage.setItem('agenticos:query:["d"]', "{not json");
    expect(persistedQuery(["d"], async () => "", DAY).initialData()).toBeUndefined();
  });

  it("keeps nothing and reads nothing where there is no browser, as on the server", async () => {
    vi.stubGlobal("window", undefined);
    try {
      const options = persistedQuery(["e"], async () => "fresh", DAY);
      await expect(options.queryFn()).resolves.toBe("fresh");
      expect(options.initialData()).toBeUndefined();
      expect(() => forgetPersisted(() => true)).not.toThrow();
    } finally {
      vi.unstubAllGlobals();
    }
    expect(window.localStorage.length).toBe(0);
  });
});

describe("keepPersisted and forgetPersisted", () => {
  it("keeps an answer read elsewhere, and forgets only the keys that match", () => {
    keepPersisted(["providers", "models", "key-1"], ["m-1"]);
    keepPersisted(["providers", "models", "key-2"], ["m-2"]);
    window.localStorage.setItem("unrelated", "kept");
    expect(
      persistedQuery(["providers", "models", "key-1"], async () => [], DAY).initialData(),
    ).toEqual(["m-1"]);

    forgetPersisted((key) => key[2] === "key-1");

    expect(
      persistedQuery(["providers", "models", "key-1"], async () => [], DAY).initialData(),
    ).toBeUndefined();
    expect(
      persistedQuery(["providers", "models", "key-2"], async () => [], DAY).initialData(),
    ).toEqual(["m-2"]);
    expect(window.localStorage.getItem("unrelated")).toBe("kept");
  });

  it("forgets nothing when the store cannot be read", () => {
    keepPersisted(["f"], "kept");
    vi.spyOn(window.localStorage, "key").mockImplementation(() => {
      throw new DOMException("Storage disabled", "SecurityError");
    });
    try {
      expect(() => forgetPersisted(() => true)).not.toThrow();
    } finally {
      vi.restoreAllMocks();
    }
    expect(persistedQuery(["f"], async () => "", DAY).initialData()).toBe("kept");
  });
});
