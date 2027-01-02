import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ModelProfile } from "@/types/providers";
import { useProviderProfile, useSubscriptionProfile } from "./use-connected-profile";

const env = vi.hoisted(() => ({ profiles: [] as object[], create: vi.fn() }));
vi.mock("@/hooks", () => ({
  useModelProviders: () => ({
    profiles: env.profiles,
    createProfile: { mutateAsync: env.create, isPending: false },
  }),
}));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));

const profile = (extra: Partial<ModelProfile>) =>
  ({
    id: "p-1",
    label: "OpenAI · gpt",
    provider: "openai",
    model: "gpt",
    secret_id: "key-1",
    base_url: null,
    chat_capable: true,
    fallback_profile_ids: [],
    ...extra,
  }) as ModelProfile;

beforeEach(() => {
  env.profiles = [];
  env.create.mockReset().mockResolvedValue({ id: "new" });
});

describe("the profile for a model on a key", () => {
  const chosen = { provider: "openai", providerName: "OpenAI", model: "gpt", secretId: "key-1" };

  it("is the one the organization already has on that key", async () => {
    env.profiles = [profile({ id: "other", secret_id: "key-2" }), profile({})];
    const { result } = renderHook(() => useProviderProfile());
    expect((await result.current.profileFor(chosen)).id).toBe("p-1");
    expect(env.create).not.toHaveBeenCalled();
  });

  it("is a new one on another key, under a label nobody has taken", async () => {
    env.profiles = [
      profile({ secret_id: "key-2" }),
      profile({ secret_id: "key-3", label: "OpenAI · gpt (2)" }),
    ];
    const { result } = renderHook(() => useProviderProfile());
    await result.current.profileFor({ ...chosen, baseUrl: "https://models.example" });
    expect(env.create).toHaveBeenCalledExactlyOnceWith({
      provider: "openai",
      model: "gpt",
      secret_id: "key-1",
      label: "OpenAI · gpt (3)",
      base_url: "https://models.example",
    });
  });
});

it("creates nothing behind a form left while the account was being asked", async () => {
  let answer: (selected: { model: string }) => void = () => {};
  const selectModel = {
    isPending: false,
    mutateAsync: () => new Promise((resolve) => (answer = resolve)),
  } as unknown as Parameters<typeof useSubscriptionProfile>[0]["selectModel"];
  const { result, unmount } = renderHook(() =>
    useSubscriptionProfile({ selectModel, isCurrentScope: () => true }),
  );
  const asked = result.current.profileFor({ provider: "claude", account: "me", model: "opus" });
  unmount();
  answer({ model: "opus" });
  expect(await asked).toBeNull();
  expect(env.create).not.toHaveBeenCalled();
});
