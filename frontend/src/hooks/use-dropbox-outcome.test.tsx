import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { useDropboxOutcome } from "./use-dropbox-outcome";
import { saveDropboxDraft } from "@/lib/dropbox-draft";
import type { DropboxOutcome } from "@/lib/dropbox-outcome";
import {
  DROPBOX_DRAFT_REFERENCE,
  setupDropboxDraftStorage,
  storedDropboxDraft,
} from "@/test-utils/dropbox-draft";

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() },
}));

setupDropboxDraftStorage();

/** Land on the vault the way the callback route's redirect lands on it. */
function arriveAt(
  query: string,
  onHeld?: () => void,
  onCreateFailed?: (outcome: DropboxOutcome) => void,
) {
  window.history.replaceState({}, "", `/vault${query}`);
  renderHook(() => useDropboxOutcome({ onHeld, onCreateFailed }));
}

describe("announcing how an authorization with Dropbox ended", () => {
  beforeEach(() => vi.clearAllMocks());

  it("says it worked", () => {
    arriveAt("?dropbox=authorized");

    expect(toast.success).toHaveBeenCalledWith("Dropbox is authorized.");
    expect(toast.info).not.toHaveBeenCalled();
    expect(toast.warning).not.toHaveBeenCalled();
  });

  it("hands a held grant to the page without a toast, and strips the URL", () => {
    const onHeld = vi.fn();

    arriveAt("?tab=keys&dropbox=held", onHeld);

    expect(onHeld).toHaveBeenCalledTimes(1);
    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.error).not.toHaveBeenCalled();
    expect(window.location.search).toBe("?tab=keys");
  });

  it("reads a held grant with nobody listening as nothing to say", () => {
    arriveAt("?dropbox=held");

    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it.each(["declined", "expired", "refused", "unreachable", "no_refresh_token", "failed"])(
    "hands a failed new credential (%s) to the page instead of a toast, and strips the URL",
    (outcome) => {
      const onCreateFailed = vi.fn();

      arriveAt(`?tab=keys&dropbox=${outcome}&flow=create`, undefined, onCreateFailed);

      expect(onCreateFailed).toHaveBeenCalledWith(outcome);
      expect(toast.error).not.toHaveBeenCalled();
      expect(toast.info).not.toHaveBeenCalled();
      expect(window.location.search).toBe("?tab=keys");
    },
  );

  it("keeps the toast for a renewal's failure, which has no dialog", () => {
    const onCreateFailed = vi.fn();

    arriveAt("?dropbox=refused", undefined, onCreateFailed);

    expect(onCreateFailed).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/refused/));
  });

  it("keeps the toast for a create failure when the page cannot reopen a dialog", () => {
    arriveAt("?dropbox=refused&flow=create");

    expect(toast.error).toHaveBeenCalled();
  });

  it.each(["authorized", "held"])("forgets the draft once %s", async (outcome) => {
    const owner = { userId: "user-1", orgId: "org-1" };
    await saveDropboxDraft(
      { name: "n", description: null, visibility: "org", app_key: "k" },
      owner,
    );
    const reference = window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE) ?? "";

    arriveAt(`?dropbox=${outcome}&flow=create`, vi.fn(), vi.fn());

    expect(window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE)).toBeNull();
    await waitFor(async () => expect(await storedDropboxDraft(reference)).toBeUndefined());
  });

  it("says a cancelled consent saved nothing, without calling it an error", () => {
    arriveAt("?dropbox=declined");

    expect(toast.info).toHaveBeenCalledWith(expect.stringMatching(/cancelled/));
    expect(toast.error).not.toHaveBeenCalled();
  });

  it.each([
    ["expired", /expired or was already used/],
    ["other_account", /different Dropbox account/],
    ["no_refresh_token", /no refresh token/],
    ["refused", /refused the app key/],
    ["unreachable", /could not be reached/],
    ["missing", /no longer here/],
    ["failed", /failed/],
  ])("answers %s with its own sentence", (outcome, text) => {
    arriveAt(`?dropbox=${outcome}`);

    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(text));
    expect(toast.success).not.toHaveBeenCalled();
  });

  it.each([
    ["revoking", /asking Dropbox to revoke/],
    ["kept", /left valid/],
  ])("adds what became of the earlier authorization: %s", (previous, text) => {
    arriveAt(`?dropbox=authorized&previous=${previous}`);

    expect(toast.success).toHaveBeenCalledWith("Dropbox is authorized.");
    expect(toast.info).toHaveBeenCalledWith(expect.stringMatching(text));
    expect(toast.warning).not.toHaveBeenCalled();
  });

  it.each(["revoked", "not_revoked"])("ignores the old link value %s", (previous) => {
    arriveAt(`?dropbox=authorized&previous=${previous}`);

    expect(toast.info).not.toHaveBeenCalled();
    expect(toast.warning).not.toHaveBeenCalled();
  });

  it("adds nothing about an earlier authorization it does not know of", () => {
    arriveAt("?dropbox=authorized&previous=whatever");

    expect(toast.info).not.toHaveBeenCalled();
    expect(toast.warning).not.toHaveBeenCalled();
  });

  it("does not report an earlier authorization when nothing was authorized", () => {
    arriveAt("?dropbox=failed&previous=revoking");

    expect(toast.info).not.toHaveBeenCalled();
  });

  it("strips what it read, so a reload does not announce it again", () => {
    arriveAt("?tab=keys&dropbox=authorized&previous=kept");

    expect(window.location.search).toBe("?tab=keys");
  });

  it("believes only the names it knows", () => {
    arriveAt("?dropbox=%3Cscript%3E");

    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.error).not.toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it("says nothing on an ordinary visit", () => {
    arriveAt("");

    expect(toast.success).not.toHaveBeenCalled();
    expect(toast.error).not.toHaveBeenCalled();
  });
});
