import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useAdminUsers } from "./use-admin-users";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type { AdminUserListResponse } from "@/types";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("@/hooks/use-auth", () => ({ useReauthenticate: () => vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

describe("admin user loading", () => {
  it("starts pending, then accepts only the most recently requested page", async () => {
    let first: (value: AdminUserListResponse) => void = () => {};
    let second: (value: AdminUserListResponse) => void = () => {};
    vi.mocked(apiClient.get)
      .mockReturnValueOnce(
        new Promise<AdminUserListResponse>((resolve) => {
          first = resolve;
        }),
      )
      .mockReturnValueOnce(
        new Promise<AdminUserListResponse>((resolve) => {
          second = resolve;
        }),
      );
    const { result, unmount } = renderHook(() => useAdminUsers());
    expect(result.current.isLoading).toBe(true);
    let older: Promise<void>;
    let newer: Promise<void>;
    act(() => {
      older = result.current.fetchUsers({ search: "first" });
      newer = result.current.fetchUsers({ search: "second" });
    });
    await act(async () => {
      second({ items: [], total: 2 });
      await newer;
    });
    expect(result.current.total).toBe(2);
    expect(result.current.isLoading).toBe(false);
    await act(async () => {
      first({ items: [], total: 99 });
      await older;
    });
    expect(result.current.total).toBe(2);
    await waitFor(() => expect(result.current.error).toBeNull());
    unmount();
  });
});

describe("marking an address confirmed", () => {
  const ADA = {
    id: "u-1",
    email: "ada@example.com",
    full_name: null,
    is_active: true,
    is_app_admin: false,
    conversation_count: 0,
    email_verified_at: null,
    created_at: "2026-07-01T00:00:00Z",
  };

  async function loaded() {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ items: [ADA], total: 1 });
    const hook = renderHook(() => useAdminUsers());
    await act(() => hook.result.current.fetchUsers());
    return hook;
  }

  it("sends the choice and shows the row confirmed, then unconfirmed", async () => {
    vi.mocked(apiClient.put).mockResolvedValue(null);
    const { result } = await loaded();

    await act(() => result.current.setEmailConfirmation("u-1", true));
    expect(apiClient.put).toHaveBeenLastCalledWith("/admin/users/u-1/email-confirmation", {
      confirmed: true,
    });
    expect(result.current.users[0]?.email_verified_at).toEqual(expect.any(String));
    expect(toast.success).toHaveBeenLastCalledWith("Address marked confirmed");

    await act(() => result.current.setEmailConfirmation("u-1", false));
    expect(apiClient.put).toHaveBeenLastCalledWith("/admin/users/u-1/email-confirmation", {
      confirmed: false,
    });
    expect(result.current.users[0]?.email_verified_at).toBeNull();
    expect(toast.success).toHaveBeenLastCalledWith("Address marked unconfirmed");
  });

  it("shows the refusal and leaves the row as it was", async () => {
    const { result } = await loaded();
    vi.mocked(apiClient.put).mockRejectedValueOnce(
      new ApiError(403, "Application administrators only", {
        error: { code: "AUTHORIZATION_ERROR", message: "Application administrators only" },
      }),
    );
    await act(() => result.current.setEmailConfirmation("u-1", true));
    expect(toast.error).toHaveBeenLastCalledWith("Application administrators only");

    vi.mocked(apiClient.put).mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await act(() => result.current.setEmailConfirmation("u-1", true));
    expect(toast.error).toHaveBeenLastCalledWith("Failed to update user");
    expect(result.current.users[0]?.email_verified_at).toBeNull();
  });
});
