import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentDraftDialog } from "./agent-draft";
import { askForRecordDraft, getRunRequest } from "@/lib/tables-api";
import type { RunRequestRead } from "@/types/tables";

vi.mock("@/lib/tables-api", () => ({ askForRecordDraft: vi.fn(), getRunRequest: vi.fn() }));
vi.mock("@/hooks/use-agents", () => ({
  useAgents: () => ({
    isLoading: false,
    agents: [
      { id: "a0", name: "Locked", status: "published", kind: "agent", can_run: false },
      { id: "a1", name: "Writer", status: "published", kind: "agent", can_run: true },
      { id: "a2", name: "Editor", status: "published", can_run: true },
      { id: "a3", name: "Draft only", status: "draft", kind: "agent", can_run: true },
    ],
  }),
}));
vi.mock("@/components/chat/markdown-content", () => ({
  MarkdownContent: ({ content }: { content: string }) => <p>{content}</p>,
}));

function request(overrides: Partial<RunRequestRead> = {}): RunRequestRead {
  return {
    id: "q1",
    status: "completed",
    conversation_id: "c1",
    created_at: "2026-12-11T10:00:00Z",
    result: { run_id: "run-1", output: "## Summary\n", status: "completed" },
    ...overrides,
  };
}

function open() {
  const onAccept = vi.fn();
  const onClose = vi.fn();
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  render(<AgentDraftDialog tableId="t1" recordId="r1" onAccept={onAccept} onClose={onClose} />, {
    wrapper,
  });
  return { onAccept, onClose };
}

async function ask(user: ReturnType<typeof userEvent.setup>, agent = "Writer") {
  await user.selectOptions(screen.getByRole("combobox", { name: "Agent" }), agent);
  await user.type(screen.getByRole("textbox", { name: "What should it write?" }), "A summary");
  await user.click(screen.getByRole("button", { name: "Ask" }));
}

beforeEach(() => vi.clearAllMocks());

describe("AgentDraftDialog", () => {
  it("asks the chosen agent, shows what it wrote and inserts it with its run", async () => {
    const user = userEvent.setup();
    vi.mocked(askForRecordDraft).mockResolvedValue(request({ status: "queued", result: null }));
    vi.mocked(getRunRequest).mockResolvedValue(request());
    const { onAccept } = open();
    // Only published agents the reader may run are offered.
    expect(screen.queryByRole("option", { name: "Draft only" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Locked" })).toBeNull();

    await ask(user, "Editor");

    expect(askForRecordDraft).toHaveBeenCalledWith("t1", "r1", {
      agent_id: "a2",
      instruction: "A summary",
    });
    await user.click(await screen.findByRole("button", { name: "Insert" }));
    expect(onAccept).toHaveBeenCalledWith("## Summary", "run-1");
  });

  it("asks again from the form after reading the answer", async () => {
    const user = userEvent.setup();
    vi.mocked(askForRecordDraft).mockResolvedValue(request({ status: "queued", result: null }));
    vi.mocked(getRunRequest).mockResolvedValue(request());
    open();
    await ask(user);

    await user.click(await screen.findByRole("button", { name: "Ask again" }));

    expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled();
  });

  it("says why an ask was refused, and the next Ask starts over", async () => {
    const user = userEvent.setup();
    vi.mocked(askForRecordDraft)
      .mockRejectedValueOnce(new Error("No budget left"))
      .mockResolvedValueOnce(request({ status: "queued", result: null }));
    vi.mocked(getRunRequest).mockResolvedValue(request());
    open();
    await ask(user);

    expect(await screen.findByRole("alert")).toHaveTextContent("No budget left");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("button", { name: "Insert" })).toBeInTheDocument();
  });

  it("offers the read again when the run's status could not be read", async () => {
    const user = userEvent.setup();
    vi.mocked(askForRecordDraft).mockResolvedValue(request({ status: "queued", result: null }));
    vi.mocked(getRunRequest)
      .mockRejectedValueOnce(new Error("Gateway timeout"))
      .mockResolvedValueOnce(request());
    open();
    await ask(user);

    expect(await screen.findByRole("alert")).toHaveTextContent("Gateway timeout");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Insert" })).toBeInTheDocument();
    expect(askForRecordDraft).toHaveBeenCalledTimes(1);
  });

  it.each([
    [
      "an empty answer",
      request({ result: { run_id: "r", output: " ", status: "completed" } }),
      "The agent answered with nothing to insert.",
    ],
    [
      "a failed run with its reason",
      request({ status: "failed", result: null, error: "Model down" }),
      "Model down",
    ],
    [
      "a failed run without one",
      request({ status: "failed", result: null }),
      "The agent could not write a suggestion.",
    ],
  ])("says so for %s", async (_name, answer, message) => {
    const user = userEvent.setup();
    vi.mocked(askForRecordDraft).mockResolvedValue(request({ status: "queued", result: null }));
    vi.mocked(getRunRequest).mockResolvedValue(answer);
    open();
    await ask(user);

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(message));
  });

  it("closes on Discard and on Escape", async () => {
    const user = userEvent.setup();
    const { onClose } = open();
    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
