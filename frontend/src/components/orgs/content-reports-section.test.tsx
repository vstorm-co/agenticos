import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ContentReportsSection } from "./content-reports-section";
import type { ContentReport } from "@/types/moderation";

const state = vi.hoisted(() => ({
  reports: vi.fn(),
  refetch: vi.fn(),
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
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const person = (user_id: string, name: string) => ({
  user_id,
  name,
  has_avatar: false,
  avatar_color: null,
});

const REPORT: ContentReport = {
  id: "r-1",
  reason: "harassment",
  note: "Third time this week",
  status: "open",
  message_role: "user",
  excerpt: "rude words",
  message_id: "m-1",
  conversation_id: "c-1",
  reporter: person("u-1", "Kacper"),
  reported_user: person("u-2", "Anna"),
  agent: null,
  blocked_author: true,
  resolved_by_user_id: null,
  resolved_at: null,
  created_at: new Date().toISOString(),
};

function listed(items: ContentReport[], more?: { total: number; fetchNextPage: () => void }) {
  state.reports.mockReturnValue({
    data: { pages: [{ items, total: more?.total ?? items.length }] },
    isError: false,
    refetch: state.refetch,
    hasNextPage: more !== undefined,
    isFetchingNextPage: false,
    fetchNextPage: more?.fetchNextPage,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  listed([REPORT]);
});

describe("the reported messages", () => {
  it("shows who wrote it, why, who reported it, and dismisses it", async () => {
    state.dismiss.mockResolvedValue({});
    render(<ContentReportsSection />);
    expect(state.reports).toHaveBeenCalledWith("open", true);
    expect(screen.getByText("1 report")).toBeInTheDocument();
    const row = screen.getByRole("listitem");
    expect(within(row).getByText("Anna")).toBeInTheDocument();
    expect(within(row).getByText("Harassment")).toBeInTheDocument();
    expect(within(row).getByText("Author blocked")).toBeInTheDocument();
    expect(within(row).getByText("rude words")).toBeInTheDocument();
    expect(
      within(row).getByText(/Reported by Kacper · just now · “Third time this week”/),
    ).toBeInTheDocument();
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
    listed([
      {
        ...REPORT,
        message_role: "assistant",
        reported_user: null,
        agent: { id: "a-1", slug: "support", name: "Support", has_avatar: false },
        status: "dismissed",
      },
      {
        ...REPORT,
        id: "r-2",
        message_role: "assistant",
        reported_user: null,
        blocked_author: false,
        note: null,
        status: "content_removed",
        message_id: null,
      },
      { ...REPORT, id: "r-3", reported_user: null, status: "dismissed" },
    ]);
    render(<ContentReportsSection />);
    expect(screen.getByText("Support")).toBeInTheDocument();
    expect(screen.getByText("An agent")).toBeInTheDocument();
    expect(screen.getByText("A former member")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
  });

  it("says when a status holds nothing, and offers a retry when the list failed", async () => {
    listed([]);
    const { unmount } = render(<ContentReportsSection />);
    expect(screen.getByText("No open reports.")).toBeInTheDocument();
    unmount();

    state.reports.mockReturnValue({ data: undefined, isError: true, refetch: state.refetch });
    render(<ContentReportsSection />);
    expect(screen.getByText("Could not load this list.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(state.refetch).toHaveBeenCalled();
  });

  it("reads the status the filter names", async () => {
    render(<ContentReportsSection />);
    expect(state.reports).toHaveBeenLastCalledWith("open", true);
    await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
    await userEvent.click(await screen.findByRole("option", { name: "Dismissed" }));
    expect(state.reports).toHaveBeenLastCalledWith("dismissed", true);
  });

  it("loads the next page of reports on request", async () => {
    const fetchNextPage = vi.fn();
    listed([REPORT], { total: 120, fetchNextPage });
    render(<ContentReportsSection />);
    expect(screen.getByText("120 reports")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(fetchNextPage).toHaveBeenCalled();
  });

  it("draws a skeleton while the list loads", () => {
    state.reports.mockReturnValue({ data: undefined, isError: false, refetch: state.refetch });
    render(<ContentReportsSection />);
    expect(screen.queryByRole("listitem")).toBeNull();
    expect(screen.queryByText("No open reports.")).toBeNull();
  });
});
