import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { toast } from "sonner";

import type {
  NotificationChannel,
  NotificationPreference,
} from "@/lib/notification-preferences-api";
import { scrollWithin } from "@/lib/scroll-within";
import { PREFERENCE_EVENTS, presetPairs } from "./notification-event-catalog";
import { NotificationEventPreferences } from "./notification-event-preferences";

const state = vi.hoisted(() => ({
  loading: true,
  preferences: [] as NotificationPreference[],
  setPreference: vi.fn(),
  setChannel: vi.fn(),
  restore: vi.fn(),
  applyPreset: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/lib/scroll-within", () => ({ scrollWithin: vi.fn() }));
vi.mock("@/hooks", () => ({
  useNotificationPreferences: () => ({
    preferences: state.preferences,
    isEnabled: (eventType: string, channel: string) =>
      state.preferences.find((p) => p.event_type === eventType && p.channel === channel)?.enabled ??
      true,
    setPreference: state.setPreference,
    setChannel: state.setChannel,
    restore: state.restore,
    applyPreset: state.applyPreset,
    channelSummary: (channel: string) => {
      const pairs = state.preferences.filter((p) => p.channel === channel);
      return { on: pairs.filter((p) => p.enabled).length, total: pairs.length };
    },
    isLoading: state.loading,
    error: null,
    retry: vi.fn(),
  }),
}));

const CHANNELS: NotificationChannel[] = ["in_app", "email", "push", "slack", "telegram"];

function everyPair(overrides: Record<string, boolean> = {}): NotificationPreference[] {
  return PREFERENCE_EVENTS.flatMap((event) =>
    CHANNELS.map((channel) => ({
      event_type: event.eventType,
      channel,
      enabled: overrides[`${event.eventType}:${channel}`] ?? true,
    })),
  );
}

/** What the real hook does with the server's list: the changed pairs, their old values returned. */
function applyChannel(channel: NotificationChannel, enabled: boolean): NotificationPreference[] {
  const changed = state.preferences.filter((p) => p.channel === channel && p.enabled !== enabled);
  state.preferences = state.preferences.map((p) => (p.channel === channel ? { ...p, enabled } : p));
  return changed;
}

/** The Undo button of the first success toast, as the toast library would call it. */
function undoAction(): { onClick: () => void; kept: ReturnType<typeof vi.fn> } {
  const options = vi.mocked(toast.success).mock.calls[0]?.[1];
  const action = options?.action;
  if (!action || typeof action !== "object" || !("onClick" in action))
    throw new Error("Missing undo");
  const kept = vi.fn();
  return { onClick: () => action.onClick({ preventDefault: kept } as never), kept };
}

beforeEach(() => {
  vi.clearAllMocks();
  state.loading = false;
  state.preferences = everyPair();
  state.setChannel.mockImplementation(async (channel: NotificationChannel, enabled: boolean) =>
    applyChannel(channel, enabled),
  );
  state.restore.mockResolvedValue(undefined);
  state.setPreference.mockResolvedValue(undefined);
});

/** The card with its event-by-channel switches open, as **Custom** opens them. */
function renderCustom() {
  const view = render(<NotificationEventPreferences />);
  fireEvent.click(screen.getByRole("radio", { name: "Custom" }));
  return view;
}

it("claims no preset until the stored preferences have loaded", async () => {
  state.loading = true;
  state.preferences = [];
  const { rerender } = render(<NotificationEventPreferences />);
  for (const radio of screen.getAllByRole("radio")) expect(radio).not.toBeChecked();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  state.loading = false;
  state.preferences = everyPair();
  rerender(<NotificationEventPreferences />);
  expect(screen.getByRole("radio", { name: "Everything" })).toBeChecked();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("radio", { name: "Custom" }));
  expect(screen.getAllByRole("switch").length).toBeGreaterThan(0);
});

it("applies a preset in one request", async () => {
  state.applyPreset.mockResolvedValue(undefined);
  render(<NotificationEventPreferences />);
  await userEvent.click(screen.getByRole("radio", { name: "What needs me" }));
  expect(state.applyPreset).toHaveBeenCalledWith(presetPairs("important"));
});

it("offers an inbox-only event no other channel", async () => {
  renderCustom();
  await userEvent.type(screen.getByPlaceholderText("Find notifications…"), "deadline");
  const row = screen.getByRole("listitem", { name: "Memory deadline changes" });
  expect(within(row).getAllByRole("switch")).toHaveLength(1);
});

it("shows each column's state on its trigger: all on, some on, all off", () => {
  state.preferences = everyPair({
    "run_completed:email": false,
    ...Object.fromEntries(PREFERENCE_EVENTS.map((e) => [`${e.eventType}:push`, false])),
  });
  renderCustom();
  const total = PREFERENCE_EVENTS.length;

  const inApp = screen.getByRole("button", { name: `In-app: All on` });
  const email = screen.getByRole("button", { name: `Email: ${total - 1} of ${total} on` });
  const push = screen.getByRole("button", { name: "Push: All off" });
  expect(inApp).toHaveAttribute("data-summary", "all");
  expect(email).toHaveAttribute("data-summary", "mixed");
  expect(push).toHaveAttribute("data-summary", "none");
  expect(screen.getByRole("button", { name: `Slack: All on` })).toBeInTheDocument();
});

it("turns a column off for every event, rows on other pages included", async () => {
  renderCustom();

  await userEvent.click(screen.getByRole("button", { name: /^Email: All on/ }));
  expect(screen.getByText("All on")).toBeInTheDocument();
  expect(screen.getByRole("menuitem", { name: "Turn on for all events" })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));

  expect(state.setChannel).toHaveBeenCalledTimes(1);
  expect(state.setChannel).toHaveBeenCalledWith("email", false);
  await waitFor(() =>
    expect(screen.getByRole("button", { name: /^Email: All off/ })).toHaveAttribute(
      "data-summary",
      "none",
    ),
  );
  expect(toast.success).toHaveBeenCalledWith(
    `Email turned off for ${PREFERENCE_EVENTS.length} events`,
    expect.objectContaining({ action: expect.objectContaining({ label: "Undo" }) }),
  );
  await userEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(screen.getAllByRole("switch", { name: /- Email$/ })[0]).not.toBeChecked();
});

it("disables the item that would change nothing", async () => {
  state.preferences = everyPair(
    Object.fromEntries(PREFERENCE_EVENTS.map((e) => [`${e.eventType}:push`, false])),
  );
  renderCustom();

  await userEvent.click(screen.getByRole("button", { name: /^Push:/ }));

  expect(screen.getByRole("menuitem", { name: "Turn off for all events" })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  expect(screen.getByRole("menuitem", { name: "Turn on for all events" })).not.toHaveAttribute(
    "aria-disabled",
  );
});

it("acts on the chat platform that is selected, and only that one", async () => {
  renderCustom();
  await userEvent.click(screen.getByRole("combobox", { name: "Chat channel preferences" }));
  await userEvent.click(screen.getByRole("option", { name: "Telegram" }));

  await userEvent.click(screen.getByRole("button", { name: /^Telegram:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));

  expect(state.setChannel).toHaveBeenCalledWith("telegram", false);
  expect(state.setChannel).toHaveBeenCalledTimes(1);
  expect(toast.success).toHaveBeenCalledWith(
    `Telegram turned off for ${PREFERENCE_EVENTS.length} events`,
    expect.anything(),
  );
});

it("undoes a column change with only the pairs it changed, at their old values", async () => {
  state.preferences = everyPair({ "run_completed:email": false });
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn on for all events" }));
  const action = undoAction();
  expect(vi.mocked(toast.success).mock.calls[0]?.[0]).toBe("Email turned on for 1 event");

  action.onClick();

  await waitFor(() =>
    expect(state.restore).toHaveBeenCalledWith([
      { event_type: "run_completed", channel: "email", enabled: false },
    ]),
  );
});

it("says so and keeps the switches when the undo is refused", async () => {
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));
  const action = undoAction();
  state.restore.mockRejectedValue(new Error("Refused"));

  action.onClick();

  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Refused"));
});

it("shows the failure and leaves the column as it was when the change is refused", async () => {
  state.setChannel.mockRejectedValue(new Error("Refused"));
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));

  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Refused"));
  expect(toast.success).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /^Email: All on/ })).toBeEnabled();
});

