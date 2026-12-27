import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { Onboarding } from "@/lib/onboarding-api";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import type { ModelProfile } from "@/types/providers";
import { useFinishSetup } from "./use-finish-setup";

const env = vi.hoisted(() => ({
  signup: "open",
  profiles: [] as object[],
  access: { loaded: true, withheld: false },
  save: vi.fn(),
  saveScope: vi.fn(),
  prepare: vi.fn(),
  update: vi.fn(),
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<object>()),
  apiClient: { patch: vi.fn() },
}));
vi.mock("@/hooks/use-deployment-settings", () => ({
  useDeploymentSettings: () => ({ settings: { signup_mode: env.signup } }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProfiles: () => ({ profiles: env.profiles, ...env.access }),
}));
vi.mock("@/hooks/use-saved-chat-controls", () => ({
  useSavedChatControls: () => ({ update: env.update }),
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({
    save: { mutateAsync: env.save },
    saveScope: { mutateAsync: env.saveScope },
    prepare: { mutateAsync: env.prepare },
  }),
}));

const scope = (name: string, completed = false) => ({ scope: name, applicable: true, completed });
const data = (extra: object = {}) =>
  ({
    completed: false,
    can_prepare: true,
    agents: [],
    setup_agent: null,
    scopes: [scope("deployment"), scope("organization")],
    ...extra,
  }) as unknown as Onboarding;
const shared = {
  id: "shared",
  label: "GPT",
  chat_capable: true,
  fallback_profile_ids: [],
} as unknown as ModelProfile;
const own = { ...shared, id: "own", signs_in: true } as ModelProfile;

beforeEach(() => {
  vi.clearAllMocks();
  env.signup = "open";
  env.profiles = [shared];
  env.access = { loaded: true, withheld: false };
  env.prepare.mockResolvedValue({ agent: { id: "agenticos" } });
  useAuthStore.setState({ user: { id: "owner", is_app_admin: true } as User });
});

it("closes an open sign-up, records every stage and publishes AgenticOS on the model", async () => {
  const { result } = renderHook(() => useFinishSetup(data()));
  await act(async () => {
    expect(await result.current.finish(shared)).toEqual({ closedSignup: true });
  });
  expect(apiClient.patch).toHaveBeenCalledExactlyOnceWith("/admin/settings", {
    signup_mode: "invite_only",
  });
  expect(env.saveScope.mock.calls.map(([call]) => call.scope)).toEqual([
    "deployment",
    "organization",
  ]);
  expect(env.save).toHaveBeenCalledWith({ completed: true });
  expect(env.prepare).toHaveBeenCalledExactlyOnceWith("shared");
});

it("leaves a sign-up somebody already decided, and a finished stage, alone", async () => {
  env.signup = "closed";
  const { result } = renderHook(() =>
    useFinishSetup(data({ scopes: [scope("deployment"), scope("organization", true)] })),
  );
  await act(async () => {
    expect((await result.current.finish(null)).closedSignup).toBe(false);
  });
  expect(apiClient.patch).not.toHaveBeenCalled();
  expect(env.saveScope).toHaveBeenCalledTimes(1);
});

it("never publishes the organization's agent on one person's subscription", async () => {
  env.profiles = [own];
  const { result } = renderHook(() =>
    useFinishSetup(data({ setup_agent: { id: "draft", name: "AgenticOS" } })),
  );
  await act(async () => {
    await result.current.finish(own);
  });
  expect(env.prepare).not.toHaveBeenCalled();
  expect(env.update).toHaveBeenCalledWith({ modelProfileId: "own" });
});

it("finishes once however often it is asked, and may be tried again after a failure", async () => {
  env.save.mockRejectedValueOnce(new Error("offline"));
  const { result } = renderHook(() => useFinishSetup(data()));
  await act(async () => {
    await expect(result.current.finish(shared)).rejects.toThrow("offline");
  });
  await act(async () => {
    await Promise.all([result.current.finish(shared), result.current.finish(shared)]);
  });
  expect(env.save).toHaveBeenCalledTimes(2);
  expect(env.prepare).toHaveBeenCalledOnce();
});

it("waits for the models, but not for ones this person may not read", async () => {
  env.profiles = [];
  env.access = { loaded: false, withheld: false };
  const { result, rerender } = renderHook(() => useFinishSetup(data({ can_prepare: false })));
  expect(result.current.ready).toBe(false);
  env.access = { loaded: false, withheld: true };
  rerender();
  expect(result.current.ready).toBe(true);
  await act(async () => {
    await result.current.finish(null);
  });
  expect(env.save).toHaveBeenCalledWith({ completed: true });
  expect(env.prepare).not.toHaveBeenCalled();
});

it("publishes nothing where the organization already has an agent", async () => {
  const { result } = renderHook(() => useFinishSetup(data({ agents: [{ id: "offers" }] })));
  await act(async () => {
    expect(await result.current.finish(shared)).toEqual({ closedSignup: true });
  });
  expect(env.update).toHaveBeenCalledWith({ modelProfileId: "shared" });
  expect(env.prepare).not.toHaveBeenCalled();
});
