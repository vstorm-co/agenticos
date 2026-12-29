import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { ToolApproval } from "@/types/runs";
import { LinkedApproval } from "./linked-approval";

vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const approval: ToolApproval = {
  id: "target",
  run_id: "r1",
  agent_id: "a1",
  agent_name: "Support",
  tool_id: "send_email",
  tool_args: { to: "target@example.test" },
  subagent_name: null,
  subagent_agent_id: null,
  status: "pending",
  decided_by_user_id: null,
  decided_at: null,
  decided_via: "click",
  note: null,
};
const unavailable = /expired or is no longer available/;
const get = vi.mocked(apiClient.get);
const post = vi.mocked(apiClient.post);

beforeEach(() => {
  get.mockReset();
  post.mockReset();
});
afterEach(() => vi.restoreAllMocks());

function open(runId: string | null = "r1") {
  const close = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(qk.runs.linkedApproval("r1", "target"), approval);
  render(
    <QueryClientProvider client={client}>
      <LinkedApproval id="target" runId={runId} onClose={close} />
    </QueryClientProvider>,
  );
  return close;
}

describe("opening a link from an approval activity", () => {
  it("finds the exact pending request across pages and waits for an explicit decision", async () => {
    get
      .mockResolvedValueOnce({
        items: [
          { ...approval, id: "other" },
          { ...approval, run_id: "other" },
        ],
        total: 3,
      })
      .mockResolvedValueOnce({ items: [approval], total: 3 })
      .mockResolvedValue({ items: [], total: 0 });
    post.mockResolvedValue({ ...approval, status: "approved", continues_in_chat: true });
    const close = open();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect(get).toHaveBeenNthCalledWith(
      2,
      "/approvals",
      expect.objectContaining({ params: { run_id: "r1", skip: "2" } }),
    );
    expect(screen.getByRole("button", { name: /wants to/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("dialog")).toHaveTextContent("target@example.test");
    expect(post).not.toHaveBeenCalled();
    await userEvent.click(approve);
    await waitFor(() =>
      expect(post).toHaveBeenCalledExactlyOnceWith("/approvals/target", {
        approved: true,
        note: undefined,
      }),
    );
    await waitFor(() => expect(close).toHaveBeenCalledOnce());
  });

  it("keeps a removed or expired approval out of reach even with a cached pending row", async () => {
    get.mockResolvedValue({ items: [{ ...approval, status: "expired" }], total: 1 });
    const close = open();
    expect(await screen.findByText(unavailable)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(close).toHaveBeenCalledOnce();
    expect(post).not.toHaveBeenCalled();
  });

  it("avoids a lookup when access is gone or the run is missing", () => {
    open(null);
    expect(screen.getByText(unavailable)).toBeVisible();
    expect(get).not.toHaveBeenCalled();
  });

  it("keeps decisions disabled offline", () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    open();
    expect(screen.getByRole("alert")).toBeVisible();
    expect(get).not.toHaveBeenCalled();
  });

  it("offers a fresh read on failure and respects a reject-only response", async () => {
    get
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValueOnce({ items: [{ ...approval, may_approve: false }], total: 1 });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Reject" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });
});
