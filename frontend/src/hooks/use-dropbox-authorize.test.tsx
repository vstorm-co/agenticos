import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useDropboxAuthorize } from "./use-dropbox-authorize";
import { apiClient } from "@/lib/api-client";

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

describe("useDropboxAuthorize", () => {
  const assign = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState({}, "", "/pl/vault");
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...window.location, pathname: "/pl/vault", assign },
    });
  });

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
    vi.mocked(apiClient.post).mockResolvedValue({
      authorization_url: "https://www.dropbox.com/oauth2/authorize?state=s",
    });
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });

    result.current.start.mutate(FIELDS);

    await waitFor(() => expect(assign).toHaveBeenCalled());
    expect(apiClient.post).toHaveBeenCalledWith("/secrets/dropbox/authorize", {
      ...FIELDS,
      return_to: "/pl/vault",
    });
    expect(assign).toHaveBeenCalledWith("https://www.dropbox.com/oauth2/authorize?state=s");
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
    vi.mocked(apiClient.post).mockRejectedValue(new Error("A secret named Dropbox exists"));
    const { result } = renderHook(() => useDropboxAuthorize(), { wrapper });

    result.current.start.mutate(FIELDS);

    await waitFor(() => expect(result.current.start.isError).toBe(true));
    expect(assign).not.toHaveBeenCalled();
  });
});
