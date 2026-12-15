import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import NotificationsSettingsPage from "./page";
import { apiClient } from "@/lib/api-client";
import type { User } from "@/types";
import type { NotificationPreference } from "@/lib/notification-preferences-api";
import { presetPairs } from "@/components/settings/notification-event-catalog";

/**
 * The guard for a page that once lied.
 *
 * `/settings/notifications` used to offer four toggles that saved to
 * `localStorage`, which no sender ever read. The toggles are back, but each
 * one now writes a `notify_*` column through PATCH `/users/me` that
 * `NotificationService` consults before sending - so what this file pins is
 * the page's half of that contract: a switch renders the stored value, a flip
 * sends exactly one field to the server, and nothing touches `localStorage`.
 *
 * The second section (#1598, Decision 4) is the same contract one layer up:
 * `useNotificationPreferences` is mocked here rather than exercised for real
 * - its own wiring to `GET`/`PATCH /notifications/preferences` is
 * `use-notification-preferences.test.ts`'s job - so what this file pins for
 * it is that the page renders exactly the togglable pairs the
 * backend's `_TOGGLABLE_PAIRS` produces, in the shape the hook hands back.
 */

vi.mock("@/lib/api-client", () => ({
  apiClient: { patch: vi.fn() },
  ApiError: class ApiError extends Error {},
}));

vi.mock("sonner", () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}));

vi.mock("@/components/settings/notification-routes", () => ({ NotificationRoutes: () => null }));

const setUser = vi.fn();
const setPreference = vi.fn();
const applyPreset = vi.fn();
const retryPreferences = vi.fn();
let currentUser: Partial<User>;
let currentPreferences: NotificationPreference[];
let preferencesLoading: boolean;
let preferencesError: string | null;

vi.mock("@/hooks", () => ({
  useAuth: () => ({ user: currentUser }),
  useNotificationPreferences: () => ({
    preferences: currentPreferences,
    isLoading: preferencesLoading,
    error: preferencesError,
    isEnabled: (eventType: string, channel: string) => {
      const stored = currentPreferences.find(
        (p) => p.event_type === eventType && p.channel === channel,
      );
      return stored?.enabled ?? true;
    },
    setPreference,
    applyPreset,
    setChannel: vi.fn(),
    restore: vi.fn(),
    channelSummary: (channel: string) => {
      const pairs = currentPreferences.filter((p) => p.channel === channel);
      return { on: pairs.filter((p) => p.enabled).length, total: pairs.length };
    },
    retry: retryPreferences,
  }),
}));

vi.mock("@/stores", () => ({
  useAuthStore: () => ({ setUser }),
}));

function makeUser(overrides: Partial<User> = {}): Partial<User> {
  return {
    id: "u-1",
    email: "owner@acme.test",
    is_active: true,
    created_at: "2026-01-01T00:00:00Z",
    notify_budget_alerts: true,
    notify_approval_requests: true,
    notify_usage_reports: true,
    ...overrides,
  };
}

/** The event-by-channel switches sit behind the "Custom" preset. */
async function customize() {
  await userEvent.click(screen.getByRole("radio", { name: "Custom" }));
}

