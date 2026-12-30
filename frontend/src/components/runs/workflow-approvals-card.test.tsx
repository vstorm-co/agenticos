import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { apiClient, ApiError } from "@/lib/api-client";
import { MAX_PROPOSAL_CHARS } from "@/lib/workflows/types";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import type { WorkflowApprovalRead } from "@/lib/workflows/types";

import { DecidedWorkflowApproval, WorkflowApprovalsCard } from "./workflow-approvals-card";

vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { ...actual.apiClient, get: vi.fn(), post: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const ASKING: WorkflowApprovalRead = {
  id: "wa-1",
  workflow_id: "wf-1",
  workflow_name: "Refunds",
  workflow_run_id: "run-1",
  node_run_id: "nr-1",
  title: "Send the refund?",
  details: "Refund 40 EUR to order 1182",
  approver_user_ids: ["u-1"],
  status: "pending",
  expires_at: "2026-10-01T09:00:00Z",
  decided_by_user_id: null,
  decided_at: null,
  note: null,
  created_at: "2026-09-29T09:00:00Z",
  editable: false,
  proposal: null,
  proposal_format: "text",
  proposal_label: null,
  final: null,
  edited: false,
  choices: [],
  choice: null,
};

const EDITABLE: WorkflowApprovalRead = {
  ...ASKING,
  editable: true,
  proposal: "Hello Ann\nYour refund is on its way",
  proposal_label: "Reply to the customer",
};

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
  vi.mocked(apiClient.post).mockReset();
  vi.mocked(toast.error).mockReset();
  useAuthStore.setState({ user: { id: "u-1" } as User });
});

const CHOOSING: WorkflowApprovalRead = {
  ...EDITABLE,
  choices: [
    { id: "draft", label: "Keep a draft" },
    { id: "send_now", label: "Send now" },
  ],
};

