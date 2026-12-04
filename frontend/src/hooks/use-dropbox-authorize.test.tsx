import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDropboxAuthorize } from "./use-dropbox-authorize";
import { apiClient } from "@/lib/api-client";
import { SessionChangedError } from "@/lib/api-error";
import { saveDropboxDraft, takeDropboxDraft } from "@/lib/dropbox-draft";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import {
  DROPBOX_DRAFT_REFERENCE,
  setupDropboxDraftStorage,
  storedDropboxDraft,
} from "@/test-utils/dropbox-draft";
import type { User } from "@/types";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const FIELDS = {
  app_key: "abcdefghij12345",
  app_secret: "app-secret-value",
  name: "Dropbox",
  description: null,
  visibility: "org" as const,
};
const OWNER = { userId: "user-1", orgId: "org-1" };

setupDropboxDraftStorage();

describe("useDropboxAuthorize", () => {
  const assign = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    useAuthStore.setState({ user: { id: OWNER.userId } as User });
    useOrgStore.setState({ activeOrgId: OWNER.orgId });
    window.history.replaceState({}, "", "/pl/vault");
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...window.location, pathname: "/pl/vault", assign },
    });
  });
  afterEach(() => vi.restoreAllMocks());

  it("asks for the redirect address only when the form wants to show it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      redirect_uri: "https://console.example/api/secrets/dropbox/callback",
      accepted_by_dropbox: true,
    });

    const idle = renderHook(() => useDropboxAuthorize(), { wrapper });
    expect(apiClient.get).not.toHaveBeenCalled();
    expect(idle.result.current.redirect).toBeNull();

    const shown = renderHook(() => useDropboxAuthorize({ redirectUri: true }), { wrapper });
    await waitFor(() => expect(shown.result.current.redirect).not.toBeNull());
    expect(apiClient.get).toHaveBeenCalledWith("/secrets/dropbox/redirect-uri");
  });

  it("posts the fields and the page to return to, then goes to Dropbox", async () => {
    let reference = "";
    vi.mocked(apiClient.post).mockImplementation(async () => {
      reference = window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE) ?? "";
      expect(await storedDropboxDraft(reference)).toBeDefined();
      return { authorization_url: "https://www.dropbox.com/oauth2/authorize?state=s" };
    });
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });

    result.current.start.mutate(FIELDS);

    await waitFor(() => expect(assign).toHaveBeenCalled());
    expect(apiClient.post).toHaveBeenCalledWith("/secrets/dropbox/authorize", {
      ...FIELDS,
      return_to: "/pl/vault",
    });
    expect(assign).toHaveBeenCalledWith("https://www.dropbox.com/oauth2/authorize?state=s");
    expect(reference).not.toContain(FIELDS.app_secret);
    const { app_key, name, description, visibility } = FIELDS;
    expect(await takeDropboxDraft(OWNER)).toEqual({ app_key, name, description, visibility });
  });

  it("posts only the credential's id to authorize it again", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      authorization_url: "https://www.dropbox.com/oauth2/authorize?state=t",
    });
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });

    result.current.reauthorize.mutate("secret-1");

    await waitFor(() => expect(assign).toHaveBeenCalled());
    expect(apiClient.post).toHaveBeenCalledWith("/secrets/dropbox/reauthorize", {
      secret_id: "secret-1",
      return_to: "/pl/vault",
    });
  });

  it("stays where it is when the start is refused", async () => {
    let reference = "";
    vi.mocked(apiClient.post).mockImplementation(async () => {
      reference = window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE) ?? "";
      throw new Error("A secret named Dropbox exists");
    });
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });

    result.current.start.mutate(FIELDS);

    await waitFor(() => expect(result.current.start.isError).toBe(true));
    expect(assign).not.toHaveBeenCalled();
    expect(reference).toMatch(/^[a-f0-9-]{36}$/);
    expect(window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE)).toBeNull();
    expect(await storedDropboxDraft(reference)).toBeUndefined();
  });

  it.each(["organization", "session"])(
    "does not post a draft under a new %s",
    async (authority) => {
      const release = Promise.withResolvers<void>();
      const encrypt = crypto.subtle.encrypt.bind(crypto.subtle);
      const sealing = vi.spyOn(crypto.subtle, "encrypt").mockImplementationOnce(async (...args) => {
        await release.promise;
        return encrypt(...args);
      });
      const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });
      result.current.start.mutate(FIELDS);

      await waitFor(() => expect(sealing).toHaveBeenCalled());
      if (authority === "organization") useOrgStore.setState({ activeOrgId: "org-2" });
      else useAuthStore.getState().logout();
      release.resolve();

      await waitFor(() => expect(result.current.start.error).toBeInstanceOf(SessionChangedError));
      expect(apiClient.post).not.toHaveBeenCalled();
      expect(assign).not.toHaveBeenCalled();
      expect(window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE)).toBeNull();
    },
  );

  it("declines a queued attempt before it can save a draft in the new organization", async () => {
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });
    result.current.start.mutate(FIELDS);
    useOrgStore.setState({ activeOrgId: "org-2" });

    await waitFor(() => expect(result.current.start.error).toBeInstanceOf(SessionChangedError));
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(window.sessionStorage.getItem(DROPBOX_DRAFT_REFERENCE)).toBeNull();
  });

  it("ignores a stale authorization response and keeps the new organization's draft", async () => {
    const pending = Promise.withResolvers<{ authorization_url: string }>();
    vi.mocked(apiClient.post).mockReturnValueOnce(pending.promise);
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });
    result.current.start.mutate(FIELDS);
    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());

    const otherOwner = { ...OWNER, orgId: "org-2" };
    useOrgStore.setState({ activeOrgId: otherOwner.orgId });
    const otherDraft = { ...FIELDS, name: "Other organization" };
    await saveDropboxDraft(otherDraft, otherOwner);
    pending.resolve({ authorization_url: "https://www.dropbox.com/oauth2/authorize?state=s" });

    await waitFor(() => expect(result.current.start.error).toBeInstanceOf(SessionChangedError));
    expect(assign).not.toHaveBeenCalled();
    expect(await takeDropboxDraft(otherOwner)).toMatchObject({ name: otherDraft.name });
  });
});
