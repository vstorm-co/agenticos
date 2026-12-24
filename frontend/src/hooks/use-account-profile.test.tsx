import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const upload = vi.hoisted(() => vi.fn());
const patch = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api-client", () => ({ apiClient: { patch, upload } }));

import {
  useSaveAgentContext,
  useSaveCalendarPresence,
  useSaveProactiveOptOut,
  useUploadAccountAvatar,
} from "./use-account-profile";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";

beforeEach(() => {
  patch.mockReset();
  upload.mockReset();
  useAuthStore.setState({ user: { id: "u-1", job_title: null } as User });
});

describe("useSaveAgentContext", () => {
  it("saves on the account and keeps the session's copy in step with the answer", async () => {
    const saved = { id: "u-1", job_title: "Sales" } as User;
    patch.mockResolvedValue(saved);
    const { result } = renderHook(() => useSaveAgentContext());

    await expect(result.current({ job_title: "Sales" })).resolves.toBe(saved);

    expect(patch).toHaveBeenCalledWith("/users/me", { job_title: "Sales" });
    expect(useAuthStore.getState().user?.job_title).toBe("Sales");
  });

  it("leaves the session's copy alone when the save is refused", async () => {
    patch.mockRejectedValue(new Error("nope"));
    const { result } = renderHook(() => useSaveAgentContext());

    await expect(result.current({ job_title: "Sales" })).rejects.toThrow("nope");
    expect(useAuthStore.getState().user?.job_title).toBeNull();
  });
});

it("does not give a different account a previous calendar preference", async () => {
  const client = new QueryClient();
  const saved = { id: "u-1", calendar_presence: true };
  patch.mockResolvedValue(saved);
  const { result } = renderHook(() => useSaveCalendarPresence(), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  const pending = result.current(true);
  const other = { id: "u-2", calendar_presence: false } as User;
  useAuthStore.setState({ user: other });
  await expect(pending).resolves.toBe(saved);
  expect(useAuthStore.getState().user).toBe(other);
});

describe("useSaveProactiveOptOut", () => {
  it("leaves the person out of the nightly look, and the session knows it", async () => {
    const saved = { id: "u-1", job_title: null, proactive_opt_out: true } as User;
    patch.mockResolvedValue(saved);
    const { result } = renderHook(() => useSaveProactiveOptOut());

    await expect(result.current(true)).resolves.toBe(saved);

    expect(patch).toHaveBeenCalledWith("/users/me", { proactive_opt_out: true });
    expect(useAuthStore.getState().user?.proactive_opt_out).toBe(true);
  });
});

it("updates the account portrait and refreshes its image only after an accepted upload", async () => {
  const saved: User = {
    id: "u-1",
    email: "member@example.com",
    email_verified: false,
    is_active: true,
    created_at: "2026-01-01T00:00:00Z",
    avatar_url: "avatars/u-1.png",
  };
  upload.mockResolvedValue(saved);
  const version = useAuthStore.getState().avatarVersion;
  const file = new File(["image"], "photo.png", { type: "image/png" });
  const { result } = renderHook(() => useUploadAccountAvatar());
  await result.current(file);
  expect(upload).toHaveBeenCalledWith("/users/me/avatar", file);
  expect(useAuthStore.getState().user).toEqual(saved);
  expect(useAuthStore.getState().avatarVersion).toBe(version + 1);
  upload.mockRejectedValueOnce(new Error("upload refused"));
  await expect(result.current(file)).rejects.toThrow("upload refused");
  expect(useAuthStore.getState().avatarVersion).toBe(version + 1);
});
