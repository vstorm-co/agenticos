import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useArtifact,
  useArtifactAgents,
  useArtifactData,
  useArtifactDisclosure,
  useArtifacts,
  useArtifactView,
  useArtifactThumbnail,
  useThumbnailFrame,
  usePublicArtifactUnlock,
  usePublicDataDisclosure,
} from "./use-artifacts";
import { ApiError, apiClient } from "@/lib/api-client";
import { useOrgStore, useAuthStore } from "@/stores";
import type { ArtifactDetail } from "@/types/artifact";

vi.mock("@/lib/api-client", () => ({
  ApiError: class ApiError extends Error {
    constructor(
      public status: number,
      message: string,
    ) {
      super(message);
    }
  },
  apiClient: { get: vi.fn(), put: vi.fn(), patch: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));
const unlock = vi.fn();
vi.mock("@/lib/public-artifact-api", () => ({
  unlockPublicArtifact: (...args: unknown[]) => unlock(...args),
}));
vi.mock("@/components/public-config/public-config-provider", () => ({
  usePublicConfig: () => ({ apiUrl: "https://api.example" }),
}));
const toastSuccess = vi.fn();
const toastError = vi.fn();
const toastWarning = vi.fn();
vi.mock("sonner", () => ({
  toast: {
    success: (...args: unknown[]) => toastSuccess(...args),
    error: (...args: unknown[]) => toastError(...args),
    warning: (...args: unknown[]) => toastWarning(...args),
  },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const DETAIL: ArtifactDetail = {
  id: "a1",
  name: "weekly-report",
  title: "Weekly report",
  visibility: "private",
  owner_user_id: "u1",
  agent_id: "ag1",
  environment_id: null,
  environment_name: null,
  public_url: null,
  published_at: "2026-09-22T10:00:00Z",
  archived_at: null,
  current_version: null,
  created_at: "2026-09-01T10:00:00Z",
  updated_at: null,
  can_edit: true,
  may_change_owner: false,
  may_grant_edit_data: false,
  may_confirm_public_data: false,
  public_data: null,
  live: false,
  bindings: [],
  consent: null,
  following: false,
  public_link: {
    expires_at: null,
    pinned_version_id: null,
    pinned_version: null,
    password_protected: false,
    view_count: 0,
    last_viewed_at: null,
    embed_origins: [],
    embed_url: null,
  },
};

describe("useArtifacts", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks the server for one page of what the caller may open", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [DETAIL], total: 7 });
    const { result } = renderHook(() => useArtifacts({ search: "weekly", skip: 5, limit: 5 }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledWith("/apps?q=weekly&skip=5&limit=5");
    expect(result.current.artifacts).toHaveLength(1);
    expect(result.current.total).toBe(7);
  });

  it("answers an empty page before the first response", () => {
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useArtifacts(), { wrapper });
    expect(result.current.artifacts).toEqual([]);
    expect(result.current.total).toBe(0);
    expect(apiClient.get).toHaveBeenCalledWith("/apps?skip=0&limit=50");
  });

  it("narrows to one agent's pages when asked", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    renderHook(() => useArtifacts({ agentId: "ag 1" }), { wrapper });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps?agent_id=ag+1&skip=0&limit=50"),
    );
  });

  it("asks for what one group was given when grouped by one", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    renderHook(() => useArtifacts({ groupId: "g1" }), { wrapper });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps?skip=0&limit=50&group_id=g1"),
    );
  });

  it("asks for one project's apps when opened inside it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    renderHook(() => useArtifacts({ projectId: "p1" }), { wrapper });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps?skip=0&limit=50&project_id=p1"),
    );
  });

  it("asks for archived pages only when told to", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    renderHook(() => useArtifacts({ includeArchived: true }), { wrapper });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps?include_archived=true&skip=0&limit=50"),
    );
  });
});

