import { afterEach, describe, expect, it } from "vitest";

import { clearDropboxDraft, readDropboxDraft, saveDropboxDraft } from "./dropbox-draft";

const DRAFT = {
  name: "Team Dropbox",
  description: "Shared folders",
  visibility: "org" as const,
  app_key: "abcdefghij12345",
};
const KEY = "agenticos.dropbox.draft";
const OWNER = { userId: "user-1", orgId: "org-1" };

afterEach(() => {
  window.sessionStorage.clear();
});

describe("the Dropbox draft", () => {
  it("round-trips what was typed", () => {
    saveDropboxDraft(DRAFT, OWNER);

    expect(readDropboxDraft(OWNER)).toEqual(DRAFT);
  });

  it("stores only the four non-secret fields, whatever it is handed", () => {
    const handed = {
      ...DRAFT,
      app_secret: "app-secret-value",
      refresh_token: "r".repeat(64),
      hold: "h".repeat(43),
      state: "s".repeat(43),
    };

    saveDropboxDraft(handed, OWNER);

    const stored = window.sessionStorage.getItem(KEY) ?? "";
    expect(Object.keys(JSON.parse(stored)).sort()).toEqual([
      "app_key",
      "description",
      "name",
      "owner",
      "visibility",
    ]);
    for (const secret of ["app-secret-value", "r".repeat(64), "h".repeat(43), "s".repeat(43)]) {
      expect(stored).not.toContain(secret);
    }
  });

  it.each([
    ["another user", { userId: "user-2", orgId: "org-1" }],
    ["another organization", { userId: "user-1", orgId: "org-2" }],
    ["nobody signed in", { userId: null, orgId: null }],
  ])("is not handed to %s", (_who, owner) => {
    saveDropboxDraft(DRAFT, OWNER);

    expect(readDropboxDraft(owner)).toBeNull();
  });

  it("reads a draft kept without an owner as no draft", () => {
    window.sessionStorage.setItem(KEY, JSON.stringify(DRAFT));

    expect(readDropboxDraft(OWNER)).toBeNull();
  });

  it("is forgotten once cleared", () => {
    saveDropboxDraft(DRAFT, OWNER);

    clearDropboxDraft();

    expect(readDropboxDraft(OWNER)).toBeNull();
  });

  it.each([
    "not json",
    "[1]",
    "null",
    JSON.stringify({ name: 5 }),
    JSON.stringify({ ...DRAFT, visibility: "all" }),
  ])("reads %j as no draft", (raw) => {
    window.sessionStorage.setItem(KEY, raw);

    expect(readDropboxDraft(OWNER)).toBeNull();
  });

  it("reads nothing when there is nothing", () => {
    expect(readDropboxDraft(OWNER)).toBeNull();
  });

  it("is tolerated when the browser refuses storage", () => {
    const real = Object.getOwnPropertyDescriptor(window, "sessionStorage");
    Object.defineProperty(window, "sessionStorage", {
      configurable: true,
      get() {
        throw new DOMException("denied", "SecurityError");
      },
    });
    try {
      expect(() => saveDropboxDraft(DRAFT, OWNER)).not.toThrow();
      expect(readDropboxDraft(OWNER)).toBeNull();
      expect(() => clearDropboxDraft()).not.toThrow();
    } finally {
      if (real) Object.defineProperty(window, "sessionStorage", real);
    }
  });
});
