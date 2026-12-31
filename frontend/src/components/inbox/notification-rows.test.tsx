import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { dismissContentReport } from "@/lib/moderation-api";
import { dismissNotification, type Notification } from "@/lib/notifications-api";
import { settleOutcome } from "@/lib/outcomes-api";

import { NewsRow, NewsRows, WaitingNotifications } from "./notification-rows";

const toastError = vi.hoisted(() => vi.fn());
vi.mock("sonner", () => ({ toast: { error: toastError } }));
vi.mock("@/lib/answer-undo", () => ({ ANSWER_UNDO_MS: 0 }));
vi.mock("@/lib/api-client", () => ({ apiClient: { post: vi.fn() } }));
vi.mock("@/lib/moderation-api", () => ({ dismissContentReport: vi.fn() }));
vi.mock("@/lib/notifications-api", () => ({ dismissNotification: vi.fn() }));
vi.mock("@/lib/outcomes-api", () => ({ settleOutcome: vi.fn() }));
vi.mock("@/components/layout/notification-glyph", () => ({ NotificationGlyph: () => null }));

const PAGE = "75ecb987-514e-48d8-a359-1764a5e734f0";

function item(overrides: Partial<Notification> = {}): Notification {
  return {
    id: "n1",
    event_type: "run_failed",
    summary: "The report stopped halfway.",
    context_url: "/chat?id=c1",
    read_at: null,
    created_at: "2026-12-30T10:00:00Z",
    ...overrides,
  } as Notification;
}

const onRead = vi.fn();

function show(node: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  onRead.mockResolvedValue(undefined);
  vi.mocked(apiClient.post).mockResolvedValue({});
});

describe("WaitingNotifications", () => {
  it("names the matter, leads to it, and puts it away when it is done", async () => {
    show(<WaitingNotifications items={[item()]} onRead={onRead} />);
    expect(screen.getByText("Run failed")).toBeVisible();
    const open = screen.getByRole("link", { name: "Open" });
    expect(open).toHaveAttribute("href", "/chat?id=c1");
    await userEvent.click(open);
    expect(onRead).toHaveBeenCalledWith("n1");
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(dismissNotification).toHaveBeenCalledWith("n1"));
  });

  it("settles the outcome, so the matter closes everywhere it was sent", async () => {
    show(<WaitingNotifications items={[item({ outcome_id: "o1" })]} onRead={onRead} />);
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(settleOutcome).toHaveBeenCalledWith("o1", "resolve", "inbox"));
    expect(dismissNotification).not.toHaveBeenCalled();
  });

  it.each([
    ["Approve", "approve"],
    ["Reject", "decline"],
  ])("answers a channel request where it stands: %s", async (name, path) => {
    const request = item({ event_type: "channel_binding_requested", request_id: "r1" });
    show(<WaitingNotifications items={[request]} onRead={onRead} />);
    await userEvent.click(screen.getByRole("button", { name }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(`/channels/binding-requests/r1/${path}`, {}),
    );
  });

  it("declines a request for an app, and leaves sharing it to its page", async () => {
    const request = item({
      event_type: "artifact_share_requested",
      request_id: "r1",
      context_url: `/apps/${PAGE}?org=o`,
    });
    show(<WaitingNotifications items={[request]} onRead={onRead} />);
    expect(screen.getByRole("link", { name: "Review" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Decline" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(`/apps/${PAGE}/share-requests/r1/decline`),
    );
  });

  it("dismisses a report, and says when the server refused", async () => {
    vi.mocked(dismissContentReport).mockRejectedValue(new Error("offline"));
    const report = item({ event_type: "content_reported", request_id: "r1" });
    show(<WaitingNotifications items={[report]} onRead={onRead} />);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(toastError).toHaveBeenCalled());
    expect(dismissContentReport).toHaveBeenCalledWith("r1");
  });

  it("titles a kind it does not know by its own words, with its agent beside the time", () => {
    const unknown = item({
      event_type: "something_new",
      context_url: null,
      agent: { id: "a", name: "Support" } as Notification["agent"],
    });
    show(<WaitingNotifications items={[unknown]} onRead={onRead} />);
    expect(screen.getAllByText("The report stopped halfway.").length).toBeGreaterThan(0);
    expect(screen.getByText(/Support/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("NewsRows", () => {
  it("is read by going where it leads, inside the console or out of it", async () => {
    onRead.mockRejectedValue(new Error("offline"));
    const outside = item({
      id: "n2",
      event_type: "mentioned",
      summary: "Somebody named you",
      context_url: "https://example.com/x",
    });
    const { container } = show(<NewsRows items={[item(), outside]} onRead={onRead} />);
    expect(container.querySelectorAll("[data-unread]")).toHaveLength(2);
    await userEvent.click(screen.getByRole("link", { name: /report stopped/ }));
    expect(onRead).toHaveBeenCalledWith("n1");
    expect(screen.getByRole("link", { name: /Somebody named you/ })).toHaveAttribute(
      "href",
      "https://example.com/x",
    );
  });

  it("stacks several alike in a row into one entry that opens to all of them", async () => {
    const alike = ["n3", "n2", "n1"].map((id) => item({ id, summary: `Answer ${id}` }));
    show(<NewsRows items={alike} onRead={onRead} />);
    expect(screen.queryByRole("link")).toBeNull();
    const stack = screen.getByRole("button", { name: /Answer n3.*and 2 more/ });
    expect(stack).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(stack);
    expect(within(screen.getAllByRole("list")[1]!).getAllByRole("link")).toHaveLength(3);
    await userEvent.click(stack);
    expect(stack).toHaveAttribute("aria-expanded", "false");
  });

  it("reads one that leads nowhere on a press, and is plain text once read", async () => {
    const nowhere = item({ context_url: null });
    const { unmount } = show(<NewsRows items={[nowhere]} onRead={onRead} />);
    await userEvent.click(screen.getByRole("button", { name: /report stopped/ }));
    expect(onRead).toHaveBeenCalledWith("n1");
    unmount();
    show(<NewsRow item={{ ...nowhere, read_at: "2026-12-30T11:00:00Z" }} onRead={onRead} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("The report stopped halfway.")).toBeVisible();
  });
});
