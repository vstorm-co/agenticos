import { webcrypto } from "node:crypto";
import { IDBFactory } from "fake-indexeddb";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useMembers } from "./use-members";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { readThrough, wipeDeviceCache } from "@/lib/offline/device-cache";
import { permissionsOf } from "@/test-utils/role-catalog";
import { qk } from "@/lib/query-keys";
import { useAuthStore } from "@/stores";
import type { OrganizationMember, User } from "@/types";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function member(index: number): OrganizationMember {
  return {
    id: `m-${index}`,
    user_id: `u-${index}`,
    organization_id: "org-1",
    role: "member",
    is_app_admin: false,
    email: `person-${index}@example.com`,
    full_name: `Person ${index}`,
    avatar_url: null,
    avatar_color: null,
    joined_at: "2026-07-01T00:00:00Z",
    source: "manual",
  };
}

/** `skip` off the URL a call was made with, so a page can be identified. */
function skips() {
  return vi
    .mocked(apiClient.get)
    .mock.calls.map(([url]) => new URL(url, "http://x").searchParams.get("skip"));
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
});

/**
 * Every member, not the first page of them.
 *
 * The route defaults to fifty and caps at a hundred. The share dialog's picker
 * is the only way to name somebody since the email field was removed, and it
 * offers exactly what this hook returns - so a member on the second page could
 * not be shared with at all, and could not be found by typing either, because
 * the filter runs over what was fetched (#1335).
 */