describe("WorkflowApprovalsCard", () => {
  it.each([
    ["right", 200, true],
    ["left", -200, false],
  ])("decides on a swipe %s", async (_way, to, approved) => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [ASKING], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...ASKING, status: "approved" });
    render(<WorkflowApprovalsCard />, { wrapper });
    const row = (await screen.findByText("Send the refund?")).closest("[class*=touch-pan-y]")!;

    fireEvent.pointerDown(row, { pointerId: 1, pointerType: "touch", clientX: 0, clientY: 0 });
    fireEvent.pointerMove(row, { pointerId: 1, pointerType: "touch", clientX: to, clientY: 0 });
    fireEvent.pointerUp(row, { pointerId: 1, pointerType: "touch" });

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        expect.stringContaining("wa-1"),
        expect.objectContaining({ approved }),
      ),
    );
  });

  it("announces a queue failure and reloads the workflow requests on retry", async () => {
    vi.mocked(apiClient.get)
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue({ items: [ASKING], total: 1 });
    render(<WorkflowApprovalsCard />, { wrapper });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The approvals queue could not be read",
    );
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Send the refund?")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("can reach the next workflow request past the first fifty and return from a failed page", async () => {
    const first = { items: [ASKING], total: 51 };
    const last = { items: [{ ...ASKING, id: "wa-51", title: "Newest request" }], total: 51 };
    let secondPageOffline = true;
    vi.mocked(apiClient.get).mockImplementation((_path, options) => {
      if (!options) return Promise.resolve(first);
      if (secondPageOffline) return Promise.reject(new Error("offline"));
      return Promise.resolve(last);
    });
    const user = userEvent.setup();
    render(<WorkflowApprovalsCard />, { wrapper });

    await user.click(await screen.findByRole("button", { name: "Next page" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Previous page" }));
    expect(await screen.findByText("Send the refund?")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    secondPageOffline = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Newest request")).toBeVisible();
    expect(screen.queryByText("Send the refund?")).toBeNull();
    expect(apiClient.get).toHaveBeenCalledWith("/workflow-approvals", {
      params: { skip: "50", limit: "50" },
    });
  });

  it("returns to the previous page after deciding the last request on a page", async () => {
    const last = { ...ASKING, id: "wa-51", title: "Newest request" };
    let settled = false;
    vi.mocked(apiClient.get).mockImplementation((_path, options) => {
      const total = settled ? 50 : 51;
      const items = options ? (settled ? [] : [last]) : [ASKING];
      return Promise.resolve({ items, total });
    });
    vi.mocked(apiClient.post).mockImplementation(() => {
      settled = true;
      return Promise.resolve({ ...last, status: "approved" });
    });
    const user = userEvent.setup();
    render(<WorkflowApprovalsCard />, { wrapper });

    await user.click(await screen.findByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Newest request")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText("Send the refund?")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Next page" })).toBeNull();
  });

  it("uses current group eligibility returned by the server", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        {
          ...ASKING,
          approver_user_ids: ["someone-else"],
          approver_group_ids: ["group-1"],
          can_decide: true,
        },
      ],
      total: 1,
    });
    render(<WorkflowApprovalsCard />, { wrapper });
    await screen.findByText("Send the refund?");
    expect(screen.getByRole("button", { name: /Approve/ })).toBeEnabled();
  });
  it("keeps an empty configured group restricted", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        { ...ASKING, approver_user_ids: [], approver_group_ids: ["group-1"], can_decide: false },
      ],
      total: 1,
    });
    render(<WorkflowApprovalsCard />, { wrapper });
    await screen.findByText("Send the refund?");
    expect(screen.getByRole("button", { name: /Approve/ })).toBeDisabled();
  });

  it("shows what each step asks, from which run, and answers it", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [ASKING], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...ASKING, status: "rejected" });
    render(<WorkflowApprovalsCard />, { wrapper });

    expect(await screen.findByText("Send the refund?")).toBeTruthy();
    expect(screen.getByText("Refund 40 EUR to order 1182")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Refunds" }).getAttribute("href")).toBe(
      "/workflows/wf-1/runs/run-1",
    );
    expect(screen.getByText("1 named approver")).toBeTruthy();
    expect(screen.getByText(/expires/)).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", { approved: false }),
    );
    await waitFor(() => expect(toast.error).not.toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("approves, and says what went wrong when the decision is refused", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ ...ASKING, details: null, expires_at: null, approver_user_ids: [] }],
      total: 1,
    });
    vi.mocked(apiClient.post).mockResolvedValueOnce({ ...ASKING, status: "approved" });
    render(<WorkflowApprovalsCard />, { wrapper });

    await userEvent.click(await screen.findByRole("button", { name: /Approve/ }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", { approved: true }),
    );
    expect(screen.queryByText(/expires/)).toBeNull();

    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("already decided"));
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("draws nothing while nothing waits", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [], total: 0 });
    const { container } = render(<WorkflowApprovalsCard />, { wrapper });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/workflow-approvals"));
    expect(container).toBeEmptyDOMElement();
  });
});

async function openProposal() {
  await userEvent.click(await screen.findByRole("button", { name: "Review proposal" }));
  return screen.getByRole("dialog", { name: "Send the refund?" });
}