describe("useArtifactAgents", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lists the publishers once it is allowed to ask", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [{ id: "ag1", name: "Reporter" }] });
    const { result } = renderHook(() => useArtifactAgents(true), { wrapper });
    await waitFor(() => expect(result.current.agents).toEqual([{ id: "ag1", name: "Reporter" }]));
    expect(apiClient.get).toHaveBeenCalledWith("/apps/agents");
  });

  it("asks nothing for a caller who may not see artifacts", () => {
    const { result } = renderHook(() => useArtifactAgents(false), { wrapper });
    expect(result.current.agents).toEqual([]);
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("useArtifact", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      Promise.resolve(path.endsWith("/versions") ? { items: [], total: 0 } : DETAIL),
    );
  });

  it("reads the artifact and then its versions", async () => {
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact?.title).toBe("Weekly report"));
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/versions"));
    expect(result.current.versions).toEqual([]);
  });

  it("asks for no versions of an archived page, which serves none", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ ...DETAIL, archived_at: "2026-10-01T00:00:00Z" });
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact?.archived_at).not.toBeNull());
    expect(apiClient.get).not.toHaveBeenCalledWith("/apps/a1/versions");
  });

  it("archives and restores it, and says so, or toasts the refusal", async () => {
    vi.mocked(apiClient.post)
      .mockResolvedValueOnce({ ...DETAIL, archived_at: "2026-10-01T00:00:00Z" })
      .mockResolvedValueOnce(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.archive.mutateAsync());
    expect(apiClient.post).toHaveBeenCalledWith("/apps/a1/archive");
    expect(toastSuccess).toHaveBeenCalledWith("Artifact archived");
    await act(() => result.current.unarchive.mutateAsync());
    expect(apiClient.post).toHaveBeenCalledWith("/apps/a1/unarchive");
    expect(toastSuccess).toHaveBeenCalledWith("Artifact restored");

    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("no"));
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("no"));
    await act(async () => {
      await result.current.archive.mutateAsync().catch(() => undefined);
      await result.current.unarchive.mutateAsync().catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledTimes(2);
  });

  it("reports a refusal as an error rather than an empty artifact", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("404"));
    const { result } = renderHook(() => useArtifact("gone"), { wrapper });
    await waitFor(() => expect(result.current.error).not.toBeNull());
    expect(result.current.artifact).toBeNull();
  });

  it("turns the public link on and off, and says so", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({ ...DETAIL, public_url: "https://x/a/k" });
    vi.mocked(apiClient.delete).mockResolvedValue(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    // The detail is refetched after a write, so what the page ends up showing is
    // the server's answer rather than the mutation's echo of it.
    vi.mocked(apiClient.get).mockResolvedValue({ ...DETAIL, public_url: "https://x/a/k" });
    await act(() => result.current.enablePublicLink.mutateAsync());
    await waitFor(() => expect(result.current.artifact?.public_url).toBe("https://x/a/k"));
    expect(apiClient.put).toHaveBeenCalledWith("/apps/a1/public-link");
    expect(toastSuccess).toHaveBeenCalledWith("Public link ready");

    await act(() => result.current.disablePublicLink.mutateAsync());
    expect(apiClient.delete).toHaveBeenCalledWith("/apps/a1/public-link");
    expect(toastSuccess).toHaveBeenCalledWith("Public link turned off");
  });

  it("deletes it and toasts, or toasts the refusal", async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce(undefined);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.remove.mutateAsync());
    expect(apiClient.delete).toHaveBeenCalledWith("/apps/a1");
    expect(toastSuccess).toHaveBeenCalledWith("App deleted");

    vi.mocked(apiClient.put).mockRejectedValueOnce(new Error("nope"));
    await act(async () => {
      await result.current.enablePublicLink.mutateAsync().catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalled();
  });

  it("retitles it in place, and leaves a refusal and the confirmation to the field", async () => {
    const renamed = { ...DETAIL, title: "Monthly report" };
    vi.mocked(apiClient.patch).mockImplementationOnce(() => {
      // What the artifact reads as once the new title has landed.
      vi.mocked(apiClient.get).mockImplementation((path: string) =>
        Promise.resolve(path.endsWith("/versions") ? { items: [], total: 0 } : renamed),
      );
      return Promise.resolve(renamed);
    });
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.rename.mutateAsync("Monthly report"));
    expect(apiClient.patch).toHaveBeenCalledWith("/apps/a1", { title: "Monthly report" });
    await waitFor(() => expect(result.current.artifact?.title).toBe("Monthly report"));
    expect(toastSuccess).not.toHaveBeenCalled();

    vi.mocked(apiClient.patch).mockRejectedValueOnce(new ApiError(422, "Too long"));
    await act(async () => {
      await result.current.rename.mutateAsync("x").catch(() => undefined);
    });
    expect(toastError).not.toHaveBeenCalled();
  });

  it("saves the link's settings and leaves a refusal to the form", async () => {
    vi.mocked(apiClient.patch).mockResolvedValueOnce(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.updatePublicLink.mutateAsync({ password: null }));
    expect(apiClient.patch).toHaveBeenCalledWith("/apps/a1/public-link", { password: null });
    expect(toastSuccess).toHaveBeenCalledWith("Public link settings saved");

    vi.mocked(apiClient.patch).mockRejectedValueOnce(new Error("bad"));
    await act(async () => {
      await result.current.updatePublicLink.mutateAsync({}).catch(() => undefined);
    });
    expect(toastError).not.toHaveBeenCalled();
  });

  it("restores a kept version and names the version it became", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      ...DETAIL,
      current_version: {
        id: "v9",
        number: 9,
        media_type: "text/html",
        size_bytes: 1,
        run_id: null,
        restored_from: null,
        consent_state: "not_needed",
        created_at: "2026-09-30T10:00:00Z",
      },
    });
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.restoreVersion.mutateAsync("v2"));
    expect(apiClient.post).toHaveBeenCalledWith("/apps/a1/versions/v2/restore");
    expect(toastSuccess).toHaveBeenCalledWith("Restored as version 9");

    vi.mocked(apiClient.post).mockResolvedValueOnce(DETAIL);
    await act(() => result.current.restoreVersion.mutateAsync("v1"));
    expect(toastSuccess).toHaveBeenCalledWith("Restored as version 0");

    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("gone"));
    await act(async () => {
      await result.current.restoreVersion.mutateAsync("v0").catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalled();
    expect(toastWarning).not.toHaveBeenCalled();
  });
});

