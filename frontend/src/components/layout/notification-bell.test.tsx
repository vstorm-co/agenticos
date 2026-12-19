import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { useSidebarStore } from "@/stores";
import { NotificationBell } from "./notification-bell";
import type { Notification } from "@/lib/notifications-api";

const useUnreadNotificationCountMock = vi.fn();
const useNotificationInboxMock = vi.fn();

vi.mock("@/hooks", () => ({
  useUnreadNotificationCount: () => useUnreadNotificationCountMock(),
  useNotificationInbox: (...args: unknown[]) => useNotificationInboxMock(...args),
}));

function notification(overrides: Partial<Notification> = {}): Notification {
  return {
    id: "n1",
    event_type: "run_completed",
    summary: "jarvis's run finished.",
    context_url: null,
    read_at: null,
    created_at: new Date().toISOString(),
    ...overrides,
  };
}

function renderBell(
  variant: "row" | "icon" = "row",
  inbox: Partial<ReturnType<typeof useNotificationInboxMock>> = {},
) {
  useNotificationInboxMock.mockReturnValue({
    notifications: [],
    isLoading: false,
    error: null,
    hasMore: false,
    isLoadingMore: false,
    loadMore: vi.fn(),
    refetch: vi.fn(),
    markRead: vi.fn().mockResolvedValue(undefined),
    markAllRead: vi.fn().mockResolvedValue(undefined),
    ...inbox,
  });
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <NotificationBell variant={variant} />
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  useUnreadNotificationCountMock.mockReset();
  useUnreadNotificationCountMock.mockReturnValue({ count: 0, approximate: false });
  useNotificationInboxMock.mockReset();
});

afterEach(() => vi.restoreAllMocks());

