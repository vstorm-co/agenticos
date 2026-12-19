import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { useChatControlsStore } from "@/stores/chat-controls-store";
import { locksAskAll, useChatModelOverride, useSavedChatControls } from "./use-saved-chat-controls";
const state = vi.hoisted(() => ({
  user: "alice",
  org: "org-a" as string | null,
  hideModels: true,
}));
vi.mock("./use-organizations", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./use-organizations")>()),
  useOrganizationList: () => ({
    data: [
      {
        id: "org-a",
        is_default: true,
        member_setup: { hide_models: state.hideModels, default_model_profile_id: "approved" },
      },
      { id: "org-b" },
    ],
  }),
}));
vi.mock("@/stores/auth-store", () => ({
  useAuthStore: (select: (s: { user: { id: string } }) => unknown) =>
    select({ user: { id: state.user } }),
}));
vi.mock("@/stores/org-store", () => ({
  useOrgStore: (select: (s: { activeOrgId: string | null }) => unknown) =>
    select({ activeOrgId: state.org }),
}));
beforeEach(() => {
  state.user = "alice";
  state.org = "org-a";
  state.hideModels = true;
  useChatControlsStore.setState({ byScope: {} });
});
it("restores model and approval preferences across mounts", () => {
  const first = renderHook(() => useSavedChatControls(true));
  act(() => first.result.current.update({ modelProfileId: "profile", approvalMode: "ask_all" }));
  first.unmount();
  const second = renderHook(() => useSavedChatControls(true));
  expect(second.result.current.modelProfileId).toBe("profile");
  expect(second.result.current.approvalMode).toBe("ask_all");
});
it("isolates preferences between accounts and organizations", () => {
  const hook = renderHook(() => useSavedChatControls(true));
  act(() =>
    hook.result.current.update({ browser: true, computer: true, modelProfileId: "secret-profile" }),
  );
  state.org = "org-b";
  hook.rerender();
  expect(hook.result.current.modelProfileId).toBeNull();
  expect(hook.result.current.browser).toBe(false);
  state.org = "org-a";
  state.user = "bob";
  hook.rerender();
  expect(hook.result.current.computer).toBe(false);
  state.user = "alice";
  hook.rerender();
  expect(hook.result.current.modelProfileId).toBe("secret-profile");
});
it("keeps other preferences without expanding older optional consent", async () => {
  localStorage.setItem(
    "chat-controls",
    JSON.stringify({
      version: 0,
      state: {
        byScope: { "alice:org-a": { modelProfileId: "profile", approvalMode: "approve_all" } },
      },
    }),
  );
  await useChatControlsStore.persist.rehydrate();
  const hook = renderHook(() => useSavedChatControls(true));
  expect(hook.result.current.approvalMode).toBe("follow_agent");
  expect(hook.result.current.modelProfileId).toBe("profile");
});

it("never restores approve-all past the current permission or organization ceiling", () => {
  const hook = renderHook(({ mayWaive }: { mayWaive: boolean }) => useSavedChatControls(mayWaive), {
    initialProps: { mayWaive: true },
  });
  act(() => hook.result.current.update({ approvalMode: "approve_everything" }));
  expect(hook.result.current.approvalMode).toBe("approve_everything");
  hook.rerender({ mayWaive: false });
  expect(hook.result.current.approvalMode).toBe("follow_agent");
});

const starter = { is_starter: true, setup_required: true };
const approved = { id: "approved", fallback_profile_ids: [] };

it("uses the organization's default for an eligible starter, including the fallback organization", () => {
  const { result, rerender } = renderHook(() =>
    useChatModelOverride(starter, false, "saved", [approved]),
  );
  expect(result.current).toBe("approved");
  state.org = null;
  rerender();
  expect(result.current).toBe("approved");
  state.org = "org-b";
  rerender();
  expect(result.current).toBe("saved");
  state.org = "org-a";
  state.hideModels = false;
  rerender();
  expect(result.current).toBe("saved");
});

it("keeps the published model for members and allows override for managers", () => {
  const published = { profile_id: "published", provider: "openai", model: "test", label: "Test" };
  const { result, rerender } = renderHook(
    ({ allowed }) =>
      useChatModelOverride({ ...starter, published_model: published }, allowed, "saved", [
        approved,
      ]),
    { initialProps: { allowed: false } },
  );
  expect(result.current).toBeNull();
  rerender({ allowed: true });
  expect(result.current).toBe("saved");
});

it("retains the saved profile if the configured model is absent or unusable", () => {
  const { result, rerender } = renderHook(
    ({ profiles }) => useChatModelOverride(starter, false, "saved", profiles),
    { initialProps: { profiles: [{ ...approved, signs_in: true }] } },
  );
  expect(result.current).toBe("saved");
  rerender({ profiles: [] });
  expect(result.current).toBe("saved");
});

it("does not apply the default to an unselected agent or a starter outside setup", () => {
  expect(
    renderHook(() => useChatModelOverride(undefined, false, "saved", [approved])).result.current,
  ).toBe("saved");
  expect(
    renderHook(() =>
      useChatModelOverride({ is_starter: true, setup_required: false }, false, "saved", [approved]),
    ).result.current,
  ).toBe("saved");
});

it("keeps a saved ask-all for the agents it is open on", () => {
  const hook = renderHook(({ locked }) => useSavedChatControls(true, locked), {
    initialProps: { locked: false },
  });
  act(() => hook.result.current.update({ approvalMode: "ask_all" }));
  hook.rerender({ locked: true });
  expect(hook.result.current.approvalMode).toBe("follow_agent");
  hook.rerender({ locked: false });
  expect(hook.result.current.approvalMode).toBe("ask_all");
});

it.each([
  [{ hides_tool_calls: true, can_view_configuration: false }, true],
  [{ hides_tool_calls: true }, true],
  [{ hides_tool_calls: true, can_view_configuration: true }, false],
  [{ hides_tool_calls: false, can_view_configuration: false }, false],
  [{}, false],
  [undefined, false],
])("locks ask-all for %o: %s", (agent, locked) => {
  expect(locksAskAll(agent)).toBe(locked);
});
