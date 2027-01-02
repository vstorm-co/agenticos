import { QueryClient } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";
import { apiClient } from "./api-client";
import { qk } from "./query-keys";
import {
  previewMemberStart,
  firstChat,
  prepareStarter,
  readOnboarding,
  refreshStartAfterTurn,
  shouldOfferStart,
  saveOnboarding,
} from "./onboarding-api";
vi.mock("./api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } }));
const id = "00000000-0000-4000-8000-000000000001";
const state = {
  organization_id: id,
  organization_name: "Demo",
  goal: null,
  dismissed: false,
  setup_agent: null,
  can_prepare: false,
  can_configure_model: false,
  support_email: null,
  agents: [],
  latest_conversation_id: null,
  latest_completed_at: null,
  has_result: false,
};
beforeEach(() => vi.clearAllMocks());
it("validates reads and never accepts a malformed readiness response", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(state);
  expect(await readOnboarding()).toEqual({
    ...state,
    has_activity: false,
    completed: false,
    snoozed_until: null,
  });
  vi.mocked(apiClient.get).mockResolvedValue({ has_result: true });
  await expect(readOnboarding()).rejects.toThrow();
});
it("saves preferences and validates the returned state", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue({ ...state, goal: "meeting" });
  expect((await saveOnboarding({ goal: "meeting" })).goal).toBe("meeting");
  expect(apiClient.patch).toHaveBeenCalledWith("/me/onboarding", { goal: "meeting" });
});
it("prepares only the explicitly selected model", async () => {
  vi.mocked(apiClient.post).mockResolvedValue({ id, name: "Starter" });
  expect(await prepareStarter(id)).toEqual({ id, name: "Starter" });
  expect(apiClient.post).toHaveBeenCalledWith("/me/onboarding/starter", { model_profile_id: id });
});
it("opens the first chat on AgenticOS unless an agent is named", () => {
  const starter = new URL(firstChat(), "https://example.com");
  expect(starter.searchParams.get("answerer")).toBe("agenticos");
  expect(starter.searchParams.has("with")).toBe(false);
  expect(starter.searchParams.get("new")).toBeTruthy();
  const chosen = new URL(firstChat(id), "https://example.com");
  expect(chosen.searchParams.get("with")).toBe(id);
  expect(chosen.searchParams.has("answerer")).toBe(false);
  expect(chosen.searchParams.has("example")).toBe(false);
});

it("opens the first chat over plain HTTP, where the browser has no randomUUID", () => {
  // A deployment on a LAN address is not a secure context, and the button
  // threw there instead of opening the chat.
  vi.stubGlobal("crypto", { getRandomValues: crypto.getRandomValues.bind(crypto) });
  try {
    const chat = new URL(firstChat(), "http://pc:3020");
    expect(chat.searchParams.get("new")).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    );
  } finally {
    vi.unstubAllGlobals();
  }
});

it("validates a read-only teammate preview", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ has_common_agent: false });
  expect(await previewMemberStart(id)).toEqual({ has_common_agent: false });
  expect(apiClient.get).toHaveBeenCalledWith(`/me/onboarding/members/${id}`);
});

it.each(["activity", "agent", "dismissed", "completed", "walkthrough"])(
  "does not offer repeated onboarding for %s",
  (reason) => {
    const data = {
      dismissed: false,
      completed: false,
      has_result: false,
      has_activity: false,
      agents: new Array<{ id: string; name: string }>(),
    };
    expect(shouldOfferStart(data)).toBe(true);
    if (reason === "activity") data.has_activity = true;
    if (reason === "agent") data.agents = [{ id, name: "Existing agent" }];
    if (reason === "dismissed") data.dismissed = true;
    if (reason === "completed") data.has_result = true;
    if (reason === "walkthrough") data.completed = true;
    expect(shouldOfferStart(data)).toBe(false);
  },
);

it("accepts a setup-only starter without adding it to runnable agents", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ ...state, setup_agent: { id, name: "AgenticOS" } });
  const result = await readOnboarding();
  expect(result.setup_agent).toEqual({ id, name: "AgenticOS" });
  expect(result.agents).toEqual([]);
  expect(result.can_prepare).toBe(false);
});
it("keeps older readiness responses compatible when they omit the setup candidate", async () => {
  vi.mocked(apiClient.get).mockResolvedValue({ ...state, setup_agent: undefined });
  expect((await readOnboarding()).setup_agent).toBeNull();
});
it.each([
  { has_result: false, refreshes: true },
  { has_result: true, refreshes: false },
])("reads the start again after a turn only before a first result: %o", (data) => {
  const client = new QueryClient();
  const key = qk.onboarding.state("u", "org");
  client.setQueryData(key, { ...state, has_result: data.has_result });
  refreshStartAfterTurn(client);
  expect(client.getQueryState(key)?.isInvalidated).toBe(data.refreshes);
});
