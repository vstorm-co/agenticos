import { afterEach, describe, expect, it, vi } from "vitest";

import {
  DROPBOX_DRAFT_REFERENCE as KEY,
  setupDropboxDraftStorage,
  storedDropboxDraft,
} from "@/test-utils/dropbox-draft";
import { clearDropboxDraft, saveDropboxDraft, takeDropboxDraft } from "./dropbox-draft";

const DRAFT = {
  name: "Team Dropbox",
  description: "Shared folders",
  visibility: "org" as const,
  app_key: "abcdefghij12345",
};
const OWNER = { userId: "user-1", orgId: "org-1" };

setupDropboxDraftStorage();
afterEach(() => vi.useRealTimers());

describe("the Dropbox draft", () => {
  it("keeps only an opaque reference in the tab and seals the allowed fields", async () => {
    const entered = {
      ...DRAFT,
      app_secret: "app-secret-value",
      refresh_token: "r".repeat(64),
      hold: "h".repeat(43),
      state: "s".repeat(43),
    };

    await saveDropboxDraft(entered, OWNER);

    const reference = window.sessionStorage.getItem(KEY) ?? "";
    expect(reference).toMatch(/^[a-f0-9-]{36}$/);
    const stored = await storedDropboxDraft(reference);
    expect(stored?.data.byteLength).toBeGreaterThan(0);
    const ciphertext = new TextDecoder().decode(stored?.data);
    for (const value of [...Object.values(entered), OWNER.userId, OWNER.orgId]) {
      expect(reference).not.toContain(value);
    }
    expect(ciphertext).not.toContain(DRAFT.description);
    expect(await takeDropboxDraft(OWNER)).toEqual(DRAFT);
    expect(await storedDropboxDraft(reference)).toBeUndefined();
  });

  it.each([
    ["another user", { userId: "user-2", orgId: "org-1" }],
    ["another organization", { userId: "user-1", orgId: "org-2" }],
    ["nobody signed in", { userId: null, orgId: null }],
  ])("does not return a draft to %s", async (_who, owner) => {
    await saveDropboxDraft(DRAFT, OWNER);

    expect(await takeDropboxDraft(owner)).toBeNull();
  });

  it("ignores pre-upgrade plaintext drafts and removes the old tab entry", async () => {
    window.sessionStorage.setItem(KEY, JSON.stringify({ ...DRAFT, owner: "user-1:org-1" }));

    expect(await takeDropboxDraft(OWNER)).toBeNull();
    expect(window.sessionStorage.getItem(KEY)).toBeNull();
  });

  it("does not find the record in another tab without the reference", async () => {
    await saveDropboxDraft(DRAFT, OWNER);
    const reference = window.sessionStorage.getItem(KEY) ?? "";
    window.sessionStorage.clear();

    expect(await takeDropboxDraft(OWNER)).toBeNull();
    window.sessionStorage.setItem(KEY, reference);
    expect(await takeDropboxDraft(OWNER)).toEqual(DRAFT);
  });

  it("consumes the draft only once even if two tabs have a copy of the reference", async () => {
    await saveDropboxDraft(DRAFT, OWNER);
    const reference = window.sessionStorage.getItem(KEY) ?? "";

    const first = takeDropboxDraft(OWNER);
    window.sessionStorage.setItem(KEY, reference);
    const second = takeDropboxDraft(OWNER);

    expect((await Promise.all([first, second])).filter(Boolean)).toEqual([DRAFT]);
    expect(window.sessionStorage.getItem(KEY)).toBeNull();
  });

  it("deletes the encrypted draft when cleared", async () => {
    await saveDropboxDraft(DRAFT, OWNER);
    const reference = window.sessionStorage.getItem(KEY) ?? "";

    await clearDropboxDraft();

    expect(window.sessionStorage.getItem(KEY)).toBeNull();
    expect(await storedDropboxDraft(reference)).toBeUndefined();
  });

  it("discards a draft when there is no signed-in owner to replace it", async () => {
    const reference = (await saveDropboxDraft(DRAFT, OWNER)) ?? "";

    expect(await saveDropboxDraft(DRAFT, { ...OWNER, userId: null })).toBeNull();
    expect(window.sessionStorage.getItem(KEY)).toBeNull();
    expect(await storedDropboxDraft(reference)).toBeUndefined();
  });

  it("leaves nothing to restore after a clear during the encrypted write", async () => {
    const saving = saveDropboxDraft(DRAFT, OWNER);
    const reference = window.sessionStorage.getItem(KEY) ?? "";

    await Promise.all([saving, clearDropboxDraft()]);

    expect(window.sessionStorage.getItem(KEY)).toBeNull();
    expect(await storedDropboxDraft(reference)).toBeUndefined();
  });

  it("refuses a draft at the pending OAuth expiry", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    await saveDropboxDraft(DRAFT, OWNER);
    const reference = window.sessionStorage.getItem(KEY) ?? "";
    vi.setSystemTime(Date.now() + 15 * 60 * 1000);

    expect(await takeDropboxDraft(OWNER)).toBeNull();
    expect(await storedDropboxDraft(reference)).toBeUndefined();
  });

  it("prunes expired drafts after a tab closes", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    await saveDropboxDraft(DRAFT, OWNER);
    const reference = window.sessionStorage.getItem(KEY) ?? "";
    window.sessionStorage.clear();
    vi.setSystemTime(Date.now() + 15 * 60 * 1000);

    await saveDropboxDraft(DRAFT, OWNER);

    expect(await storedDropboxDraft(reference)).toBeUndefined();
    expect(await takeDropboxDraft(OWNER)).toEqual(DRAFT);
  });

  it("is tolerated when the browser refuses storage", async () => {
    const real = Object.getOwnPropertyDescriptor(window, "sessionStorage");
    Object.defineProperty(window, "sessionStorage", {
      configurable: true,
      get() {
        throw new DOMException("denied", "SecurityError");
      },
    });
    try {
      await expect(saveDropboxDraft(DRAFT, OWNER)).resolves.toBeNull();
      await expect(takeDropboxDraft(OWNER)).resolves.toBeNull();
      await expect(clearDropboxDraft()).resolves.toBeUndefined();
    } finally {
      if (real) Object.defineProperty(window, "sessionStorage", real);
    }
  });

  it("does not leave a reference when encrypted storage is unavailable", async () => {
    vi.stubGlobal("indexedDB", undefined);

    expect(await saveDropboxDraft(DRAFT, OWNER)).toBeNull();
    expect(window.sessionStorage.getItem(KEY)).toBeNull();
  });
});