it("says nothing about success when nothing changed", async () => {
  state.setChannel.mockResolvedValue([]);
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));

  await waitFor(() => expect(state.setChannel).toHaveBeenCalled());
  expect(toast.success).not.toHaveBeenCalled();
});

it("locks a column while one of its switches is saving, and only that column", async () => {
  const held = Promise.withResolvers<void>();
  state.setPreference.mockReturnValueOnce(held.promise);
  renderCustom();

  await userEvent.click(screen.getByRole("switch", { name: "Run completed - Email" }));

  expect(screen.getByRole("button", { name: /^Email:/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: /^Push:/ })).toBeEnabled();
  held.resolve();
  await waitFor(() => expect(screen.getByRole("button", { name: /^Email:/ })).toBeEnabled());
});

it("offers no preset while a switch is still saving, so the switch cannot land after it", async () => {
  const held = Promise.withResolvers<void>();
  state.setPreference.mockReturnValueOnce(held.promise);
  renderCustom();

  await userEvent.click(screen.getByRole("switch", { name: "Run completed - Email" }));

  expect(screen.getByRole("radio", { name: "What needs me" })).toBeDisabled();
  held.resolve();
  await waitFor(() => expect(screen.getByRole("radio", { name: "What needs me" })).toBeEnabled());
});

