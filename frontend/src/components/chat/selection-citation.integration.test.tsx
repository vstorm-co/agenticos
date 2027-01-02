import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "@/../messages/en.json";

import { useChat } from "@/hooks/use-chat";
import { qk } from "@/lib/query-keys";
import {
  useAgentSelectionStore,
  useAuthStore,
  useChatStore,
  useConversationStore,
  useOrgStore,
} from "@/stores";
import { MessageItem } from "./message-item";
import { MarkdownContent as RealMarkdown } from "./markdown-content.impl";
import type { MarkdownContentProps } from "./markdown-content";
import type { ChatMessage } from "@/types";

vi.mock("./markdown-content", () => ({
  MarkdownContent: (props: MarkdownContentProps) => <RealMarkdown {...props} />,
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks", () => ({ useAgents: () => ({ agents: [] }), useMcpToolServers: () => [] }));
vi.mock("@/hooks/use-presence", () => ({ usePresence: () => null }));
vi.mock("@/components/rooms/message-keeps", () => ({
  MessageKeeps: () => null,
  MessageWords: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/hooks/use-moderation", () => ({
  useBlockedIds: () => new Set<string>(),
  useReportMessage: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

const { sent, socket } = vi.hoisted(() => ({
  sent: vi.fn(),
  socket: {
    onMessage: null as ((event: MessageEvent) => void) | null,
    onMessageBatch: null as ((events: readonly MessageEvent[]) => void) | null,
    onClose: null as (() => void) | null,
    onOpen: null as (() => void) | null,
    isConnected: true,
  },
}));

vi.mock("@/hooks/use-websocket", () => ({
  useWebSocket: (options: {
    onMessage?: (event: MessageEvent) => void;
    onMessageBatch?: (events: readonly MessageEvent[]) => void;
    onClose?: () => void;
    onOpen?: () => void;
  }) => {
    socket.onMessage = options.onMessage ?? null;
    socket.onMessageBatch = options.onMessageBatch ?? null;
    socket.onClose = options.onClose ?? null;
    socket.onOpen = options.onOpen ?? null;
    return {
      isConnected: socket.isConnected,
      connect: vi.fn(),
      disconnect: vi.fn(),
      reopen: vi.fn(),
      sendMessage: sent,
    };
  },
}));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ApiError: (await importOriginal<typeof import("@/lib/api-client")>()).ApiError,
  apiClient: { post: vi.fn(), get: vi.fn() },
}));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(qk.organizations.list(), []);
  client.setQueryData(qk.organizations.permissions("current"), {
    organization_id: "org-1",
    role: "member",
    is_app_admin: false,
    permissions: [],
  });
  return (
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </NextIntlClientProvider>
  );
}

const answer: ChatMessage = {
  id: "m-2",
  role: "assistant",
  content: "Refunds run thirty days [1].",
  timestamp: new Date("2026-07-31T12:00:00Z"),
  conversationId: "c-1",
  toolCalls: [
    {
      id: "tc-1",
      name: "search_documents",
      args: {},
      status: "completed",
      result: "[1] Source: handbook.pdf (score: 0.8)\nRefunds.",
    },
  ],
};

function selectAcrossCitation() {
  const body = document.querySelector("[data-message-text]");
  expect(body).not.toBeNull();
  const walker = document.createTreeWalker(body!, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  let node: Node | null = walker.nextNode();
  while (node) {
    nodes.push(node as Text);
    node = walker.nextNode();
  }
  const start = nodes.find((text) => text.textContent?.includes("thirty"));
  const cite = nodes.find((text) => text.textContent === "1");
  expect(start).toBeDefined();
  expect(cite).toBeDefined();
  const range = document.createRange();
  range.setStart(start!, start!.textContent!.indexOf("thirty"));
  range.setEnd(cite!, 1);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  fireEvent(document, new Event("selectionchange"));
  fireEvent.pointerUp(body!);
  return window.getSelection()!.toString();
}

describe("replying to a passage that crosses a citation", () => {
  beforeEach(() => {
    sent.mockReset();
    sent.mockReturnValue(true);
    useChatStore.setState({ messages: [], isStreaming: false, replyTo: null });
    useAuthStore.setState({
      user: { id: "u-1", email: "k@example.com" } as never,
      accessToken: "t-1",
    });
    useOrgStore.setState({ activeOrgId: null });
    useConversationStore.getState().reset();
    useAgentSelectionStore.setState({ selectedAgentId: "agent-1" });
    Range.prototype.getBoundingClientRect = () =>
      ({
        x: 8,
        y: 8,
        top: 8,
        left: 8,
        bottom: 24,
        right: 80,
        width: 72,
        height: 16,
        toJSON() {
          return {};
        },
      }) as DOMRect;
  });

  it("quotes the rendered citation and sends that passage", async () => {
    render(<MessageItem message={answer} />, { wrapper });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "1" })).toBeInTheDocument();
    });

    const selected = selectAcrossCitation();
    expect(selected.replace(/\s+/g, " ")).toContain("thirty days");
    expect(selected).toContain("1");
    expect(selected).not.toContain("[1]");

    await userEvent.click(screen.getByRole("button", { name: "Reply to selected text" }));
    const quote = useChatStore.getState().replyTo;
    expect(quote).toMatchObject({ messageId: "m-2", passage: true });
    expect(quote?.excerpt.replace(/\s+/g, " ")).toContain("1");
    expect(quote?.excerpt).not.toContain("[1]");

    const { result } = renderHook(() => useChat({ conversationId: "c-1" }), { wrapper });
    act(() => result.current.sendMessage("Change the refund window"));

    expect(sent).toHaveBeenCalled();
    expect(sent.mock.calls[0]![0]).toMatchObject({
      message: "Change the refund window",
      reply_to: "m-2",
      quoted_excerpt: quote?.excerpt,
    });
  });
});