describe("NotificationBell", () => {
  for (const variant of ["row", "icon"] as const) {
    it(`opens a labelled phone sheet from the ${variant} trigger and closes it`, async () => {
      const query = window.matchMedia("(max-width: 767px)");
      vi.spyOn(window, "matchMedia").mockReturnValue({
        ...query,
        matches: true,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      });
      renderBell(variant, { notifications: [notification()] });
      const trigger = screen.getByRole("button", { name: /Notifications/ });
      await userEvent.click(trigger);
      const dialog = await screen.findByRole("dialog", { name: "Notifications" });
      expect(dialog).toHaveTextContent("jarvis's run finished.");
      expect(trigger).toHaveAttribute("aria-expanded", "true");
      await userEvent.click(screen.getByRole("button", { name: "Close" }));
      expect(screen.queryByRole("dialog", { name: "Notifications" })).toBeNull();
      expect(trigger).toHaveFocus();
    });
  }

  it("takes an approval notification to the decision queue without settlement buttons", async () => {
    renderBell("row", {
      notifications: [
        notification({
          event_type: "approval_requested",
          outcome_id: "o-1",
          summary: "Finance needs approval",
          context_url: "/runs?tab=approvals",
        }),
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));
    expect(await screen.findByRole("link", { name: /Finance needs approval/ })).toHaveAttribute(
      "href",
      "/runs?tab=approvals",
    );
    for (const name of ["Seen", "Done", "Stop asking"])
      expect(screen.queryByRole("button", { name })).toBeNull();
  });

  it("closes phone navigation when opening a notification destination", async () => {
    const query = window.matchMedia("(max-width: 767px)");
    vi.spyOn(window, "matchMedia").mockReturnValue({ ...query, matches: true });
    useSidebarStore.getState().open();
    renderBell("row", { notifications: [notification({ context_url: "/agents/a1" })] });
    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));
    await userEvent.click(await screen.findByRole("link", { name: /run finished/ }));
    expect(screen.queryByRole("dialog", { name: "Notifications" })).toBeNull();
    expect(useSidebarStore.getState().isOpen).toBe(false);
  });

  it("shows the unread count on the row trigger", () => {
    useUnreadNotificationCountMock.mockReturnValue({ count: 3, approximate: false });
    renderBell("row");

    expect(screen.getByRole("button", { name: /Notifications/ })).toHaveTextContent("3");
    expect(screen.getByRole("button", { name: /Notifications/ })).toHaveAttribute(
      "aria-label",
      "Notifications, 3 unread",
    );
  });

  it("shows no badge at all when nothing is unread", () => {
    useUnreadNotificationCountMock.mockReturnValue({ count: 0, approximate: false });
    renderBell("row");

    expect(screen.getByRole("button", { name: /Notifications/ })).not.toHaveTextContent(/\d/);
  });

  it("caps the visible count rather than growing the badge without bound", () => {
    useUnreadNotificationCountMock.mockReturnValue({ count: 140, approximate: false });
    renderBell("row");

    expect(screen.getByRole("button", { name: /Notifications/ })).toHaveTextContent("99+");
  });

  it("opens on the icon trigger too, without the row's own label", () => {
    renderBell("icon");

    expect(screen.getByRole("button", { name: /Notifications/ })).toBeVisible();
  });

  it("lists notifications once opened", async () => {
    renderBell("row", { notifications: [notification()] });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByText("jarvis's run finished.")).toBeVisible();
  });

  it("words a finished improvement in the reader's language rather than its codes", async () => {
    renderBell("row", {
      notifications: [
        notification({
          event_type: "improvement_finished",
          summary: "Your improvement of Refund desk stopped.",
          agent: {
            id: "a1",
            slug: "refunds",
            name: "Refund desk",
            has_avatar: false,
            avatar_color: null,
          },
          outcome: { status: "stopped", reason: "budget" },
        }),
      ],
    });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(
      await screen.findByText(
        "Your improvement of Refund desk stopped. The next complete step exceeds the remaining budget.",
      ),
    ).toBeVisible();
  });

  it("says nothing is waiting, rather than drawing an empty list", async () => {
    renderBell("row", { notifications: [] });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByText("No notifications yet")).toBeVisible();
  });

  it("says the list could not be read", async () => {
    renderBell("row", { error: "Not authenticated" });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByText("Not authenticated")).toBeVisible();
  });

  it("offers mark-all-read only while something is unread", async () => {
    useUnreadNotificationCountMock.mockReturnValue({ count: 0, approximate: false });
    renderBell("row", { notifications: [notification({ read_at: "2026-09-01T00:00:00Z" })] });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByText("jarvis's run finished.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Mark all read" })).toBeNull();
  });

  it("offers mark-all-read on a truncated count of zero", async () => {
    // A bounded scan whose whole window was rows the read-time gate hides
    // reports zero with rows still behind it. Hiding the sweep on that number
    // hides the only control that reaches them (#1761).
    useUnreadNotificationCountMock.mockReturnValue({ count: 0, approximate: true });

    renderBell();
    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByRole("button", { name: "Mark all read" })).toBeVisible();
  });

  it("still offers mark-all-read when the loaded page is read but the badge is not", async () => {
    // The loaded page can be all-read while an unpaged older page still holds
    // an unread row - the offer has to track the same unread-count query the
    // badge reads, not what happens to be on screen.
    useUnreadNotificationCountMock.mockReturnValue({ count: 1, approximate: false });
    renderBell("row", { notifications: [notification({ read_at: "2026-09-01T00:00:00Z" })] });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByText("jarvis's run finished.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Mark all read" })).toBeVisible();
  });

  it("marks everything read on request", async () => {
    useUnreadNotificationCountMock.mockReturnValue({ count: 1, approximate: false });
    const markAllRead = vi.fn().mockResolvedValue(undefined);
    renderBell("row", { notifications: [notification()], markAllRead });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Mark all read" }));

    expect(markAllRead).toHaveBeenCalledOnce();
  });

  it("does not raise an unhandled rejection when marking read fails", async () => {
    // A row the read-time gate has since hidden, or a dropped connection -
    // this is fire-and-forget from the row's own click, so a rejection must
    // not escape as an unhandled one.
    const markRead = vi.fn().mockRejectedValue(new Error("gone"));
    renderBell("row", { notifications: [notification()], markRead });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));
    await userEvent.click(await screen.findByText("jarvis's run finished."));

    expect(markRead).toHaveBeenCalledWith("n1");
  });

  it("opens a row's destination as a sub-route of the console", async () => {
    // The href is what decides whether the click swaps the page under the
    // layout or fetches a whole new document - `next/link` and a plain anchor
    // both render an `<a>`, so the shape of the destination is the assertion.
    renderBell("row", {
      notifications: [notification({ context_url: "/agents/a1?org=o1" })],
    });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByRole("link", { name: /run finished/ })).toHaveAttribute(
      "href",
      "/agents/a1?org=o1",
    );
  });

  it("still opens a row written before the column held a path", async () => {
    // Nothing migrates those rows; they carry an origin, reload the document
    // as they always did, and age out with the retention sweep.
    renderBell("row", {
      notifications: [notification({ context_url: "https://app.example.com/agents/a1" })],
    });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findByRole("link", { name: /run finished/ })).toHaveAttribute(
      "href",
      "https://app.example.com/agents/a1",
    );
  });

  it("closes the popover when a row is opened", async () => {
    // The bell is in the persistent dashboard layout, so a sub-route
    // navigation does not unmount it: the panel would otherwise sit open over
    // the page it just opened, and a row pointing at the page already on
    // screen would read as a click that did nothing.
    const markRead = vi.fn().mockResolvedValue(undefined);
    renderBell("row", {
      notifications: [notification({ context_url: "/agents/a1?org=o1" })],
      markRead,
    });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));
    await userEvent.click(await screen.findByRole("link", { name: /run finished/ }));

    expect(markRead).toHaveBeenCalledWith("n1");
    expect(screen.queryByRole("heading", { name: "Notifications" })).toBeNull();
  });

  it("folds back-to-back repeats into one row, read and dismissed together", async () => {
    const markRead = vi.fn().mockResolvedValue(undefined);
    const dismiss = vi.fn().mockResolvedValue(undefined);
    const changed = (id: string) =>
      notification({
        id,
        event_type: "configuration_changed",
        summary: "The deployment's settings were updated.",
      });
    renderBell("row", {
      notifications: [changed("a"), changed("b"), changed("c"), notification({ id: "d" })],
      markRead,
      dismiss,
    });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));

    expect(await screen.findAllByText("The deployment's settings were updated.")).toHaveLength(1);
    expect(screen.getByLabelText("Repeated 3 times")).toHaveTextContent("×3");
    expect(screen.getByText("jarvis's run finished.")).toBeVisible();

    await userEvent.click(screen.getByText("The deployment's settings were updated."));
    expect(markRead.mock.calls.map(([id]) => id)).toEqual(["a", "b", "c"]);

    await userEvent.click(screen.getAllByRole("button", { name: "Dismiss" })[0]!);
    expect(dismiss.mock.calls.map(([id]) => id)).toEqual(["a", "b", "c"]);
  });

  it("offers to load more once there is a next page", async () => {
    const loadMore = vi.fn();
    renderBell("row", { notifications: [notification()], hasMore: true, loadMore });

    await userEvent.click(screen.getByRole("button", { name: /Notifications/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Load more" }));

    expect(loadMore).toHaveBeenCalledOnce();
  });
});