describe("a page's consent", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      Promise.resolve(path.endsWith("/versions") ? { items: [], total: 0 } : DETAIL),
    );
  });

  it("confirms the fingerprint shown, and leaves a refusal to the dialog", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() =>
      result.current.confirmData.mutateAsync({ versionId: "v2", fingerprint: "f".repeat(64) }),
    );
    expect(apiClient.post).toHaveBeenCalledWith("/apps/a1/versions/v2/consent", {
      fingerprint: "f".repeat(64),
    });
    expect(toastSuccess).toHaveBeenCalledWith("Data confirmed");

    // Another refusal is the dialog's to show: no toast, nothing read again.
    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(403, "not yours"));
    const reads = vi.mocked(apiClient.get).mock.calls.length;
    await act(async () => {
      await result.current.confirmData
        .mutateAsync({ versionId: "v2", fingerprint: "d".repeat(64) })
        .catch(() => undefined);
    });
    expect(toastError).not.toHaveBeenCalled();
    expect(vi.mocked(apiClient.get).mock.calls.length).toBe(reads);

    // A 409 means a newer version landed: say so and read the page again.
    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(409, "changed"));
    await act(async () => {
      await result.current.confirmData
        .mutateAsync({ versionId: "v2", fingerprint: "e".repeat(64) })
        .catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledOnce();
    await waitFor(() => expect(vi.mocked(apiClient.get).mock.calls.length).toBeGreaterThan(reads));
  });

  it("withdraws, and toasts a refusal", async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.withdrawConsent.mutateAsync());
    expect(apiClient.delete).toHaveBeenCalledWith("/apps/a1/consent");
    expect(toastSuccess).toHaveBeenCalledWith("Data sharing stopped");

    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("no"));
    await act(async () => {
      await result.current.withdrawConsent.mutateAsync().catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledOnce();
  });

  it("switches auto-consent with the text confirmed, and toasts a refusal", async () => {
    vi.mocked(apiClient.patch).mockResolvedValueOnce({ ...DETAIL });
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() =>
      result.current.setAutoConsent.mutateAsync({ enabled: true, confirmed: "auto_consent.v2" }),
    );
    expect(apiClient.patch).toHaveBeenCalledWith("/apps/a1/auto-consent", {
      enabled: true,
      confirmed: "auto_consent.v2",
    });

    vi.mocked(apiClient.patch).mockRejectedValueOnce(new Error("no"));
    await act(async () => {
      await result.current.setAutoConsent.mutateAsync({ enabled: false }).catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledOnce();
  });

  it("hands the page to another member, and toasts a refusal", async () => {
    vi.mocked(apiClient.put).mockResolvedValueOnce({ ...DETAIL, owner_user_id: "u2" });
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.changeOwner.mutateAsync("u2"));
    expect(apiClient.put).toHaveBeenCalledWith("/apps/a1/owner", { user_id: "u2" });
    expect(toastSuccess).toHaveBeenCalledWith("Owner changed");

    vi.mocked(apiClient.put).mockRejectedValueOnce(new Error("no"));
    await act(async () => {
      await result.current.changeOwner.mutateAsync("u3").catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledOnce();
  });

  it("reads the disclosure only while the dialog is open", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ version: 2 });
    const { result, rerender } = renderHook(
      ({ open }: { open: boolean }) => useArtifactDisclosure("a1", "v2", open),
      { wrapper, initialProps: { open: false } },
    );
    expect(apiClient.get).not.toHaveBeenCalled();

    rerender({ open: true });
    await waitFor(() => expect(result.current.data).toEqual({ version: 2 }));
    expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/versions/v2/disclosure");
  });
});

