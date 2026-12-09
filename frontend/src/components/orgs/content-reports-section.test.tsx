import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ContentReportsSection } from "./content-reports-section";
import type { ContentReport } from "@/types/moderation";

const state = vi.hoisted(() => ({
  reports: vi.fn(),
  dismiss: vi.fn(),
  remove: vi.fn(),
}));
vi.mock("@/hooks/use-moderation", () => ({
  useContentReports: (status: string, enabled: boolean) => state.reports(status, enabled),
  useDecideReport: () => ({
    dismiss: { mutateAsync: state.dismiss, isPending: false },
    remove: { mutateAsync: state.remove, isPending: false },
  }),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const REPORT: ContentReport = {
  id: "r-1",
  reason: "harassment",
  note: "Third time this week",
  status: "open",
  message_role: "user",
  excerpt: "rude words",
  message_id: "m-1",
  conversation_id: "c-1",
  reporter_user_id: "u-1",
  reporter_name: "Kacper",
  reported_user_id: "u-2",
  reported_user_name: "Anna",
  agent_id: null,
  agent_name: null,
  blocked_author: true,
  resolved_by_user_id: null,
  resolved_at: null,
  created_at: "2026-12-09T10:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  state.reports.mockReturnValue({ data: { items: [REPORT], total: 1 }, isError: false });
});

describe("the reported messages", () => {
  it("shows who wrote it, why, and the excerpt, and dismisses it", async () => {
    state.dismiss.mockResolvedValue({});
    render(<ContentReportsSection />);
    expect(state.reports).toHaveBeenCalledWith("open", true);
    const row = screen.getByRole("listitem");
    expect(within(row).getByText("Anna")).toBeInTheDocument();
    expect(within(row).getByText("Harassment")).toBeInTheDocument();
    expect(within(row).getByText("Author blocked")).toBeInTheDocument();
    expect(within(row).getByText("rude words")).toBeInTheDocument();
    expect(within(row).getByText("Third time this week")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Dismiss" }));
    expect(state.dismiss).toHaveBeenCalledWith("r-1");
    expect(toast.success).toHaveBeenCalledWith("Report dismissed.");
  });

  it("removes the message only after confirming", async () => {
    state.remove.mockResolvedValue({});
    render(<ContentReportsSection />);
    await userEvent.click(screen.getByRole("button", { name: "Remove message" }));
    expect(state.remove).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove message" }));
    expect(state.remove).toHaveBeenCalledWith("r-1");
    expect(toast.success).toHaveBeenCalledWith("Message removed.");
  });

  it("says so when a decision is refused", async () => {
    state.dismiss.mockRejectedValue(new Error("offline"));
    render(<ContentReportsSection />);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(toast.error).toHaveBeenCalledWith("offline");
  });

  it("names the agent of a reported answer, and offers nothing on a decided one", () => {
    state.reports.mockReturnValue({
      data: {
        items: [
          { ...REPORT, message_role: "assistant", agent_name: "Support", status: "dismissed" },
          {
            ...REPORT,
            id: "r-2",
            message_role: "assistant",
            agent_name: null,
            blocked_author: false,
            note: null,
            status: "content_removed",
            message_id: null,
          },
          { ...REPORT, id: "r-3", reported_user_name: null, status: "dismissed" },
        ],
        total: 3,
      },
      isError: false,
    });
    render(<ContentReportsSection />);
    expect(screen.getByText("Support")).toBeInTheDocument();
    expect(screen.getByText("An agent")).toBeInTheDocument();
    expect(screen.getByText("A former member")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
  });

  it("switches status, and says when a status holds nothing or failed to load", async () => {
    state.reports.mockReturnValue({ data: { items: [], total: 0 }, isError: false });
    render(<ContentReportsSection />);
    expect(screen.getByText("No open reports.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Removed" }));
    expect(state.reports).toHaveBeenLastCalledWith("content_removed", true);
    expect(screen.getByText("No removed messages.")).toBeInTheDocument();

    state.reports.mockReturnValue({ data: undefined, isError: true });
    await userEvent.click(screen.getByRole("radio", { name: "Dismissed" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load this list.");
  });
});
