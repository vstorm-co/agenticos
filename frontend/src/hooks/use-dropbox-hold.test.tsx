import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { useDropboxHold } from "./use-dropbox-hold";
import { ApiError, apiClient } from "@/lib/api-client";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const HELD = {
  name: "Team Dropbox",
  description: null,
  visibility: "org" as const,
  app_key: "abcdefghij12345",
  hold_id: "i".repeat(22),
  expires_at: "2026-11-30T12:15:00Z",
};

describe("a Dropbox grant that waits to be saved", () => {
  beforeEach(() => vi.clearAllMocks());

  it("loads what was typed before leaving, once, and counts a new generation", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(HELD);
    const { result } = renderHook(() => useDropboxHold(), { wrapper });
    expect(result.current.held).toBeNull();

    await act(() => result.current.load());

    expect(apiClient.get).toHaveBeenCalledTimes(1);
    expect(apiClient.get).toHaveBeenCalledWith("/secrets/dropbox/held");
    expect(result.current.held).toEqual(HELD);
    expect(result.current.generation).toBe(1);
  });

  it("says it expired when nothing is held any more, and holds nothing", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("404"));
    const { result } = renderHook(() => useDropboxHold(), { wrapper });

    await act(() => result.current.load());

    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/expired or was already used/));
    expect(result.current.held).toBeNull();
    expect(result.current.generation).toBe(0);
  });

  it("answers yes or no, so the page opens the dialog only for a grant it has", async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(HELD).mockRejectedValueOnce(new Error("x"));
    const { result } = renderHook(() => useDropboxHold(), { wrapper });

    expect(await act(() => result.current.load())).toBe(true);
    expect(await act(() => result.current.load())).toBe(false);
  });

  it("says what went wrong, not that it expired, when the read itself failed", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "The server broke"));
    const { result } = renderHook(() => useDropboxHold(), { wrapper });

    await act(() => result.current.load());

    expect(toast.error).toHaveBeenCalledWith("The server broke");
  });

  it("says it expired for a 404 from the server", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new ApiError(404, "Not found"));
    const { result } = renderHook(() => useDropboxHold(), { wrapper });

    await act(() => result.current.load());

    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/expired or was already used/));
  });

  it("saves with only the name, note and visibility, then announces and forgets the hold", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(HELD);
    vi.mocked(apiClient.post).mockResolvedValue({ name: "Team Dropbox", hint: "2345" });
    const { result } = renderHook(() => useDropboxHold(), { wrapper });
    await act(() => result.current.load());

    await act(() =>
      result.current.save.mutateAsync({
        name: "Team Dropbox",
        description: null,
        visibility: "org",
      }),
    );

    expect(apiClient.post).toHaveBeenCalledWith("/secrets/dropbox/held", {
      name: "Team Dropbox",
      description: null,
      visibility: "org",
      hold_id: "i".repeat(22),
    });
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("2345"));
    expect(result.current.held).toBeNull();
  });

  it("keeps the hold when Save is refused", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(HELD);
    vi.mocked(apiClient.post).mockRejectedValue(new Error("A secret with that name exists"));
    const { result } = renderHook(() => useDropboxHold(), { wrapper });
    await act(() => result.current.load());

    await act(async () => {
      await expect(
        result.current.save.mutateAsync({ name: "Taken", description: null, visibility: "org" }),
      ).rejects.toThrow();
    });

    expect(result.current.held).toEqual(HELD);
  });

  it("discards by asking the server to revoke it, and forgets it at once", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(HELD);
    vi.mocked(apiClient.post).mockResolvedValue(undefined);
    const { result } = renderHook(() => useDropboxHold(), { wrapper });
    await act(() => result.current.load());

    act(() => result.current.discard());

    expect(result.current.held).toBeNull();
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/secrets/dropbox/held/discard", {
        hold_id: HELD.hold_id,
      }),
    );
  });

  it("does not ask the server to discard a grant when none is displayed", () => {
    const { result } = renderHook(() => useDropboxHold(), { wrapper });

    act(() => result.current.discard());

    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("drops it locally without a request when the server no longer has it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(HELD);
    const { result } = renderHook(() => useDropboxHold(), { wrapper });
    await act(() => result.current.load());

    act(() => result.current.drop());

    expect(result.current.held).toBeNull();
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});