describe("a page's data on its public link", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      Promise.resolve(path.endsWith("/versions") ? { items: [], total: 0 } : DETAIL),
    );
  });

  it("confirms with both digests and says so, and leaves a refusal to the dialog", async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() =>
      result.current.confirmPublicData.mutateAsync({
        fingerprint: "f".repeat(64),
        audience_digest: "d".repeat(64),
      }),
    );
    expect(apiClient.post).toHaveBeenCalledWith("/apps/a1/public-data", {
      fingerprint: "f".repeat(64),
      audience_digest: "d".repeat(64),
      confirmed: true,
    });
    expect(toastSuccess).toHaveBeenCalledWith("Live data shown on the public link");

    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(403, "not yours"));
    const reads = vi.mocked(apiClient.get).mock.calls.length;
    await act(async () => {
      await result.current.confirmPublicData
        .mutateAsync({ fingerprint: "a".repeat(64), audience_digest: "b".repeat(64) })
        .catch(() => undefined);
    });
    expect(toastError).not.toHaveBeenCalled();
    expect(vi.mocked(apiClient.get).mock.calls.length).toBe(reads);

    // A 409: the queries or the audience moved, so say so and read the page again.
    vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(409, "changed"));
    await act(async () => {
      await result.current.confirmPublicData
        .mutateAsync({ fingerprint: "a".repeat(64), audience_digest: "b".repeat(64) })
        .catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledOnce();
    await waitFor(() => expect(vi.mocked(apiClient.get).mock.calls.length).toBeGreaterThan(reads));
  });

  it("withdraws, and toasts a refusal", async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    await act(() => result.current.withdrawPublicData.mutateAsync());
    expect(apiClient.delete).toHaveBeenCalledWith("/apps/a1/public-data");
    expect(toastSuccess).toHaveBeenCalledWith("Live data hidden from the public link");

    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error("no"));
    await act(async () => {
      await result.current.withdrawPublicData.mutateAsync().catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalledOnce();
  });

  it("reads the disclosure only while the dialog is open", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ version: 2 });
    const { result, rerender } = renderHook(
      ({ open }: { open: boolean }) => usePublicDataDisclosure("a1", open),
      { wrapper, initialProps: { open: false } },
    );
    expect(apiClient.get).not.toHaveBeenCalled();

    rerender({ open: true });
    await waitFor(() => expect(result.current.data).toEqual({ version: 2 }));
    expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/public-data");
  });
});