describe("useMembers", () => {
  it("retains the target's recorded activity after a role change", async () => {
    const at = "2026-11-15T12:00:00Z";
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ ...member(0), last_action_at: at }],
      total: 1,
    });
    vi.mocked(apiClient.patch).mockResolvedValue({
      ...member(0),
      role: "viewer",
      last_action_at: null,
    });
    const { result } = renderHook(() => useMembers("org-1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    await act(async () => {
      await result.current.changeRole("u-0", "viewer");
    });
    await waitFor(() => expect(result.current.members[0]?.role).toBe("viewer"));
    expect(result.current.members[0]?.last_action_at).toBe(at);
  });

  it("reports whether removal succeeded and retains a refused member", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [member(0)], total: 1 });
    vi.mocked(apiClient.delete)
      .mockRejectedValueOnce(new Error("Refused"))
      .mockResolvedValueOnce(undefined);
    const { result } = renderHook(() => useMembers("org-1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    await act(async () => {
      expect(await result.current.removeMember("u-0")).toBe(false);
    });
    expect(result.current.members).toHaveLength(1);
    await act(async () => {
      expect(await result.current.removeMember("u-0")).toBe(true);
    });
    await waitFor(() => expect(result.current.members).toHaveLength(0));
  });

  it("transfers ownership, drops the caller's permissions and stales the admin's view", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [member(0)], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue(undefined);
    useAuthStore.setState({ user: { id: "u-me" } as User });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // The keys the permissions hook and the deployment admin's pages read under.
    const permissions = qk.organizations.permissions("org-1");
    const fallback = qk.organizations.permissions("current");
    const adminList = qk.admin.organizations({ limit: "50" });
    const adminDetail = qk.admin.organizationDetail("org-1");
    const formerOwner = qk.admin.userDetail("u-me");
    const newOwner = qk.admin.userDetail("u-0");
    const bystander = qk.admin.userDetail("u-1");
    for (const key of [
      permissions,
      fallback,
      adminList,
      adminDetail,
      formerOwner,
      newOwner,
      bystander,
    ]) {
      client.setQueryData(key, {});
    }
    const { result } = renderHook(() => useMembers("org-1"), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      expect(await result.current.transferOwnership("u-0")).toBe(true);
    });

    expect(apiClient.post).toHaveBeenCalledWith("/orgs/org-1/transfer-ownership", {
      new_owner_user_id: "u-0",
    });
    expect(client.getQueryData(permissions)).toBeUndefined();
    expect(client.getQueryData(fallback)).toBeUndefined();
    expect(client.getQueryState(adminList)?.isInvalidated).toBe(true);
    expect(client.getQueryState(adminDetail)?.isInvalidated).toBe(true);
    expect(client.getQueryState(formerOwner)?.isInvalidated).toBe(true);
    expect(client.getQueryState(newOwner)?.isInvalidated).toBe(true);
    expect(client.getQueryState(bystander)?.isInvalidated).toBe(false);
    expect(toast.success).toHaveBeenCalledWith("Ownership transferred");
  });

  it.for([
    { outcome: "success", error: null, keepOwner: false },
    { outcome: "network failure", error: new TypeError("Failed to fetch"), keepOwner: false },
    { outcome: "bad gateway", error: new ApiError(502, "Bad gateway"), keepOwner: false },
    { outcome: "gateway timeout", error: new ApiError(504, "Gateway timeout"), keepOwner: false },
    { outcome: "bad request", error: new ApiError(400, "Bad request"), keepOwner: true },
    { outcome: "forbidden", error: new ApiError(403, "Forbidden"), keepOwner: true },
  ])(
    "keeps Owner permissions only for a definitive refusal: $outcome",
    async ({ error, keepOwner }, { onTestFinished }) => {
      vi.stubGlobal("indexedDB", new IDBFactory());
      vi.stubGlobal("crypto", webcrypto);
      vi.stubGlobal("__AGENTICOS_SHELL__", {
        platform: "android",
        version: "0.1.0",
        window: "main",
        vibrancy: false,
      });
      useAuthStore.setState({ user: { id: "user-1" } as User });
      onTestFinished(() => {
        wipeDeviceCache();
        vi.unstubAllGlobals();
        useAuthStore.setState({ user: null });
      });
      const offline = () => Promise.reject(new TypeError("Failed to fetch"));
      const owner = permissionsOf("owner");
      await readThrough("permissions", async () => owner);
      await vi.waitFor(async () =>
        expect((await readThrough("permissions", offline)).role).toBe("owner"),
      );
      vi.mocked(apiClient.get).mockResolvedValue({ items: [member(0)], total: 1 });
      if (error) vi.mocked(apiClient.post).mockRejectedValueOnce(error);
      else vi.mocked(apiClient.post).mockResolvedValueOnce(undefined);
      const client = new QueryClient();
      const keys = ["org-1", "current"].map(qk.organizations.permissions);
      for (const key of keys) client.setQueryData(key, owner);
      const { result } = renderHook(() => useMembers("org-1"), {
        wrapper: ({ children }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      });
      await act(async () => {
        expect(await result.current.transferOwnership("u-0")).toBe(error === null);
      });
      for (const key of keys)
        expect(client.getQueryData(key)).toEqual(keepOwner ? owner : undefined);
      if (keepOwner) await expect(readThrough("permissions", offline)).resolves.toEqual(owner);
      else await expect(readThrough("permissions", offline)).rejects.toBeInstanceOf(TypeError);
    },
  );

  it("shows the server's reason when a transfer is refused", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [member(0)], total: 1 });
    const reason = "The new owner already owns as many organizations as this deployment allows";
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(400, reason, {
        error: { code: "BAD_REQUEST", message: reason, details: { limit: 1 } },
      }),
    );
    const { result } = renderHook(() => useMembers("org-1"), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      expect(await result.current.transferOwnership("u-0")).toBe(false);
    });

    expect(toast.error).toHaveBeenCalledWith(reason);
  });

  it("keeps asking until a page comes back short", async () => {
    const first = Array.from({ length: 100 }, (_, index) => member(index));
    const second = Array.from({ length: 10 }, (_, index) => member(100 + index));
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: first, total: 110 })
      .mockResolvedValueOnce({ items: second, total: 110 });

    const { result } = renderHook(() => useMembers("org-1"), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(skips()).toEqual(["0", "100"]);
    expect(result.current.members).toHaveLength(110);
    // The one the picker could not offer.
    expect(result.current.members.at(-1)?.email).toBe("person-109@example.com");
  });

  it("stops on a short first page rather than asking for a second", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [member(0)], total: 1 });

    const { result } = renderHook(() => useMembers("org-1"), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
  });

  it("ends on the short page rather than on the count the server claims", async () => {
    // A `total` that disagrees with what was served - a member removed between
    // two pages - would loop forever if the count decided when to stop.
    const full = Array.from({ length: 100 }, (_, index) => member(index));
    vi.mocked(apiClient.get)
      .mockResolvedValueOnce({ items: full, total: 500 })
      .mockResolvedValueOnce({ items: [], total: 500 });

    const { result } = renderHook(() => useMembers("org-1"), { wrapper });

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(apiClient.get).toHaveBeenCalledTimes(2);
    expect(result.current.members).toHaveLength(100);
    // Reported as the server states it, even where it disagrees: the count is
    // the server's claim and this hook does not correct it.
    expect(result.current.total).toBe(500);
  });

  it("asks for nothing without an organization", () => {
    renderHook(() => useMembers(""), { wrapper });

    expect(apiClient.get).not.toHaveBeenCalled();
  });
});

it("refreshes holder counts on assignment and removal while the catalog is still fresh", async () => {
  const client = new QueryClient();
  const key = qk.organizations.roleCatalog("org-1");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  vi.mocked(apiClient.get).mockResolvedValue({ items: [member(1)], total: 1 });
  vi.mocked(apiClient.patch).mockResolvedValue({
    ...member(1),
    role: "custom",
    custom_role_id: "auditor",
  });
  vi.mocked(apiClient.delete).mockResolvedValue(undefined);
  const { result } = renderHook(() => useMembers("org-1"), { wrapper });
  await waitFor(() => expect(result.current.members).toHaveLength(1));
  client.setQueryData(key, { roles: [{ holder_count: 0 }] });
  await act(async () => {
    await result.current.changeRole("u-1", "custom:auditor");
  });
  expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  client.setQueryData(key, { roles: [{ holder_count: 1 }] });
  await act(async () => {
    await result.current.removeMember("u-1");
  });
  expect(client.getQueryState(key)?.isInvalidated).toBe(true);
});