it("locks the column's menu and switches while its change is on the way", async () => {
  const held = Promise.withResolvers<NotificationPreference[]>();
  state.setChannel.mockReturnValueOnce(held.promise);
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));

  expect(screen.getByRole("button", { name: /^Email:/ })).toBeDisabled();
  expect(screen.getByRole("switch", { name: "Run completed - Email" })).toBeDisabled();
  expect(screen.getByRole("switch", { name: "Run completed - Push" })).toBeEnabled();
  held.resolve([]);
  await waitFor(() => expect(screen.getByRole("button", { name: /^Email:/ })).toBeEnabled());
  expect(screen.getByRole("switch", { name: "Run completed - Email" })).toBeEnabled();
});

it("locks the column while its undo is on the way", async () => {
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn off for all events" }));
  const action = undoAction();
  const held = Promise.withResolvers<void>();
  state.restore.mockReturnValueOnce(held.promise);

  action.onClick();

  await waitFor(() => expect(screen.getByRole("button", { name: /^Email:/ })).toBeDisabled());
  held.resolve();
  await waitFor(() => expect(screen.getByRole("button", { name: /^Email:/ })).toBeEnabled());
});

it("notes which alerts no switch can turn off", () => {
  renderCustom();

  expect(screen.getByText(/always (arrive|reach)/)).toBeInTheDocument();
});

function framed(top: number, mainTop: number) {
  const view = render(
    <main>
      <NotificationEventPreferences />
    </main>,
  );
  fireEvent.click(screen.getByRole("radio", { name: "Custom" }));
  const card = view.container.querySelector<HTMLElement>('[data-slot="settings-card"]');
  const main = view.container.querySelector("main");
  if (!card || !main) throw new Error("Missing card");
  card.getBoundingClientRect = () => ({ top }) as DOMRect;
  main.getBoundingClientRect = () => ({ top: mainTop }) as DOMRect;
  return card;
}

it("does not scroll on a page change while the card's top is in view", async () => {
  framed(80, 0);

  await userEvent.click(screen.getByRole("button", { name: "Next page" }));

  expect(scrollWithin).not.toHaveBeenCalled();
});

it("brings the card, not the list, to the top of the page when it has scrolled above", async () => {
  const card = framed(-200, 0);

  await userEvent.click(screen.getByRole("button", { name: "Next page" }));

  expect(scrollWithin).toHaveBeenCalledWith(card, "start", expect.stringMatching(/auto|smooth/));
});

it("does not scroll on a page change outside a scrolling page", async () => {
  renderCustom();

  await userEvent.click(screen.getByRole("button", { name: "Next page" }));

  expect(scrollWithin).not.toHaveBeenCalled();
});

it("renders one whole-column menu per channel inside the card", () => {
  renderCustom();
  const card = document.querySelector<HTMLElement>('[data-slot="settings-card"]');
  if (!card) throw new Error("Missing card");
  expect(within(card).getAllByRole("button", { name: /: All on$/ })).toHaveLength(4);
});

it("keeps the undo for later while one of the column's switches is saving", async () => {
  state.preferences = everyPair({ "run_completed:email": false });
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn on for all events" }));
  const action = undoAction();
  const held = Promise.withResolvers<void>();
  state.setPreference.mockReturnValueOnce(held.promise);
  await userEvent.click(screen.getByRole("switch", { name: "Run failed - Email" }));

  action.onClick();

  expect(state.restore).not.toHaveBeenCalled();
  expect(action.kept).toHaveBeenCalled();
  held.resolve();
  await waitFor(() => expect(screen.getByRole("button", { name: /^Email:/ })).toBeEnabled());

  action.onClick();

  await waitFor(() => expect(state.restore).toHaveBeenCalledTimes(1));
});

it("sends one undo when it is clicked twice", async () => {
  state.preferences = everyPair({ "run_completed:email": false });
  const held = Promise.withResolvers<void>();
  state.restore.mockReturnValueOnce(held.promise);
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn on for all events" }));
  const action = undoAction();

  action.onClick();
  action.onClick();

  expect(state.restore).toHaveBeenCalledTimes(1);
  held.resolve();
  await waitFor(() => expect(screen.getByRole("button", { name: /^Email:/ })).toBeEnabled());
});

it("keeps the undo for later while a preset is saving, so the preset cannot land after it", async () => {
  state.preferences = everyPair({ "run_completed:email": false });
  renderCustom();
  await userEvent.click(screen.getByRole("button", { name: /^Email:/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Turn on for all events" }));
  const action = undoAction();
  const held = Promise.withResolvers<void>();
  state.applyPreset.mockReturnValueOnce(held.promise);
  await userEvent.click(screen.getByRole("radio", { name: "What needs me" }));

  action.onClick();

  expect(state.restore).not.toHaveBeenCalled();
  expect(action.kept).toHaveBeenCalled();
  held.resolve();
  await waitFor(() => expect(screen.getByRole("radio", { name: "Custom" })).toBeEnabled());

  action.onClick();

  await waitFor(() => expect(state.restore).toHaveBeenCalledTimes(1));
});