describe("useArtifact follow", () => {
  beforeEach(() => vi.clearAllMocks());

  it("follows with a PUT, unfollows with a DELETE, and keeps the answer", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(DETAIL);
    const { result } = renderHook(() => useArtifact("a1"), { wrapper });
    await waitFor(() => expect(result.current.artifact).not.toBeNull());

    vi.mocked(apiClient.put).mockResolvedValueOnce({ ...DETAIL, following: true });
    await act(() => result.current.follow.mutateAsync(true));
    expect(apiClient.put).toHaveBeenCalledWith("/apps/a1/follow");
    await waitFor(() => expect(result.current.artifact?.following).toBe(true));

    vi.mocked(apiClient.delete).mockResolvedValueOnce({ ...DETAIL, following: false });
    await act(() => result.current.follow.mutateAsync(false));
    expect(apiClient.delete).toHaveBeenCalledWith("/apps/a1/follow");
    // The button's own label says whether you follow; no toast repeats it.
    expect(toastSuccess).not.toHaveBeenCalled();

    vi.mocked(apiClient.put).mockRejectedValueOnce(new Error("gone"));
    await act(async () => {
      await result.current.follow.mutateAsync(true).catch(() => undefined);
    });
    expect(toastError).toHaveBeenCalled();
  });
});

describe("usePublicArtifactUnlock", () => {
  beforeEach(() => vi.clearAllMocks());

  it("sends the password to this deployment's API for this link", async () => {
    unlock.mockResolvedValue({ password_required: false, title: "T" });
    const { result } = renderHook(() => usePublicArtifactUnlock("key"), { wrapper });
    await act(() => result.current.mutateAsync("hunter22"));
    expect(unlock).toHaveBeenCalledWith("https://api.example", "key", "hunter22");
  });
});