describe("WorkflowApprovalsCard editing", () => {
  function queue(item: WorkflowApprovalRead) {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [item], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...item, status: "approved" });
  }

  async function replaceDraft(text: string) {
    await openProposal();
    const editor = screen.getByRole("textbox", { name: "Reply to the customer" });
    await userEvent.clear(editor);
    await userEvent.type(editor, text);
    return editor;
  }

  it("keeps proposal documents out of the queue and returns to the same row on close", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [
        { ...EDITABLE, proposal_format: "markdown", proposal: "# Long change plan" },
        { ...ASKING, id: "wa-2", title: "Roll back the change?" },
      ],
      total: 2,
    });
    render(<WorkflowApprovalsCard />, { wrapper });

    const review = await screen.findByRole("button", { name: "Review proposal" });
    expect(screen.getByText("Roll back the change?")).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Approve" })).toHaveLength(1);
    expect(screen.queryByText("Long change plan")).toBeNull();

    const dialog = await openProposal();
    expect(await within(dialog).findByRole("heading", { name: "Long change plan" })).toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(review).toHaveFocus();
  });

  it("keeps a draft when closing and reopening its proposal", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await replaceDraft("Saved while the queue is open");
    await userEvent.keyboard("{Escape}");
    const dialog = await openProposal();
    expect(within(dialog).getByRole("textbox", { name: "Reply to the customer" })).toHaveValue(
      "Saved while the queue is open",
    );
  });

  it("approves the edited version", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await replaceDraft("Hello Ann, sorry");
    await userEvent.click(screen.getByRole("button", { name: /Approve/ }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", {
        approved: true,
        final: "Hello Ann, sorry",
      }),
    );
  });

  it("approves an untouched proposal without sending it back", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    await userEvent.click(screen.getByRole("button", { name: /Approve/ }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", { approved: true }),
    );
  });

  it("says why Approve is disabled when the draft is empty", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    expect(screen.queryByText("Write the proposal before approving it.")).toBeNull();
    await openProposal();
    const editor = screen.getByRole("textbox", { name: "Reply to the customer" });
    await userEvent.clear(editor);

    expect(screen.getByText("Write the proposal before approving it.")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Approve/ })).toBeDisabled();
  });

  it("restores the original", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    const restore = screen.getByRole("button", { name: "Restore original" });
    expect(restore).toBeDisabled();
    const editor = screen.getByRole("textbox", { name: "Reply to the customer" });
    await userEvent.clear(editor);
    await userEvent.type(editor, "Something else");
    await userEvent.click(restore);

    expect(editor).toHaveValue(EDITABLE.proposal);
    expect(restore).toBeDisabled();
  });

  it("shows what changed", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await replaceDraft("Hello Ann\nSorry for the wait");
    await userEvent.click(screen.getByRole("button", { name: "Show changes" }));

    expect(screen.getByText("Your refund is on its way")).toBeTruthy();
    expect(screen.getByText("Sorry for the wait")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Hide changes" }));
    expect(screen.queryByText("Sorry for the wait")).toBeNull();
  });

  it("folds a long unchanged stretch into one row when showing changes", async () => {
    const lines = Array.from({ length: 12 }, (_, index) => `Line ${index + 1}`);
    queue({ ...EDITABLE, proposal: lines.join("\n") });
    render(<WorkflowApprovalsCard />, { wrapper });

    await replaceDraft([...lines.slice(0, 11), "Line 12 edited"].join("\n"));
    await userEvent.click(screen.getByRole("button", { name: "Show changes" }));

    expect(screen.getByText("8 unchanged lines")).toBeTruthy();
  });

  it("rejects without sending the edit", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await replaceDraft("Not this");
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", { approved: false }),
    );
  });

  it("sends rejection feedback but never the edited proposal", async () => {
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await replaceDraft("Unsubmitted edits");
    await userEvent.click(screen.getByRole("button", { name: "Reject with feedback" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Feedback" }), "Remove the price");
    await userEvent.click(screen.getByRole("button", { name: "Reject and send feedback" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", {
        approved: false,
        note: "Remove the price",
      }),
    );
  });

  it("shows a plain step's proposal read-only and approves it as it is", async () => {
    queue({ ...ASKING, proposal: "Refund 40 EUR", proposal_label: "The refund" });
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    expect(screen.getByText("The refund")).toBeTruthy();
    expect(screen.getByText("Refund 40 EUR")).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Approve/ }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", { approved: true }),
    );
  });

  it("keeps a step it does not name read-only", async () => {
    useAuthStore.setState({ user: { id: "u-2" } as User });
    queue(EDITABLE);
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    expect(screen.getByRole("textbox", { name: "Reply to the customer" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Approve/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Reject with feedback" })).not.toBeInTheDocument();
    expect(screen.getByText("Only the people this step names can decide it.")).toBeTruthy();
  });

  it("does not tell someone the step does not name to write a proposal", async () => {
    useAuthStore.setState({ user: { id: "u-2" } as User });
    queue({ ...EDITABLE, proposal: null });
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    expect(screen.getByRole("textbox", { name: "Reply to the customer" })).toBeDisabled();
    expect(screen.queryByText("Write the proposal before approving it.")).toBeNull();
  });

  it("will not approve an empty or over-long edit", async () => {
    queue({ ...EDITABLE, proposal: "x".repeat(MAX_PROPOSAL_CHARS) });
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    const editor = screen.getByRole("textbox", { name: "Reply to the customer" });
    const approve = screen.getByRole("button", { name: /Approve/ });
    expect(approve).toBeEnabled();
    expect(screen.getByText("100,000 of 100,000 characters")).toBeTruthy();

    await userEvent.type(editor, "y");
    expect(approve).toBeDisabled();
    expect(screen.getByText("100,001 of 100,000 characters")).toBeTruthy();

    await userEvent.clear(editor);
    await userEvent.type(editor, "   ");
    expect(approve).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
  });

  it("keeps the draft when the queue is read again", async () => {
    queue(EDITABLE);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<WorkflowApprovalsCard />, {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });

    const editor = await replaceDraft("Half-written");
    const reads = vi.mocked(apiClient.get).mock.calls.length;
    vi.mocked(apiClient.get).mockResolvedValue({
      items: [{ ...EDITABLE, proposal: "A newer draft" }],
      total: 1,
    });
    await act(() => client.refetchQueries());

    expect(vi.mocked(apiClient.get).mock.calls.length).toBeGreaterThan(reads);
    expect(screen.getByRole("textbox", { name: "Reply to the customer" })).toBe(editor);
    expect(editor).toHaveValue("Half-written");
  });

  it("edits markdown with a preview", async () => {
    queue({ ...EDITABLE, proposal_format: "markdown", proposal: "**Hi** Ann" });
    render(<WorkflowApprovalsCard />, { wrapper });

    const dialog = await openProposal();
    expect(await within(dialog).findByText("Hi", { selector: "strong" })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Edit" }));
    expect(within(dialog).getByRole("textbox", { name: "Reply to the customer" })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Preview" })).toBeVisible();
  });

  it("keeps the draft and says why when someone else decided first", async () => {
    queue(EDITABLE);
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(400, "This request was already approved", {
        error: { code: "BAD_REQUEST", message: "This request was already approved" },
      }),
    );
    render(<WorkflowApprovalsCard />, { wrapper });

    const editor = await replaceDraft("My version");
    await userEvent.click(screen.getByRole("button", { name: /Approve/ }));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("This request was already approved"),
    );
    expect(editor).toHaveValue("My version");
  });

  it("shows markup in a proposal as text, not as a page element", async () => {
    const markup = "<b>bold</b><iframe src=x></iframe>";
    queue({ ...ASKING, proposal_format: "markdown", proposal: markup });
    render(<WorkflowApprovalsCard />, { wrapper });

    const dialog = await openProposal();
    await waitFor(() => expect(dialog.textContent).toContain("<b>"));
    expect(dialog.querySelector("b, iframe")).toBeNull();
  });

  it("shows markup in an editable proposal's preview as text", async () => {
    queue({
      ...EDITABLE,
      proposal_format: "markdown",
      proposal: "<b>bold</b><iframe src=x></iframe>",
    });
    render(<WorkflowApprovalsCard />, { wrapper });

    const dialog = await openProposal();
    const preview = within(dialog).getByRole("region", { name: /Reply to the customer/ });
    await waitFor(() => expect(preview.textContent).toContain("<b>"));
    expect(preview.querySelector("b, iframe")).toBeNull();
  });

  it("does not load an image from an editable proposal's preview", async () => {
    queue({
      ...EDITABLE,
      proposal_format: "markdown",
      proposal: "![x](https://example.test/p.png)",
    });
    render(<WorkflowApprovalsCard />, { wrapper });

    const dialog = await openProposal();
    const preview = within(dialog).getByRole("region", { name: /Reply to the customer/ });
    await waitFor(() => expect(preview.querySelector("a")).not.toBeNull());
    expect(preview.querySelector("img")).toBeNull();
  });
});

describe("DecidedWorkflowApproval", () => {
  it("shows the answer, its note and when it was given", () => {
    render(
      <ul>
        <DecidedWorkflowApproval
          approval={{
            ...ASKING,
            status: "approved",
            note: "Looks right",
            decided_at: "2026-09-30T10:00:00Z",
          }}
        />
      </ul>,
    );

    expect(screen.getByText("Approved")).toBeTruthy();
    expect(screen.getByText("Looks right")).toBeTruthy();
    expect(screen.getByRole("link").getAttribute("href")).toBe("/workflows/wf-1/runs/run-1");
  });

  it("marks an edited decision", () => {
    render(
      <ul>
        <DecidedWorkflowApproval approval={{ ...ASKING, status: "approved", edited: true }} />
      </ul>,
    );

    expect(screen.getByText("Edited")).toBeTruthy();
  });

  it("shows a lapsed request with no note, dated by when it was asked", () => {
    render(
      <ul>
        <DecidedWorkflowApproval approval={{ ...ASKING, status: "expired" }} />
      </ul>,
    );

    expect(screen.getByText("Expired")).toBeTruthy();
    expect(screen.queryByTitle(/./)).toBeNull();
    expect(screen.getByText(/2026/)).toBeTruthy();
  });

  it("shows a status this build does not know as the value it is", () => {
    render(
      <ul>
        <DecidedWorkflowApproval
          approval={{ ...ASKING, status: "escalated" as WorkflowApprovalRead["status"] }}
        />
      </ul>,
    );

    expect(screen.getByText("escalated")).toBeTruthy();
  });
});

describe("a step that offers choices", () => {
  it("draws one button per choice in place of Approve, and Reject beside them", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [CHOOSING], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...CHOOSING, status: "approved" });
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    expect(screen.getByRole("button", { name: /Keep a draft/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Send now/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Approve/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Reject" })).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: /Send now/ }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", {
        approved: true,
        choice: "send_now",
      }),
    );
  });

  it("sends the edited text with whichever choice is pressed, and none with a rejection", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ items: [CHOOSING], total: 1 });
    vi.mocked(apiClient.post).mockResolvedValue({ ...CHOOSING, status: "approved" });
    render(<WorkflowApprovalsCard />, { wrapper });

    await openProposal();
    const editor = screen.getByRole("textbox");
    await userEvent.type(editor, "!");
    await userEvent.click(screen.getByRole("button", { name: /Keep a draft/ }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/workflow-approvals/wa-1", {
        approved: true,
        final: `${CHOOSING.proposal}!`,
        choice: "draft",
      }),
    );

    await screen.findByRole("button", { name: "Review proposal" });
    await openProposal();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenLastCalledWith("/workflow-approvals/wa-1", {
        approved: false,
      }),
    );
  });

  it("keeps every choice off while the approver may not decide it", async () => {
    useAuthStore.setState({ user: { id: "u-2" } as User });
    vi.mocked(apiClient.get).mockResolvedValue({ items: [CHOOSING], total: 1 });
    render(<WorkflowApprovalsCard />, { wrapper });
    await openProposal();
    expect(screen.getByRole("button", { name: /Keep a draft/ }).hasAttribute("disabled")).toBe(
      true,
    );
    expect(screen.getByRole("button", { name: /Send now/ }).hasAttribute("disabled")).toBe(true);
  });

  it("shows the chosen label on a decided row, and its id when the label is gone", () => {
    const decided: WorkflowApprovalRead = {
      ...CHOOSING,
      status: "approved",
      choice: "send_now",
      decided_at: "2026-09-29T10:00:00Z",
    };
    const { rerender } = render(
      <ul>
        <DecidedWorkflowApproval approval={decided} />
      </ul>,
    );
    expect(screen.getByText("Send now")).toBeTruthy();
    rerender(
      <ul>
        <DecidedWorkflowApproval approval={{ ...decided, choices: [] }} />
      </ul>,
    );
    expect(screen.getByText("send_now")).toBeTruthy();
  });

  it("shows no choice on a row decided without one", () => {
    render(
      <ul>
        <DecidedWorkflowApproval approval={{ ...ASKING, status: "approved" }} />
      </ul>,
    );
    expect(screen.queryByText("send_now")).toBeNull();
  });
});
