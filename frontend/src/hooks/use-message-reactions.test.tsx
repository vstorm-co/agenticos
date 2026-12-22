import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChatScope } from "@/stores/chat-scope";
import { useChatStore } from "@/stores";
import type { ChatMessage } from "@/types";

import { useToggleReaction } from "./use-message-reactions";

const api = vi.hoisted(() => ({ addReaction: vi.fn(), removeReaction: vi.fn() }));
vi.mock("@/lib/message-reactions-api", () => api);
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));

const message: ChatMessage = {
  id: "m1",
  role: "assistant",
  content: "Done",
  timestamp: new Date(),
  conversationId: "c1",
  reactions: [{ emoji: "👍", count: 1, mine: true, people: ["Ada"] }],
};

afterEach(() => {
  vi.clearAllMocks();
  useChatStore.setState({ messages: [] });
});

describe("a reaction toggled in a chat scope", () => {
  it("is read from the scope's messages, so clicking one's own removes it", async () => {
    api.removeReaction.mockResolvedValue([]);
    let scoped: ReturnType<typeof useChatStore.useApi> | null = null;
    const wrapper = ({ children }: { children: ReactNode }) => (
      <ChatScope agentId="architect">{children}</ChatScope>
    );
    const { result } = renderHook(
      () => {
        scoped = useChatStore.useApi();
        return useToggleReaction(message);
      },
      { wrapper },
    );
    act(() => scoped!.getState().addMessage(message));

    act(() => result.current!("👍"));

    await waitFor(() => expect(api.removeReaction).toHaveBeenCalledWith("c1", "m1", "👍"));
    expect(api.addReaction).not.toHaveBeenCalled();
    expect(useChatStore.getState().messages).toEqual([]);
  });
});