describe("useArtifactView", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks for the current version when none is named", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      url: "https://api/x",
      expires_at: "",
      version: {},
    });
    const { result } = renderHook(() => useArtifactView("a1", null, true), { wrapper });
    await waitFor(() => expect(result.current.data?.url).toBe("https://api/x"));
    expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/view");
  });

  it("names the version a link pinned", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ url: "u", expires_at: "", version: {} });
    renderHook(() => useArtifactView("a1", "v 2", true), { wrapper });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/view?version_id=v%202"),
    );
  });

  it("asks for no data unless told to, and says so when it is", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ url: "u", expires_at: "", version: {} });
    renderHook(() => useArtifactView("a1", null, true, true), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/view?data=true"));
    renderHook(() => useArtifactView("a1", "v 2", true, true), { wrapper });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/view?version_id=v%202&data=true"),
    );
  });

  it("keeps the thumbnail separate from a live panel and omits bound records", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ url: "https://content.test/page" });
    renderHook(() => useArtifactView("a1", "v 2", true), { wrapper });
    renderHook(() => useThumbnailFrame("a1", "v 2"), { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(apiClient.get).toHaveBeenLastCalledWith("/apps/a1/view?version_id=v%202");
  });
  it("asks nothing until it is enabled", () => {
    renderHook(() => useArtifactView("a1", null, false), { wrapper });
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

describe("useArtifactData", () => {
  beforeEach(() => vi.clearAllMocks());

  it("reads the data of the version it was given", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      bindings: {},
      current: true,
      read_at: "2026-10-20T10:00:00Z",
    });
    const { result } = renderHook(() => useArtifactData("a1", "v1", true), { wrapper });
    await waitFor(() => expect(result.current.data?.bindings).toEqual({}));
    expect(apiClient.get).toHaveBeenCalledWith("/apps/a1/versions/v1/data");
  });

  it("waits until it is enabled and has a version", () => {
    renderHook(() => useArtifactData("a1", undefined, true), { wrapper });
    renderHook(() => useArtifactData("a1", "v1", false), { wrapper });
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it("retries a busy answer and nothing else", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(apiClient.get).mockRejectedValue(new ApiError(429, "busy"));
      const busy = renderHook(() => useArtifactData("a1", "v1", true), { wrapper });
      await vi.advanceTimersByTimeAsync(3000);
      await waitFor(() => expect(busy.result.current.isError).toBe(true));
      expect(apiClient.get).toHaveBeenCalledTimes(3);

      vi.mocked(apiClient.get).mockClear();
      vi.mocked(apiClient.get).mockRejectedValue(new ApiError(500, "boom"));
      const broken = renderHook(() => useArtifactData("a2", "v1", true), { wrapper });
      await vi.advanceTimersByTimeAsync(3000);
      await waitFor(() => expect(broken.result.current.isError).toBe(true));
      expect(apiClient.get).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("settle", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      Promise.resolve(
        path.endsWith("/versions")
          ? { items: [], total: 0 }
          : path.includes("/view")
            ? { url: "u", expires_at: "", version: {} }
            : path.endsWith("/data")
              ? { bindings: {}, current: true, read_at: "" }
              : DETAIL,
      ),
    );
  });

  function both(id: string) {
    return renderHook(
      () => ({
        artifact: useArtifact(id),
        view: useArtifactView(id, null, true),
        data: useArtifactData(id, "v1", true),
      }),
      { wrapper },
    );
  }
  const calls = (suffix: string) =>
    vi.mocked(apiClient.get).mock.calls.filter(([p]) => String(p).includes(suffix)).length;

  it("does not reload an open page when the public link changes", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({ ...DETAIL, public_url: "https://x/a/k" });
    const { result } = both("a1");
    await waitFor(() => expect(result.current.view.data).toBeDefined());
    await waitFor(() => expect(result.current.data.data).toBeDefined());
    const views = calls("/view");
    const dataLoads = calls("/data");
    const linked = { ...DETAIL, public_url: "https://x/a/k" };
    vi.mocked(apiClient.get).mockImplementation((path: string) =>
      Promise.resolve(path.endsWith("/versions") ? { items: [], total: 0 } : linked),
    );
    await act(() => result.current.artifact.enablePublicLink.mutateAsync());
    await waitFor(() => expect(result.current.artifact.artifact?.public_url).toBe("https://x/a/k"));
    expect(calls("/view")).toBe(views);
    expect(calls("/data")).toBe(dataLoads);
  });

  it("reloads the current page after a restore", async () => {
    vi.mocked(apiClient.post).mockResolvedValue(DETAIL);
    const { result } = both("a1");
    await waitFor(() => expect(result.current.view.data).toBeDefined());
    await waitFor(() => expect(result.current.data.data).toBeDefined());
    const views = calls("/view");
    const dataLoads = calls("/data");
    await act(() => result.current.artifact.restoreVersion.mutateAsync("v2"));
    await waitFor(() => expect(calls("/view")).toBeGreaterThan(views));
    await waitFor(() => expect(calls("/data")).toBeGreaterThan(dataLoads));
  });
});

