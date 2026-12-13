import type { ReactNode } from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ChatPage from "./page";
import { useAgenticOSAskStore } from "@/stores/agenticos-ask-store";
import { useConversationStore } from "@/stores/conversation-store";
import { useAgentSelectionStore } from "@/stores/agent-selection-store";

const state = vi.hoisted(() => ({
  params: new URLSearchParams(),
  items: [] as import("@/lib/suggestions-api").Suggestion[],
  loading: false,
  error: null as Error | null,
  enabled: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useSearchParams: () => state.params }));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: (enabled: boolean) => {
    state.enabled(enabled);
    return { suggestions: state.items, isLoading: state.loading, error: state.error };
  },
}));
vi.mock("@/components/chat", () => ({
  ConversationSidebar: () => <aside>Chats</aside>,
  ChatContainer: ({ composerDraft }: { composerDraft?: { text: string; consume: () => void } }) => (
    <div>
      <output>{composerDraft?.text ?? "No draft"}</output>
      {composerDraft && <button onClick={composerDraft.consume}>Consume draft</button>}
    </div>
  ),
}));
vi.mock("@/components/chat/phone-chat-bar", () => ({
  PhoneChatBar: () => null,
  PhoneChatBarProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/hooks", () => ({ useMcpOAuthOutcome: () => undefined }));
vi.mock("@/hooks/use-chat-with", () => ({ useChatWith: () => undefined }));
vi.mock("@/hooks/use-model-picker-prefetch", () => ({ useModelPickerPrefetch: () => undefined }));

it("uses the full-bleed content layout without compensating margins", () => {
  const { container } = render(<ChatPage />);
  const page = container.firstElementChild;
  expect(page).toHaveClass("flex", "min-h-0", "flex-1");
  expect(page).not.toHaveClass("-mt-(--page-inset-top)", "-mx-3", "sm:-mx-6");
});

it("reserves the phone toolbar space for both initial content and sent-turn scrolling", () => {
  const { container } = render(<ChatPage />);
  expect(container.firstElementChild?.lastElementChild).toHaveClass(
    "max-md:[&_[data-chat-scroller]]:scroll-pt-20",
    "max-md:[&_[data-transcript]]:pt-20",
  );
});

beforeEach(() => {
  state.params = new URLSearchParams();
  state.items = [];
  state.loading = false;
  state.error = null;
  state.enabled.mockClear();
});

it("waits for the actual Inbox item and offers an editable draft only after data arrives", () => {
  const id = "247b3b83-4dbb-4db5-9d1f-978348dd3e99";
  state.params = new URLSearchParams({ discuss: id });
  window.history.replaceState({}, "", `/chat?discuss=${id}`);
  state.loading = true;
  const view = render(<ChatPage />);
  expect(screen.getByRole("status")).toHaveTextContent("No draft");
  expect(state.enabled).toHaveBeenLastCalledWith(true);
  expect(window.location.search).toContain("discuss=");
  state.loading = false;
  view.rerender(<ChatPage />);
  expect(screen.queryByRole("button", { name: "Consume draft" })).toBeNull();
  state.items = [
    {
      id,
      kind: "agent",
      status: "open",
      title: "Support assistant",
      detail: null,
      payload: { chat_prompt: "Create an agent to answer help center questions." },
      created_at: "2026-11-21T10:00:00Z",
    },
  ];
  view.rerender(<ChatPage />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "Create an agent to answer help center questions.",
  );
  expect(window.location.search).toContain("discuss=");
  fireEvent.click(screen.getByRole("button", { name: "Consume draft" }));
  expect(window.location.search).toBe("");
});

it("does not request suggestions or emit a draft for an invalid id", () => {
  state.params = new URLSearchParams({ discuss: "invalid" });
  render(<ChatPage />);
  expect(state.enabled).toHaveBeenLastCalledWith(false);
  expect(screen.getByRole("status")).toHaveTextContent("No draft");
});

it("does not compose cached item data when the personal Inbox read fails", () => {
  const id = "247b3b83-4dbb-4db5-9d1f-978348dd3e99";
  state.params = new URLSearchParams({ discuss: id });
  state.items = [
    {
      id,
      kind: "finding",
      status: "open",
      title: "Stale finding",
      detail: null,
      payload: { chat_prompt: "Act on a stale finding" },
      created_at: "2026-11-21T10:00:00Z",
    },
  ];
  state.error = new Error("Inbox read refused");
  render(<ChatPage />);
  expect(screen.getByRole("status")).toHaveTextContent("No draft");
  expect(screen.queryByRole("button", { name: "Consume draft" })).toBeNull();
});

it.each(["other agent", "existing chat", "project", "unrelated navigation", "fresh chat"])(
  "keeps a Your day quote in the requested private draft only (%s)",
  (scenario) => {
    useAgenticOSAskStore.getState().ask("Review the private offer", "chosen");
    const id = useAgenticOSAskStore.getState().request?.id;
    state.params = new URLSearchParams({
      dayDraft: scenario === "unrelated navigation" ? "unrelated" : String(id),
    });
    useAgentSelectionStore.getState().select(scenario === "other agent" ? "other" : "chosen");
    useConversationStore.setState({
      currentConversationId: scenario === "existing chat" ? "existing" : null,
      pendingProjectId: scenario === "project" ? "project" : null,
    });
    const view = render(<ChatPage />);
    const draft = screen.getByRole("status");
    if (scenario === "fresh chat") {
      expect(draft).toHaveTextContent("Review the private offer");
      fireEvent.click(screen.getByRole("button", { name: "Consume draft" }));
      expect(useAgenticOSAskStore.getState().request).toBeNull();
    } else {
      expect(draft).toHaveTextContent("No draft");
    }
    view.unmount();
    useConversationStore.getState().reset();
    useAgentSelectionStore.getState().select(null);
    useAgenticOSAskStore.setState({ request: null });
  },
);