describe("the notifications settings page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    currentUser = makeUser();
    currentPreferences = [];
    preferencesLoading = false;
    preferencesError = null;
  });

  it("offers one legacy switch per email PATCH /users/me still gates", () => {
    render(<NotificationsSettingsPage />);

    // Mirrors NotificationService: budget_exceeded, approval_requested,
    // usage_report - each event's *email* channel, unchanged by Decision 4.
    // A fourth switch here means a sender was added without wiring its
    // preference, or a toggle was invented without a sender.
    expect(screen.getByRole("switch", { name: "Budget alerts" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Approval requests" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Usage reports" })).toBeInTheDocument();
  });

  it("announces each email switch with the run that triggers it", () => {
    render(<NotificationsSettingsPage />);

    expect(screen.getByRole("switch", { name: "Budget alerts" })).toHaveAccessibleDescription(
      "An agent run stops because a spending limit was reached.",
    );
  });

  it("folds the emails nobody can switch off into a card of their own", async () => {
    render(<NotificationsSettingsPage />);

    const toggle = screen.getByRole("button", { name: "Always sent" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByText(
        "Once, when your account is created - and again for each sign-in link you request.",
      ),
    ).toBeVisible();
  });

  it("offers exactly the togglable pairs the backend produces", async () => {
    render(<NotificationsSettingsPage />);
    await customize();
    const available = new Set<string>();
    while (true) {
      for (const item of screen.getAllByRole("switch"))
        available.add(item.getAttribute("aria-label") ?? "");
      const next = screen.getByRole("button", { name: "Next page" });
      if (next.hasAttribute("disabled")) break;
      await userEvent.click(next);
    }

    // In-app for each of 39 events; push and the selected chat channel for all but the inbox-only one; email for all but that one and the four with legacy columns; plus the three agent-activity email switches in the card above.
    expect(available.has("Run completed - In-app")).toBe(true);
    expect(available.has("Run completed - Email")).toBe(true);
    expect(available.has("Per-agent usage report - In-app")).toBe(true);
    expect(available.has("Per-agent usage report - Email")).toBe(false);
    expect(available.has("App updated - Email")).toBe(true);
    expect(available.has("Shared with you or your group - Email")).toBe(true);
    expect(available.has("Department budget at 80% - Email")).toBe(true);
    expect(available.has("MCP server not answering - Email")).toBe(true);
    expect(available.has("MCP server answering again - In-app")).toBe(true);
    expect(available.has("Workflow notifications - Email")).toBe(true);
    expect(available.has("Workflow log alerts - In-app")).toBe(true);
    expect(available.has("Workflow log alerts - Email")).toBe(true);
    expect(available.has("Page ownership changes - In-app")).toBe(true);
    expect(available.has("Page requests - In-app")).toBe(true);
    expect(available.has("Reported messages - Push")).toBe(true);
    expect(available.has("Page requests - Email")).toBe(true);
    expect(available.has("Run completed - Push")).toBe(true);
    expect(available.has("Per-agent usage report - Push")).toBe(true);
    expect(available.has("Suggestions for you - Email")).toBe(true);
    expect(available.has("A capability asked for - In-app")).toBe(true);
    expect(available.has("Findings from your watches - In-app")).toBe(true);
    for (const event of [
      "An eval suite failed",
      "A promotion went past its evals",
      "A change went live for your agent",
    ]) {
      expect(available.has(`${event} - Email`)).toBe(true);
    }
    for (const event of [
      "Test finished",
      "Test questions ready",
      "Improvement session finished",
      "Suite result re-evaluated",
      "An eval suite failed",
      "A promotion went past its evals",
      "A change went live for your agent",
    ]) {
      expect(available.has(`${event} - Push`)).toBe(true);
    }
    for (const event of [
      "Workflow notifications",
      "Workflow log alerts",
      "Page ownership changes",
      "Page requests",
    ]) {
      expect(available.has(`${event} - Push`)).toBe(true);
    }
    for (const event of ["Binding requests", "Binding decisions"]) {
      for (const channel of ["In-app", "Email", "Push"]) {
        expect(available.has(`${event} - ${channel}`)).toBe(true);
      }
    }
    expect(available.has("Mentions - In-app")).toBe(true);
    for (const channel of ["In-app", "Email", "Push"]) {
      expect(available.has(`Unused API keys - ${channel}`)).toBe(true);
      expect(available.has(`Planned housekeeping pauses - ${channel}`)).toBe(true);
    }
    expect(available.has("Weekly housekeeping digest - In-app")).toBe(true);
    expect(available.has("Weekly housekeeping digest - Email")).toBe(true);
    expect(available.has("Weekly housekeeping digest - Push")).toBe(false);
    expect(available.has("Routines archived with their agent - In-app")).toBe(true);
    expect(available.has("Routines archived with their agent - Email")).toBe(false);
    expect(
      [...available].filter((label) => label.startsWith("Memory deadline changes - ")),
    ).toEqual(["Memory deadline changes - In-app"]);
    for (const channel of ["In-app", "Email", "Push", "Slack"]) {
      expect(available.has(`Workflow approvals and questions - ${channel}`)).toBe(true);
    }
    for (const channel of ["In-app", "Email", "Push"]) {
      expect(available.has(`Cells to review - ${channel}`)).toBe(true);
    }
    for (const channel of ["In-app", "Email", "Push", "Slack"]) {
      expect(available.has(`Members who stopped acting - ${channel}`)).toBe(true);
      expect(available.has(`Ownership changes - ${channel}`)).toBe(true);
    }
    expect(available.size).toBe(157);
  });

  it("renders the stored preference, not a hardcoded on", () => {
    currentUser = makeUser({ notify_usage_reports: false });
    render(<NotificationsSettingsPage />);

    expect(screen.getByRole("switch", { name: "Usage reports" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Budget alerts" })).toBeChecked();
  });

  it("treats a user from before the columns existed as subscribed", () => {
    // A persisted auth store can hold a user shape that predates the
    // preferences; absent must read as the server default, which is true.
    currentUser = makeUser({
      notify_budget_alerts: undefined,
      notify_approval_requests: undefined,
      notify_usage_reports: undefined,
    });
    render(<NotificationsSettingsPage />);

    for (const toggle of screen.getAllByRole("switch")) {
      expect(toggle).toBeChecked();
    }
  });

  it("saves a flip to the server and keeps the response as the new user", async () => {
    const updated = makeUser({ notify_budget_alerts: false });
    vi.mocked(apiClient.patch).mockResolvedValue(updated);
    render(<NotificationsSettingsPage />);

    await userEvent.click(screen.getByRole("switch", { name: "Budget alerts" }));

    // Exactly one field: a PATCH that re-sends the whole user would silently
    // overwrite whatever another tab changed in the meantime.
    expect(apiClient.patch).toHaveBeenCalledWith("/users/me", { notify_budget_alerts: false });
    await waitFor(() => expect(setUser).toHaveBeenCalledWith(updated));
  });

  it("keeps the old state when the save fails", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(new Error("network down"));
    render(<NotificationsSettingsPage />);

    await userEvent.click(screen.getByRole("switch", { name: "Usage reports" }));

    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    expect(setUser).not.toHaveBeenCalled();
    expect(screen.getByRole("switch", { name: "Usage reports" })).toBeChecked();
  });

  it("writes nothing to local storage", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(makeUser());
    render(<NotificationsSettingsPage />);

    await userEvent.click(screen.getByRole("switch", { name: "Budget alerts" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());

    // The original bug: preferences that lived and died in the browser.
    expect(localStorage.length).toBe(0);
  });

  it("renders a stored preference rather than the unset default", () => {
    currentPreferences = [{ event_type: "run_failed", channel: "email", enabled: false }];
    render(<NotificationsSettingsPage />);

    expect(screen.getByRole("switch", { name: "Run failed - Email" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Run failed - In-app" })).toBeChecked();
  });

  it("leads with a preset and keeps the per-event switches behind Custom", async () => {
    applyPreset.mockResolvedValue(undefined);
    render(<NotificationsSettingsPage />);

    // Nothing stored means every pair is on: that is the "Everything" preset.
    expect(screen.getByRole("radio", { name: "Everything" })).toBeChecked();
    expect(screen.queryByRole("switch", { name: "Run completed - In-app" })).toBeNull();

    await userEvent.click(screen.getByRole("radio", { name: "What needs me" }));
    expect(applyPreset).toHaveBeenCalledWith(presetPairs("important"));

    await customize();
    expect(screen.getByRole("switch", { name: "Run completed - In-app" })).toBeInTheDocument();
  });

  it("flipping a preference switch calls setPreference with the pair and the new value", async () => {
    setPreference.mockResolvedValue(undefined);
    render(<NotificationsSettingsPage />);
    await customize();

    await userEvent.click(screen.getByRole("switch", { name: "Run completed - In-app" }));

    expect(setPreference).toHaveBeenCalledWith("run_completed", "in_app", false);
  });

  it("shows no preference switch, fabricating no value, when the list failed to load", () => {
    preferencesError = "Not authenticated";
    render(<NotificationsSettingsPage />);

    // Every unset pair reads as enabled by default - true only for a
    // successful, empty read. Rendering the switches here would present
    // every one of them as on regardless of what is actually saved.
    expect(screen.queryByRole("switch", { name: "Run completed - In-app" })).toBeNull();
    expect(screen.getByText("Not authenticated")).toBeInTheDocument();
    // The first section answers to `user`, not this hook, and still works.
    expect(screen.getByRole("switch", { name: "Budget alerts" })).toBeInTheDocument();
  });

  it("shows placeholders instead of invented preference values while loading", () => {
    preferencesLoading = true;
    render(<NotificationsSettingsPage />);

    expect(
      screen.queryByRole("switch", { name: "Run completed - In-app" }),
    ).not.toBeInTheDocument();
    // The legacy switches above answer to their own `saving` state, not this
    // one - they must not go dark for a request they have nothing to do with.
    expect(screen.getByRole("switch", { name: "Budget alerts" })).not.toBeDisabled();
  });

  it("still names every email that cannot be switched off", () => {
    render(<NotificationsSettingsPage />);

    // Mirrors the senders on EmailService: welcome (also used for the sign-in
    // link), password reset and organization invitation.
    expect(screen.getByText("Welcome")).toBeInTheDocument();
    expect(screen.getByText("Password reset")).toBeInTheDocument();
    expect(screen.getByText("Organization invitation")).toBeInTheDocument();
  });

  it("claims no category this deployment has no sender for", () => {
    render(<NotificationsSettingsPage />);

    // The four categories the page used to meter, none of which had a sender.
    for (const absent of [
      /^Billing$/,
      /^Team activity$/,
      /^Security alerts$/,
      /^Product updates$/,
    ]) {
      expect(screen.queryByText(absent)).toBeNull();
    }
  });

  it("searches all pages and resets to the first after an unmatched search", async () => {
    render(<NotificationsSettingsPage />);
    await customize();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.queryByRole("switch", { name: "Run completed - Email" })).not.toBeInTheDocument();
    const search = screen.getByPlaceholderText("Find notifications…");
    await userEvent.type(search, "no-such-event");
    expect(screen.getByText("No matching notifications")).toBeInTheDocument();
    const [clear] = screen.getAllByRole("button", { name: "Clear search" });
    if (!clear) throw new Error("Missing search reset");
    await userEvent.click(clear);
    expect(screen.getByRole("switch", { name: "Run completed - Email" })).toBeInTheDocument();
  });

  it("retries a failed read and then shows the server's disabled preference", async () => {
    preferencesError = "Read refused";
    const view = render(<NotificationsSettingsPage />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retryPreferences).toHaveBeenCalledOnce();
    preferencesError = null;
    currentPreferences = [{ event_type: "run_completed", channel: "email", enabled: false }];
    view.rerender(<NotificationsSettingsPage />);
    expect(screen.getByRole("switch", { name: "Run completed - Email" })).not.toBeChecked();
  });

  it("keeps a pending chat write on its original channel and unlocks after refusal", async () => {
    const held = Promise.withResolvers<void>();
    setPreference.mockReturnValueOnce(held.promise);
    render(<NotificationsSettingsPage />);
    await customize();
    await userEvent.click(screen.getByRole("switch", { name: "Run completed - Slack" }));
    expect(screen.getByRole("switch", { name: "Run completed - Slack" })).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Run completed - Email" })).toBeEnabled();
    await userEvent.click(screen.getByRole("combobox", { name: "Chat channel preferences" }));
    await userEvent.click(screen.getByRole("option", { name: "Mattermost" }));
    expect(screen.getByRole("switch", { name: "Run completed - Mattermost" })).toBeEnabled();
    held.reject(new Error("refused"));
    await waitFor(() =>
      expect(setPreference).toHaveBeenCalledWith("run_completed", "slack", false),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "Chat channel preferences" }));
    await userEvent.click(screen.getByRole("option", { name: "Slack" }));
    await waitFor(() =>
      expect(screen.getByRole("switch", { name: "Run completed - Slack" })).toBeEnabled(),
    );
    expect(screen.getByRole("switch", { name: "Run completed - Slack" })).toBeChecked();
  });

  it("offers both channels for improvement completion and reviewed suite verdicts", async () => {
    setPreference.mockResolvedValue(undefined);
    render(<NotificationsSettingsPage />);
    await customize();
    await userEvent.type(
      screen.getByPlaceholderText("Find notifications…"),
      "Improvement session finished",
    );
    expect(
      screen.getByRole("switch", { name: "Improvement session finished - Email" }),
    ).toBeInTheDocument();
    await userEvent.clear(screen.getByPlaceholderText("Find notifications…"));
    await userEvent.type(
      screen.getByPlaceholderText("Find notifications…"),
      "Suite result re-evaluated",
    );
    await userEvent.click(
      screen.getByRole("switch", { name: "Suite result re-evaluated - In-app" }),
    );
    await waitFor(() =>
      expect(setPreference).toHaveBeenCalledWith("eval_suite_reevaluated", "in_app", false),
    );
  });
});

it("selects event preferences independently for each supported chat channel", async () => {
  currentUser = makeUser();
  currentPreferences = [];
  preferencesError = null;
  preferencesLoading = false;
  render(<NotificationsSettingsPage />);
  await customize();
  await userEvent.click(screen.getByRole("combobox", { name: "Chat channel preferences" }));
  await userEvent.click(await screen.findByRole("option", { name: "Telegram" }));
  expect(screen.queryByRole("switch", { name: "Run completed - Slack" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("switch", { name: "Run completed - Telegram" }));
  expect(setPreference).toHaveBeenLastCalledWith("run_completed", "telegram", false);
});

vi.mock("@/components/phone/phone-settings", () => ({ PhoneSettings: () => null }));
