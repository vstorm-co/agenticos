import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { ChatMessage } from "@/types/chat";
import type { ModelProfile } from "@/types/providers";

import { START_PAUSE_MS, useChatModelConnected, useWaitingCommandState } from "./waiting-command";

const env = vi.hoisted(() => ({
  data: { can_prepare: true, agents: [] as unknown[] } as {
    can_prepare: boolean;
    agents: unknown[];
  },
  prepare: vi.fn(),
  update: vi.fn(),
  profiles: [] as unknown[],
}));
vi.mock("@/hooks/use-start", () => ({
  useStart: () => ({ data: env.data, prepare: { mutateAsync: env.prepare } }),
}));
vi.mock("@/hooks/use-saved-chat-controls", () => ({
  useSavedChatControls: () => ({ update: env.update }),
}));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProviders: () => ({ profiles: env.profiles }),
}));

const ask = (over: Partial<ChatMessage> = {}): ChatMessage => ({
  id: "u1",
  role: "user",
  content: "Write the job ad",
  timestamp: new Date(0),
  fileIds: ["f1"],
  sender: { user_id: "me" } as ChatMessage["sender"],
  ...over,
});
const kept = (id = "a1"): ChatMessage => ({
  id,
  role: "assistant",
  content: "I have your request",
  timestamp: new Date(0),
  parts: [{ id: "p", type: "model_setup", setupAgentId: "starter" } as never],
});
const answer: ChatMessage = {
  id: "a2",
  role: "assistant",
  content: "Here it is",
  timestamp: new Date(0),
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  env.data = { can_prepare: true, agents: [] };
  env.prepare.mockResolvedValue({});
});
afterEach(() => vi.useRealTimers());

it("sends the kept command once, as the same message, after what was connected could be read", () => {
  const send = vi.fn();
  const { result } = renderHook(() => useWaitingCommandState([ask(), kept()], "me", send));
  expect(result.current).toMatchObject({ messageId: "a1", text: "Write the job ad" });

  act(() => result.current.start("ChatGPT"));
  expect(result.current.starting).toBe("ChatGPT");
  expect(send).not.toHaveBeenCalled();
  act(() => vi.advanceTimersByTime(START_PAUSE_MS * 3));
  expect(send).toHaveBeenCalledExactlyOnceWith(
    "Write the job ad",
    ["f1"],
    undefined,
    undefined,
    "u1",
  );
});

it("names no message to replace while the server has not given it an id", () => {
  const send = vi.fn();
  const messages = [ask({ isTemporaryId: true }), kept()];
  const { result } = renderHook(() => useWaitingCommandState(messages, "me", send));
  act(() => result.current.start("ChatGPT"));
  act(() => vi.advanceTimersByTime(START_PAUSE_MS));
  expect(send.mock.calls[0]?.[4]).toBeUndefined();
});

it("never sends a colleague's command in the reader's name", () => {
  const send = vi.fn();
  const theirs = ask({ sender: { user_id: "other" } as ChatMessage["sender"] });
  const { result } = renderHook(() => useWaitingCommandState([theirs, kept()], "me", send));
  expect(result.current.messageId).toBeNull();
  act(() => result.current.start("ChatGPT"));
  act(() => vi.advanceTimersByTime(START_PAUSE_MS));
  expect(send).not.toHaveBeenCalled();
});

it("does not reach past a colleague's command for an older one of the reader's", () => {
  const send = vi.fn();
  const theirs = ask({ id: "u2", sender: { user_id: "other" } as ChatMessage["sender"] });
  const { result } = renderHook(() =>
    useWaitingCommandState([ask(), answer, theirs, kept()], "me", send),
  );
  expect(result.current.messageId).toBeNull();
});

it("sends nothing when the conversation moved on before the pause ended", () => {
  const send = vi.fn();
  const { result, rerender } = renderHook(
    ({ messages }: { messages: ChatMessage[] }) => useWaitingCommandState(messages, "me", send),
    { initialProps: { messages: [ask(), kept()] } },
  );
  act(() => result.current.start("ChatGPT"));
  rerender({ messages: [ask(), kept(), answer] });
  act(() => vi.advanceTimersByTime(START_PAUSE_MS));
  expect(send).not.toHaveBeenCalled();
});

it("marks only the reply an answer followed as started", () => {
  const { result } = renderHook(() =>
    useWaitingCommandState(
      [ask(), kept("k1"), ask({ id: "u2" }), kept("k2"), answer],
      "me",
      vi.fn(),
    ),
  );
  expect([...result.current.startedIds]).toEqual(["k2"]);
  expect(result.current.messageId).toBeNull();
});

const profile = (over: object = {}) =>
  ({
    id: "p1",
    provider: "ollama",
    model: "qwen3:32b",
    kind: "chat",
    is_enabled: true,
    secret_id: null,
    fallback_profile_ids: [],
    ...over,
  }) as unknown as ModelProfile;

it("publishes AgenticOS on a model everyone may use, and runs this chat on it", async () => {
  const { result } = renderHook(() => useChatModelConnected());
  await act(() => result.current(profile()));
  expect(env.prepare).toHaveBeenCalledWith("p1");
  expect(env.update).toHaveBeenCalledWith({ modelProfileId: "p1" });
});

it("keeps somebody's own subscription to their chats", async () => {
  const { result } = renderHook(() => useChatModelConnected());
  await act(() => result.current(profile({ provider: "subscription_accounts", signs_in: true })));
  expect(env.prepare).not.toHaveBeenCalled();
  expect(env.update).toHaveBeenCalledWith({ modelProfileId: "p1" });
});

it("still answers here when sharing the model is refused or not allowed", async () => {
  env.prepare.mockRejectedValue(new Error("refused"));
  const { result, rerender } = renderHook(() => useChatModelConnected());
  await act(() => result.current(profile()));
  expect(env.update).toHaveBeenCalledTimes(1);
  env.data = { can_prepare: false, agents: [] };
  rerender();
  await act(() => result.current(profile()));
  expect(env.prepare).toHaveBeenCalledTimes(1);
  expect(env.update).toHaveBeenCalledTimes(2);
});
