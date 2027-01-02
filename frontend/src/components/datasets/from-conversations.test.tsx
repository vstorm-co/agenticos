import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { Conversation } from "@/types/conversation";
import { ConversationPicker, ConversationQuestion } from "./from-conversations";

vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const get = vi.mocked(apiClient.get);
const post = vi.mocked(apiClient.post);

const CHAT = {
  id: "chat-1",
  title: "Prices",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: null,
} as Conversation;
const turn = (id: string, role: string, content: string) => ({ id, role, content });
const TURNS = [
  turn("s", "system", "hidden"),
  turn("q1", "user", "How much is the lamp?"),
  turn("a0", "assistant", " "),
  turn("a1", "assistant", "It costs 20."),
  turn("q2", "user", "And the chair?"),
  turn("a2", "assistant", "It costs 90."),
  turn("q3", "user", "Never answered"),
];

function mount(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function question() {
  const props = { onClose: vi.fn(), onKept: vi.fn(), onCorrect: vi.fn() };
  mount(
    <ConversationQuestion conversation={CHAT} datasetId="d1" datasetName="Offers" {...props} />,
  );
  return props;
}

beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue({ items: TURNS });
});

it("lists the reader's chats, and goes back to an empty form", async () => {
  get.mockResolvedValue({ items: [CHAT, { ...CHAT, id: "chat-2", title: "" }] });
  const pick = vi.fn();
  const scratch = vi.fn();
  mount(<ConversationPicker picked={CHAT} onPick={pick} onScratch={scratch} />);
  await userEvent.click(await screen.findByRole("button", { name: /Untitled/ }));
  expect(pick).toHaveBeenCalledWith(expect.objectContaining({ id: "chat-2" }));
  expect(screen.getByRole("button", { pressed: true })).toHaveTextContent("Prices");
  await userEvent.click(screen.getByRole("button", { name: "Write one from scratch" }));
  expect(scratch).toHaveBeenCalledOnce();
});

it("says so when there is no chat to take a question from", async () => {
  get.mockResolvedValue({ items: [] });
  mount(<ConversationPicker picked={null} onPick={vi.fn()} />);
  expect(await screen.findByText("You have no conversations yet.")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

it("keeps a good answer as the one to expect, with the conversation when asked to", async () => {
  post.mockResolvedValue({});
  const { onKept } = question();
  expect(screen.queryByRole("button", { name: "Good answer, keep it" })).toBeNull();
  const first = await screen.findByRole("button", { name: "How much is the lamp?" });
  expect(screen.queryByText("hidden")).toBeNull();
  expect(screen.getByRole("button", { name: "Never answered" })).toBeDisabled();
  await userEvent.click(first);
  expect(screen.queryByRole("combobox")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "And the chair?" }));
  await userEvent.click(screen.getByRole("combobox"));
  await userEvent.click(screen.getAllByRole("option")[1]!);
  await userEvent.click(screen.getByRole("button", { name: "Good answer, keep it" }));
  await waitFor(() => expect(onKept).toHaveBeenCalledOnce());
  expect(post).toHaveBeenCalledWith("/datasets/d1/cases/from-message", {
    message_id: "a2",
    answer_as: "reference_answer",
    with_history: true,
  });
  expect(toast.success).toHaveBeenCalledWith("Added to Offers");
});

it("starts the form with a wrong answer as what must not be said", async () => {
  const { onCorrect } = question();
  await userEvent.click(await screen.findByRole("button", { name: "How much is the lamp?" }));
  await userEvent.click(screen.getByRole("button", { name: "Correct it" }));
  expect(onCorrect).toHaveBeenCalledWith({
    input: "How much is the lamp?",
    counter_example: "It costs 20.",
  });
});

it("stays on the question when it could not be added", async () => {
  post.mockRejectedValue(new Error("Offline"));
  const { onKept } = question();
  await userEvent.click(await screen.findByRole("button", { name: "How much is the lamp?" }));
  await userEvent.click(screen.getByRole("button", { name: "Good answer, keep it" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(onKept).not.toHaveBeenCalled();
});

it("reads a chat again after it could not be read", async () => {
  get.mockRejectedValueOnce(new Error("Offline"));
  question();
  await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByText("It costs 20.")).toBeInTheDocument();
});