describe("cached static App previews", () => {
  beforeEach(() => vi.clearAllMocks());
  function cachedWrapper() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return function Cached({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    };
  }

  it("keeps an in-flight render across opening an App and returning", async () => {
    let complete!: (value: { version_id: string; state: string; image: string }) => void;
    vi.mocked(apiClient.get).mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const wrap = cachedWrapper();
    const first = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(1));
    first.unmount();
    const second = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
    await act(async () =>
      complete({ version_id: "v1", state: "ready", image: "data:image/jpeg;base64,aA==" }),
    );
    await waitFor(() => expect(second.result.current.isSuccess).toBe(true));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    second.unmount();
    const third = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
    expect(third.result.current.data?.version_id).toBe("v1");
    expect(apiClient.get).toHaveBeenCalledTimes(1);
  });

  it("does not restart a failed preview on every Back navigation", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("Unavailable version"));
    const wrap = cachedWrapper();
    const first = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
    await waitFor(() => expect(first.result.current.isError).toBe(true));
    first.unmount();
    const again = renderHook(({ seen }) => useArtifactThumbnail("a", "v1", seen), {
      initialProps: { seen: false },
      wrapper: wrap,
    });
    again.rerender({ seen: true });
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    expect(again.result.current.isError).toBe(true);
  });

  it("fetches a fresh image when a new version is published", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      version_id: "v1",
      state: "ready",
      image: "data:image/jpeg;base64,aA==",
    });
    const { result, rerender } = renderHook(
      ({ version }) => useArtifactThumbnail("a", version, true),
      { initialProps: { version: "v1" }, wrapper: cachedWrapper() },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    rerender({ version: "v2" });
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith("/apps/a/thumbnail?version_id=v2"),
    );
  });

  it("recovers a temporary renderer failure without reopening the chat", async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(apiClient.get)
        .mockResolvedValueOnce({
          version_id: "v1",
          state: "unavailable",
          image: null,
          retryable: true,
        })
        .mockResolvedValue({
          version_id: "v1",
          state: "ready",
          image: "data:image/jpeg;base64,aA==",
        });
      const preview = renderHook(() => useArtifactThumbnail("a", "v1", true), {
        wrapper: cachedWrapper(),
      });
      await act(async () => vi.advanceTimersByTimeAsync(10000));
      expect(preview.result.current.data?.image).toBe("data:image/jpeg;base64,aA==");
      expect(apiClient.get).toHaveBeenCalledTimes(2);
      preview.unmount();
    } finally {
      vi.clearAllTimers();
      vi.useRealTimers();
    }
  });

  it.each(["ready", "unavailable"] as const)(
    "finishes bounded recovery after unmounting before the first response (%s)",
    async (finalState) => {
      vi.useFakeTimers();
      try {
        let complete!: (value: {
          version_id: string;
          state: string;
          image: null;
          retryable: boolean;
        }) => void;
        vi.mocked(apiClient.get)
          .mockImplementationOnce(() => new Promise((resolve) => (complete = resolve)))
          .mockResolvedValue({
            version_id: "v1",
            state: finalState,
            image: finalState === "ready" ? "data:image/jpeg;base64,aA==" : null,
            retryable: true,
          });
        const wrap = cachedWrapper();
        const first = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
        expect(apiClient.get).toHaveBeenCalledTimes(1);
        first.unmount();
        await act(async () => {
          complete({ version_id: "v1", state: "unavailable", image: null, retryable: true });
          await vi.advanceTimersByTimeAsync(10000);
        });
        const expectedCalls = finalState === "ready" ? 2 : 3;
        expect(apiClient.get).toHaveBeenCalledTimes(expectedCalls);
        const again = renderHook(({ seen }) => useArtifactThumbnail("a", "v1", seen), {
          initialProps: { seen: false },
          wrapper: wrap,
        });
        again.rerender({ seen: true });
        await act(async () => vi.advanceTimersByTimeAsync(60000));
        expect(again.result.current.isSuccess).toBe(finalState === "ready");
        expect(again.result.current.isError).toBe(finalState === "unavailable");
        expect(apiClient.get).toHaveBeenCalledTimes(expectedCalls);
        again.unmount();
      } finally {
        vi.clearAllTimers();
        vi.useRealTimers();
      }
    },
  );

  it.each(["organization", "account"] as const)(
    "reverts unfinished recovery when the %s changes and can resume on return",
    async (identity) => {
      vi.useFakeTimers();
      const oldOrg = useOrgStore.getState().activeOrgId;
      const oldUser = useAuthStore.getState().user;
      try {
        vi.mocked(apiClient.get).mockResolvedValue({
          version_id: "v1",
          state: "unavailable",
          image: null,
          retryable: true,
        });
        const wrap = cachedWrapper();
        const first = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
        await act(async () => vi.advanceTimersByTimeAsync(0));
        expect(apiClient.get).toHaveBeenCalledTimes(1);
        first.unmount();
        act(() => {
          if (identity === "organization") useOrgStore.setState({ activeOrgId: "other-org" });
          else
            useAuthStore.setState({
              user: {
                id: "other-user",
                email: "other@example.com",
                is_active: true,
                created_at: "2026-11-18T00:00:00Z",
              },
            });
        });
        await act(async () => vi.advanceTimersByTimeAsync(10000));
        expect(apiClient.get).toHaveBeenCalledTimes(1);
        act(() => {
          useOrgStore.setState({ activeOrgId: oldOrg });
          useAuthStore.setState({ user: oldUser });
        });
        vi.mocked(apiClient.get).mockResolvedValue({
          version_id: "v1",
          state: "ready",
          image: "data:image/jpeg;base64,aA==",
        });
        const again = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
        await act(async () => vi.advanceTimersByTimeAsync(0));
        expect(again.result.current.isSuccess).toBe(true);
        expect(apiClient.get).toHaveBeenCalledTimes(2);
        again.unmount();
      } finally {
        useOrgStore.setState({ activeOrgId: oldOrg });
        useAuthStore.setState({ user: oldUser });
        vi.clearAllTimers();
        vi.useRealTimers();
      }
    },
  );

  it("bounds temporary retries across visibility changes and remounts", async () => {
    vi.useFakeTimers();
    try {
      vi.mocked(apiClient.get).mockResolvedValue({
        version_id: "v1",
        state: "unavailable",
        image: null,
        retryable: true,
      });
      const wrap = cachedWrapper();
      const preview = renderHook(() => useArtifactThumbnail("a", "v1", true), { wrapper: wrap });
      await act(async () => vi.advanceTimersByTimeAsync(10000));
      expect(preview.result.current.isError).toBe(true);
      expect(apiClient.get).toHaveBeenCalledTimes(3);
      preview.unmount();
      const remount = renderHook(({ seen }) => useArtifactThumbnail("a", "v1", seen), {
        initialProps: { seen: false },
        wrapper: wrap,
      });
      remount.rerender({ seen: true });
      await act(async () => vi.advanceTimersByTimeAsync(60000));
      expect(apiClient.get).toHaveBeenCalledTimes(3);
      remount.unmount();
    } finally {
      vi.clearAllTimers();
      vi.useRealTimers();
    }
  });

  it.each([false, undefined])(
    "does not retry unconfigured or older responses (%s)",
    async (retryable) => {
      vi.useFakeTimers();
      try {
        vi.mocked(apiClient.get).mockResolvedValue({
          version_id: "v1",
          state: "unavailable",
          image: null,
          retryable,
        });
        const preview = renderHook(() => useArtifactThumbnail("a", "v1", true), {
          wrapper: cachedWrapper(),
        });
        await act(async () => vi.advanceTimersByTimeAsync(60000));
        expect(preview.result.current.isSuccess).toBe(true);
        expect(apiClient.get).toHaveBeenCalledTimes(1);
        preview.unmount();
      } finally {
        vi.clearAllTimers();
        vi.useRealTimers();
      }
    },
  );

  it.each([401, 403, 404])("never retries refused thumbnail access (%s)", async (status) => {
    vi.useFakeTimers();
    try {
      vi.mocked(apiClient.get).mockRejectedValue(new ApiError(status, "Refused"));
      const preview = renderHook(() => useArtifactThumbnail("a", "v1", true), {
        wrapper: cachedWrapper(),
      });
      await act(async () => vi.advanceTimersByTimeAsync(60000));
      expect(preview.result.current.isError).toBe(true);
      expect(apiClient.get).toHaveBeenCalledTimes(1);
      preview.unmount();
    } finally {
      vi.clearAllTimers();
      vi.useRealTimers();
    }
  });
});
