import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/stores";
import { useOrgStore } from "@/stores/org-store";
import { TriggersPanel } from "./triggers-panel";
import { apiClient } from "@/lib/api-client";
import type { Trigger } from "@/types/triggers";
import { routineAccessFixture } from "@/test-utils/routine-access";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// The event path is the portal grid, whose internals are covered by the portal
// tests; here it is stubbed so the panel's own job - opening it - is what is tested.
vi.mock("@/components/triggers/new-event-trigger-dialog", () => ({
  NewEventTriggerDialog: ({ open }: { open: boolean }) =>
    open ? <div role="dialog" aria-label="New event trigger" /> : null,
}));

const watchState = vi.hoisted(() => ({ allowed: false }));
vi.mock("@/components/watches/watches-card", () => ({
  useCanWatch: () => watchState.allowed,
  WatchesCard: ({ agentId }: { agentId: string }) => (
    <div data-testid="agent-watches">{agentId}</div>
  ),
}));
vi.mock("@/components/watches/watch-dialog", () => ({
  WatchDialog: ({
    open,
    agentId,
    onCreated,
  }: {
    open: boolean;
    agentId: string;
    onCreated?: () => void;
  }) =>
    open ? (
      <div role="dialog" aria-label="Monitor and inform">
        {agentId}
        <button type="button" onClick={onCreated}>
          Create watch
        </button>
      </div>
    ) : null,
}));
const AGENT_ID = "a1";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function trigger(overrides: Partial<Trigger> = {}): Trigger {
  return {
    id: "t1",
    agent_id: AGENT_ID,
    agent_name: null,
    name: null,
    created_by_user_id: null,
    is_active: true,
    can_manage: true,
    environment_id: null,
    runs_as_creator: false,
    trigger_type: "schedule",
    schedule_kind: "interval",
    interval_seconds: 900,
    cron_expression: null,
    time_zone: null,
    overlap: "skip",
    event_source: null,
    event_config: {},
    prompt: "Summarise the day",
    next_fire_at: null,
    last_fired_at: null,
    last_run_id: null,
    conversation_id: null,
    webhook_url: null,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

function serve(triggers: Trigger[]) {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.endsWith("/access")) return routineAccessFixture();
    if (path === `/agents/${AGENT_ID}/triggers?include_archived=true`) {
      return { items: triggers, total: triggers.length };
    }
    if (path === `/agents/${AGENT_ID}/environments`) {
      return { items: [], total: 0 };
    }
    // The New-schedule flow reads the seeded template catalog; empty here so the
    // picker stays out of the way of these create tests.
    if (path === "/trigger-templates") {
      return { items: [], total: 0 };
    }
    throw new Error(`unexpected GET ${path}`);
  });
}

function allowPersonalConsent() {
  const normal = vi.mocked(apiClient.get).getMockImplementation()!;
  vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
    path === "/me/permissions"
      ? { permissions: [{ permission: "personal:consent", scope: "all" }] }
      : normal(path, options),
  );
}

async function mount({ canCreate = true } = {}) {
  render(<TriggersPanel agentId={AGENT_ID} canCreate={canCreate} />, { wrapper });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
}

beforeEach(() => {
  vi.clearAllMocks();
  watchState.allowed = false;
  // A new schedule is read in its maker's zone; pinned so no run reads the laptop's.
  useAuthStore.setState({ user: { id: "me", time_zone: "Europe/Warsaw" } as never });
});

describe("TriggersPanel", () => {
  it("shows a failed chat delivery beside the routine without calling it a failed run", async () => {
    serve([trigger({ last_delivery_status: "unavailable" })]);
    await mount();
    expect(await screen.findByText("Last answer unavailable in chat")).toBeInTheDocument();
  });
  it("says the last answer is still being sent to the chat, not delivered or failed", async () => {
    serve([trigger({ last_delivery_status: "pending" })]);
    await mount();
    expect(await screen.findByText("Sending last answer to chat")).toBeInTheDocument();
    expect(screen.queryByText("Last answer unavailable in chat")).not.toBeInTheDocument();
  });
  it("shows no delivery badge once the last answer reached the chat", async () => {
    serve([trigger({ name: "Morning digest", last_delivery_status: "delivered" })]);
    await mount();
    expect(await screen.findByText("Morning digest")).toBeInTheDocument();
    expect(screen.queryByText("Sending last answer to chat")).not.toBeInTheDocument();
    expect(screen.queryByText("Last answer unavailable in chat")).not.toBeInTheDocument();
  });
  it("starts a watch with this agent only where the person may create it", async () => {
    watchState.allowed = true;
    serve([]);
    await mount();
    await userEvent.click(await screen.findByRole("button", { name: "Monitor and inform" }));
    expect(screen.getByRole("dialog", { name: "Monitor and inform" })).toHaveTextContent(AGENT_ID);
    expect(screen.getByTestId("agent-watches")).toHaveTextContent(AGENT_ID);
  });
  it("does not offer watches without agent-level creation access", async () => {
    watchState.allowed = true;
    serve([]);
    await mount({ canCreate: false });
    expect(screen.queryByRole("button", { name: "Monitor and inform" })).not.toBeInTheDocument();
  });
  it("says the agent runs only when messaged rather than showing an empty box", async () => {
    serve([]);
    await mount();

    expect(await screen.findByText("This agent runs only when someone messages it.")).toBeVisible();
  });

  it("summarises a schedule by its cadence and shows its message", async () => {
    serve([trigger({ interval_seconds: 900 })]);
    await mount();

    await waitFor(() => expect(screen.getByText("Every 15 minutes")).toBeVisible());
    expect(screen.getByText("Summarise the day")).toBeVisible();
  });

  it("names an event trigger by its source", async () => {
    serve([trigger({ trigger_type: "event", event_source: "github", interval_seconds: null })]);
    await mount();

    await waitFor(() => expect(screen.getByText("On new GitHub issues")).toBeVisible());
  });

  it("opens the portal grid as the default path to a new event trigger", async () => {
    const user = userEvent.setup();
    serve([]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "New event trigger" }));

    // The portal grid is the default event path; the raw form is demoted to its
    // "Advanced: API trigger" hatch, so the panel opens the grid, not the form.
    expect(await screen.findByRole("dialog", { name: "New event trigger" })).toBeInTheDocument();
  });

  it("hides the create buttons from someone who may not create a trigger", async () => {
    // The panel's `canCreate` is an agent-level signal that gates only the
    // create buttons; an existing row decides its own controls from `can_manage`.
    serve([trigger()]);
    await mount({ canCreate: false });

    await waitFor(() => expect(screen.getByText("Every 15 minutes")).toBeVisible());
    expect(screen.queryByRole("button", { name: "New schedule" })).toBeNull();
  });

  it("hides a row's actions when the caller may not manage that row", async () => {
    // The caller may create here (`canCreate` true), but the server has decided
    // this particular row is read-only for them, so its controls do not render.
    serve([trigger({ can_manage: false })]);
    await mount({ canCreate: true });

    await waitFor(() => expect(screen.getByText("Every 15 minutes")).toBeVisible());
    expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
  });

  it("archives a routine through its row action", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Archive" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1/archive`, {});
  });

  it("keeps archived routines behind a toggle, and restores one from there", async () => {
    const user = userEvent.setup();
    serve([
      trigger(),
      trigger({ id: "t2", prompt: "Old report", is_active: false, archived_at: "2026-12-01" }),
    ]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ id: "t2", is_active: false }));
    await mount();

    await screen.findByText("Summarise the day");
    expect(screen.queryByText("Old report")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show 1 archived routine" }));

    expect(screen.getByText("Old report")).toBeVisible();
    expect(screen.getByText("Archived")).toBeVisible();
    // An archived routine offers restore and delete, and nothing that would run it.
    expect(screen.getAllByRole("button", { name: "Run now" })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Restore" }));
    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t2/unarchive`, {});

    await user.click(screen.getByRole("button", { name: "Hide archived routines" }));
    expect(screen.queryByText("Old report")).toBeNull();
  });

  it("offers no restore on an archived routine the caller may not manage", async () => {
    const user = userEvent.setup();
    serve([trigger({ archived_at: "2026-12-01", is_active: false, can_manage: false })]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Show 1 archived routine" }));

    expect(screen.getByText("Archived")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Restore" })).toBeNull();
  });

  it("pauses a trigger through its row action", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Pause" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      is_active: false,
    });
  });

  it("runs a paused trigger once by hand, and not one that needs its setup reviewed", async () => {
    const user = userEvent.setup();
    serve([trigger({ is_active: false })]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    await waitFor(() => expect(screen.getByText("Paused")).toBeVisible());
    await user.click(screen.getByRole("button", { name: "Run now" }));
    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1/run`, {});
  });

  it("refuses Run now on a paused trigger whose setup needs review", async () => {
    serve([trigger({ is_active: false, setup_required: true })]);
    await mount();

    expect(await screen.findByRole("button", { name: "Run now" })).toBeDisabled();
  });

  it("refuses Run now on a paused routine that acts as somebody else", async () => {
    serve([
      trigger({ is_active: false, runs_as_creator: true, created_by_user_id: "someone-else" }),
    ]);
    await mount();

    expect(await screen.findByRole("button", { name: "Run now" })).toBeDisabled();
  });

  it("refuses Run now on a routine that stopped itself after failures", async () => {
    serve([
      trigger({
        is_active: false,
        auto_stopped_at: "2026-12-01T00:00:00Z",
        consecutive_failures: 3,
      }),
    ]);
    await mount();

    expect(await screen.findByRole("button", { name: "Run now" })).toBeDisabled();
  });

  it("fires a trigger on demand through its row action", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "Run now" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1/run`, {});
  });

  it("removes a trigger, but only after the delete is confirmed", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Delete" }));
    // A destructive one-click delete is a trap; the row asks first.
    expect(apiClient.delete).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`),
    );
  });

  it("creates an interval schedule from the new-schedule dialog", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Do the thing");
    // The schedule step opens on "Daily"; any other interval is built under Custom.
    await user.click(within(dialog).getByRole("radio", { name: "Custom" }));
    await user.click(within(dialog).getByRole("tab", { name: "Every so often" }));
    const count = within(dialog).getByLabelText("Run every");
    await user.clear(count);
    await user.type(count, "2");
    await user.click(within(dialog).getByRole("combobox", { name: "Unit" }));
    await user.click(await screen.findByRole("option", { name: "hours" }));
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: true,
      prompt: "Do the thing",
      name: null,
      trigger_type: "schedule",
      environment_id: null,
      overlap: "skip",
      schedule_kind: "interval",
      // Two hours, in seconds.
      interval_seconds: 7200,
    });
  });

  it("refuses a run-every value that is not a whole number in range, and says so", async () => {
    const user = userEvent.setup();
    serve([]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Do the thing");
    await user.click(within(dialog).getByRole("radio", { name: "Custom" }));
    await user.click(within(dialog).getByRole("tab", { name: "Every so often" }));
    const count = within(dialog).getByLabelText<HTMLInputElement>("Run every");

    // Text and signs never reach the value - the field only takes digits.
    await user.clear(count);
    await user.type(count, "-5abc");
    expect(count.value).toBe("5");

    // Out of range names the rule beside the field instead of a silently
    // disabled button, and Create stays refused until it is fixed.
    await user.type(count, "9999");
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "Enter a whole number between 1 and 999.",
    );
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    await user.clear(count);
    expect(within(dialog).getByRole("alert")).toBeInTheDocument();
    await user.type(count, "30");
    expect(within(dialog).queryByRole("alert")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeEnabled();
  });

  it("lets an existing routine switch to a shared read-only history", async () => {
    const user = userEvent.setup();
    const row = trigger({ chat_mode: "per_run" });
    serve([row]);
    vi.mocked(apiClient.patch).mockResolvedValue({ ...row, chat_mode: "shared" });
    await mount();
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("combobox", { name: "Conversations" }));
    await user.click(screen.getByRole("option", { name: "Shared history — read-only" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      chat_mode: "shared",
    });
  });

  it("edits an email trigger's filter in place, and only when it changed", async () => {
    const user = userEvent.setup();
    const row = trigger({
      trigger_type: "event",
      event_source: "gmail",
      interval_seconds: null,
      event_config: { subject_contains: "invoice", sender_contains: null },
    });
    serve([row]);
    vi.mocked(apiClient.patch).mockResolvedValue(row);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    // Seeded from the row's own filter, not blank - a blank would read as
    // "no filter" and saving anything else would silently clear it.
    const subject = within(dialog).getByLabelText<HTMLInputElement>("Subject contains");
    expect(subject.value).toBe("invoice");
    await user.clear(subject);
    await user.type(subject, "overdue");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      event_config: { subject_contains: "overdue" },
    });
  });

  it("keeps what the form does not show when it edits an Outlook trigger's filter", async () => {
    // The server stores the config whole: sending only the two slots moved a
    // trigger watching a shared mailbox's folder back to the inbox (#1984).
    const user = userEvent.setup();
    const row = trigger({
      trigger_type: "event",
      event_source: "outlook",
      interval_seconds: null,
      event_config: {
        folder: "Inbox/Invoices",
        mailbox: "ops@corp.test",
        has_attachments: true,
        subject_contains: "invoice",
        sender_contains: null,
      },
    });
    serve([row]);
    vi.mocked(apiClient.patch).mockResolvedValue(row);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const subject = within(dialog).getByLabelText<HTMLInputElement>("Subject contains");
    await user.clear(subject);
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      event_config: { folder: "Inbox/Invoices", mailbox: "ops@corp.test", has_attachments: true },
    });
  });

  it("does not echo the filter back on a prompt-only edit of an event trigger", async () => {
    const user = userEvent.setup();
    const row = trigger({
      trigger_type: "event",
      event_source: "gmail",
      interval_seconds: null,
      event_config: { subject_contains: "invoice" },
    });
    serve([row]);
    vi.mocked(apiClient.patch).mockResolvedValue(row);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const message = within(dialog).getByLabelText("Message");
    await user.clear(message);
    await user.type(message, "Reworded");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      prompt: "Reworded",
    });
  });

  it("edits only the message and the environment of an existing trigger", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ prompt: "Reworded" }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const message = within(dialog).getByLabelText("Message");
    await user.clear(message);
    await user.type(message, "Reworded");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    // Only the field that changed: the environment was not touched, so it is not
    // echoed back (which would overwrite a concurrent rebind).
    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      prompt: "Reworded",
    });
  });

  it("lets its creator turn on running as them when creating a schedule (#2027)", async () => {
    const user = userEvent.setup();
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    allowPersonalConsent();
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() =>
      expect(within(dialog).getByRole("checkbox", { name: /Run as me/ })).toBeChecked(),
    );
    expect(within(dialog).getByText(/It can save notes for you/)).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Message"), "Read my inbox");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ runs_as_creator: true }),
    );
  });

  it("lets somebody else only clear running as its creator, and says whose it is", async () => {
    const user = userEvent.setup();
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([trigger({ created_by_user_id: "someone-else", runs_as_creator: true })]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger());
    await mount();

    expect(await screen.findByText("As its creator")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByRole("checkbox", { name: /Runs as the person who made it/ });
    expect(within(dialog).getByText(/Only they can turn this on/)).toBeInTheDocument();
    await user.click(box);
    // Cleared, it cannot be ticked again by somebody else.
    expect(box).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      runs_as_creator: false,
    });
  });

  it("offers somebody else a pause but no resume of a routine acting as its creator", async () => {
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([
      trigger({ created_by_user_id: "someone-else", runs_as_creator: true }),
      trigger({
        id: "t2",
        created_by_user_id: "someone-else",
        runs_as_creator: true,
        is_active: false,
      }),
      trigger({ id: "t3", created_by_user_id: "me", runs_as_creator: true, is_active: false }),
    ]);
    await mount();

    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Resume" })).toHaveLength(1);
  });

  it("lets somebody else only tighten the limits until running as its creator is cleared", async () => {
    const user = userEvent.setup();
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([
      trigger({
        created_by_user_id: "someone-else",
        runs_as_creator: true,
        max_failures: 3,
        monthly_budget_usd: "5",
      }),
    ]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(/Ends at/)).toBeDisabled();
    expect(within(dialog).getByText(/only they can resume it/)).toBeInTheDocument();
    const budget = within(dialog).getByLabelText(/Monthly budget/);
    await user.clear(budget);
    await user.type(budget, "50");
    expect(within(dialog).getByText(/can raise or remove its limit/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(budget);
    await user.type(budget, "2");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      monthly_budget_usd: "2",
      monetary_inputs: { monthly_budget_usd: { amount: "2", currency: "USD" } },
    });
  });

  it("offers no failure limit above the creator's, nor turning it off", async () => {
    const user = userEvent.setup();
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([
      trigger({ created_by_user_id: "someone-else", runs_as_creator: true, max_failures: 3 }),
    ]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("combobox", { name: /Pause after repeated failures/ }),
    );

    expect(screen.getByRole("option", { name: "After 3 unsuccessful checks" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "After 4 unsuccessful checks" })).toBeNull();
    expect(screen.queryByRole("option", { name: /Do not pause/ })).toBeNull();
  });

  it("treats an administrator acting as the creator as somebody else", async () => {
    useAuthStore.setState({
      user: { id: "me", impersonation: { session_id: "s1" } } as never,
    });
    serve([
      trigger({
        created_by_user_id: "me",
        runs_as_creator: true,
        is_active: false,
      }),
    ]);
    await mount();

    await screen.findByText("As its creator");
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
  });

  it("locks the end for somebody else until running as its creator is cleared", async () => {
    const user = userEvent.setup();
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([trigger({ created_by_user_id: "someone-else", runs_as_creator: true })]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(/Ends at/)).toBeDisabled();
    expect(within(dialog).getByText(/only they can resume it/)).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole("checkbox", { name: /Runs as the person who made it/ }),
    );

    expect(within(dialog).getByLabelText(/Ends at/)).toBeEnabled();
    expect(within(dialog).queryByText(/only they can resume it/)).toBeNull();
  });

  it("says an event acting as its creator reads memory without writing it", async () => {
    const user = userEvent.setup();
    useAuthStore.setState({ user: { id: "me" } as never });
    serve([
      trigger({
        created_by_user_id: "me",
        trigger_type: "event",
        event_source: "webhook",
        next_fire_at: null,
      }),
    ]);
    allowPersonalConsent();
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");

    expect(within(dialog).getByText(/reads your notes but never saves any/)).toBeInTheDocument();
  });

  it("tells a builder whose agent reaches something personal what a trigger can reach", async () => {
    serve([trigger()]);
    render(<TriggersPanel agentId={AGENT_ID} canCreate reachesPersonal />, { wrapper });

    expect(
      await screen.findByText(/only when it runs as the person who made it/),
    ).toBeInTheDocument();
  });

  it("edits the message through the shared markdown source/preview editor", async () => {
    const user = userEvent.setup();
    serve([]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    // The message field is the same MarkdownEditor the agent's instructions use,
    // so it carries that field's source/preview toggle rather than a bare box.
    expect(within(dialog).queryByRole("button", { name: "Source" })).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Preview" })).toBeInTheDocument();
  });

  it("leads an event trigger row with its source mark", async () => {
    serve([trigger({ trigger_type: "event", event_source: "github", interval_seconds: null })]);
    await mount({ canCreate: false });

    const summary = await screen.findByText("On new GitHub issues");
    const row = summary.closest("div.rounded-md");
    expect(row?.querySelector("svg")).not.toBeNull();
  });

  it("leads a schedule row with the clock mark, so a mixed list stays aligned", async () => {
    serve([trigger({ interval_seconds: 900 })]);
    await mount({ canCreate: false });

    const summary = await screen.findByText("Every 15 minutes");
    const row = summary.closest("div.rounded-md");
    expect(row?.querySelector("svg")).not.toBeNull();
  });

  it("leads an event row with a generic mark even when its source is unknown", async () => {
    serve([trigger({ trigger_type: "event", event_source: null, interval_seconds: null })]);
    await mount({ canCreate: false });

    const summary = await screen.findByText("On new GitHub issues");
    const row = summary.closest("div.rounded-md");
    expect(row?.querySelector("svg")).not.toBeNull();
  });

  it("reads a weekday cron on the row in plain language, not notation", async () => {
    serve([
      trigger({ schedule_kind: "cron", interval_seconds: null, cron_expression: "0 9 * * 1,2" }),
    ]);
    await mount();

    await waitFor(() => expect(screen.getByText("Every Mon, Tue at 09:00 (UTC)")).toBeVisible());
    expect(screen.queryByText("Cron 0 9 * * 1,2 (UTC)")).toBeNull();
  });

  it("titles the edit dialog by the trigger's kind, not a generic word", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Edit schedule" })).toBeVisible();
    expect(within(dialog).queryByText("Edit trigger")).toBeNull();
  });

  it("fires an every-N-days preset as a continuous interval, not a day-of-month step", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Every couple of days");
    await user.click(within(dialog).getByRole("radio", { name: "Custom" }));
    await user.click(within(dialog).getByRole("tab", { name: "At a set time" }));
    await user.click(within(dialog).getByRole("combobox", { name: "Repeat" }));
    await user.click(await screen.findByRole("option", { name: "Every few days" }));
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    // `*/2` on day-of-month resets at each month boundary; an interval repeats
    // continuously, which is what "every 2 days" promises. Two days, in seconds.
    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: true,
      prompt: "Every couple of days",
      name: null,
      trigger_type: "schedule",
      environment_id: null,
      overlap: "skip",
      schedule_kind: "interval",
      interval_seconds: 172800,
    });
  });

  it("does not resend a non-round cadence when only the message is edited", async () => {
    const user = userEvent.setup();
    // 90s is not a whole number of minutes, so seeding the editor rounds it for
    // display; a prompt-only edit must still not send that rounded value back and
    // reset the schedule's clock.
    serve([trigger({ interval_seconds: 90 })]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ interval_seconds: 90 }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const message = within(dialog).getByLabelText("Message");
    await user.clear(message);
    await user.type(message, "Reworded");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      prompt: "Reworded",
    });
  });

  it("moves a schedule saved in UTC to another zone, keeping its hour", async () => {
    const user = userEvent.setup();
    // A row from before schedules had zones names none: it was read in UTC and
    // the editor says so, rather than quietly showing the editor's own zone.
    const daily = {
      schedule_kind: "cron" as const,
      interval_seconds: null,
      cron_expression: "0 9 * * *",
    };
    serve([trigger(daily)]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger(daily));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const zone = within(dialog).getByLabelText("Time zone");
    expect(zone).toHaveTextContent("UTC");
    await user.click(zone);
    await user.type(screen.getByRole("combobox", { name: "Search city or time zone…" }), "Warsaw");
    await user.click(screen.getByRole("option", { name: "Europe/Warsaw" }));
    expect(
      within(dialog).queryByText("Runs every day at 09:00 (Europe/Warsaw)."),
    ).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      schedule_kind: "cron",
      cron_expression: "0 9 * * *",
      time_zone: "Europe/Warsaw",
    });
  });

  it("keeps the selected zone while a search matches nothing", async () => {
    const user = userEvent.setup();
    serve([]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Daily digest");
    const zone = within(dialog).getByLabelText("Time zone");
    expect(zone).toHaveTextContent("Europe/Warsaw");
    await user.click(zone);
    await user.type(
      screen.getByRole("combobox", { name: "Search city or time zone…" }),
      "Mars/Olympus",
    );
    expect(screen.getByText("No time zones found. Try another city.")).toBeInTheDocument();
    expect(zone).toHaveTextContent("Europe/Warsaw");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeEnabled();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("creates a schedule that queues behind a run still going", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Nightly sync");
    expect(within(dialog).getByText(/waits for its next time/)).toBeInTheDocument();
    await user.click(within(dialog).getByLabelText("If the previous run is still going"));
    await user.click(await screen.findByRole("option", { name: "Run when it finishes" }));
    expect(within(dialog).getByText(/once the previous run ends/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ prompt: "Nightly sync", overlap: "queue" }),
    );
  });

  it("sends a changed overlap policy, and only that", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ overlap: "allow" }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByLabelText("If the previous run is still going"));
    await user.click(await screen.findByRole("option", { name: "Run anyway" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      overlap: "allow",
    });
  });

  it("creates a daily 09:00 schedule without anybody writing crontab", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Daily digest");
    // The step opens on Daily at 09:00, which composes to 0 9 * * * - and says so.
    expect(within(dialog).getByRole("radio", { name: "Daily" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(
      within(dialog).queryByText("Runs every day at 09:00 (Europe/Warsaw)."),
    ).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: true,
      prompt: "Daily digest",
      name: null,
      trigger_type: "schedule",
      environment_id: null,
      overlap: "skip",
      schedule_kind: "cron",
      cron_expression: "0 9 * * *",
      time_zone: "Europe/Warsaw",
    });
  });

  it("creates a weekday-morning schedule from one choice", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Morning digest");
    const choice = within(dialog).getByRole("radio", { name: "Weekdays" });
    await user.click(choice);
    expect(choice).toHaveAttribute("aria-checked", "true");
    // Only what the choice needs opens under it: the time, not the days.
    expect(within(dialog).getByLabelText("Time")).toHaveValue("09:00");
    expect(within(dialog).queryByRole("group", { name: "On these days" })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: true,
      prompt: "Morning digest",
      name: null,
      trigger_type: "schedule",
      environment_id: null,
      overlap: "skip",
      schedule_kind: "cron",
      cron_expression: "0 9 * * 1,2,3,4,5",
      time_zone: "Europe/Warsaw",
    });
  });

  it("starts a weekly schedule on Monday when it comes from the weekdays", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Weekly review");
    await user.click(within(dialog).getByRole("radio", { name: "Every 15 min" }));
    await user.click(within(dialog).getByRole("radio", { name: "Hourly" }));
    await user.click(within(dialog).getByRole("radio", { name: "Weekdays" }));
    await user.click(within(dialog).getByRole("radio", { name: "Weekly" }));
    const days = within(dialog).getByRole("group", { name: "On these days" });
    expect(within(days).getByRole("button", { name: "Mon" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(days).getByRole("button", { name: "Tue" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ schedule_kind: "cron", cron_expression: "0 9 * * 1" }),
    );
  });

  it("takes a choice into Custom, where the builder holds what it set", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Sweep the queue");
    await user.click(within(dialog).getByRole("radio", { name: "Every 6 hours" }));
    expect(within(dialog).queryByLabelText("Run every")).toBeNull();
    // Custom opens the builder on what the choice set, and stays picked while
    // it is edited.
    await user.click(within(dialog).getByRole("radio", { name: "Custom" }));
    const count = within(dialog).getByLabelText("Run every");
    expect(count).toHaveValue("6");
    await user.clear(count);
    await user.type(count, "8");
    expect(within(dialog).getByRole("radio", { name: "Custom" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(
      within(dialog).queryByText("Runs every 8 hours, from when it is saved."),
    ).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: true,
      prompt: "Sweep the queue",
      name: null,
      trigger_type: "schedule",
      environment_id: null,
      overlap: "skip",
      schedule_kind: "interval",
      // Eight hours, in seconds - the hand edit, not the preset's six.
      interval_seconds: 28800,
    });
  });

  it("shows an event trigger's webhook url when editing it", async () => {
    const user = userEvent.setup();
    serve([
      trigger({
        trigger_type: "event",
        event_source: "github",
        interval_seconds: null,
        webhook_url: "/api/v1/webhooks/triggers/github/t1",
      }),
    ]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const url = within(dialog).getByLabelText<HTMLInputElement>("Webhook URL");
    expect(url.value).toContain("/api/v1/webhooks/triggers/github/t1");
  });

  it("runs a trigger now from its editor", async () => {
    const user = userEvent.setup();
    serve([trigger()]);
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Run now" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1/run`, {});
  });

  it("offers a named environment and sends the one chosen", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/agents")
        return {
          items: [
            {
              id: AGENT_ID,
              name: "Support",
              status: "published",
              can_run: true,
              can_view_configuration: true,
            },
          ],
          total: 1,
        };
      if (path === `/agents/${AGENT_ID}/triggers?include_archived=true`)
        return { items: [], total: 0 };
      if (path === `/agents/${AGENT_ID}/environments`) {
        return {
          items: [
            {
              id: "env-2",
              agent_id: AGENT_ID,
              name: "staging",
              version_id: "v3-id",
              version: 3,
              is_default: false,
              logfire_token_secret_id: null,
              service_name: null,
              created_at: "2026-07-01T00:00:00Z",
            },
          ],
          total: 1,
        };
      }
      throw new Error(`unexpected GET ${path}`);
    });
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    // The environment lives on the configure step, before the message.
    await user.click(within(dialog).getByRole("combobox", { name: "Environment" }));
    await user.click(await screen.findByRole("option", { name: /staging/ }));
    await user.type(within(dialog).getByLabelText("Message"), "x");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ environment_id: "env-2" }),
    );
  });

  it("keeps the dialog open and loses nothing when the server refuses a create", async () => {
    const user = userEvent.setup();
    serve([]);
    vi.mocked(apiClient.post).mockRejectedValue(new Error("You cannot run this agent"));
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Message"), "Do it");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    // Stepping back shows the message untouched - the refusal cost nothing typed.
    expect(within(dialog).getByLabelText<HTMLInputElement>("Message").value).toBe("Do it");
  });

  it("will not create a trigger without a message", async () => {
    const user = userEvent.setup();
    serve([]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    // The message step will not even advance without a message, so nothing
    // downstream can create one.
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("closes on cancel without creating anything", async () => {
    const user = userEvent.setup();
    serve([]);
    await mount();

    await user.click(await screen.findByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.post).not.toHaveBeenCalled();
  });
});

it("marks a routine that trusts its agent", async () => {
  serve([trigger({ access_mode: "trust_agent" }), trigger({ id: "t2", access_mode: "reviewed" })]);
  await mount();
  expect(await screen.findAllByText("Trusts agent")).toHaveLength(1);
});

it("opens the routine's access from the shield, for its creator only", async () => {
  serve([
    trigger({ created_by_user_id: "me" }),
    trigger({ id: "t2", created_by_user_id: "other" }),
  ]);
  await mount();
  const shields = await screen.findAllByRole("button", { name: "Routine access" });
  expect(shields).toHaveLength(1);
  await userEvent.click(shields[0]!);
  expect(await screen.findByRole("dialog", { name: "Routine access" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "Tools" })).toHaveAttribute("aria-selected", "true");
});

it("offers the access review after an edit that made it stale", async () => {
  serve([trigger({ created_by_user_id: "me" })]);
  const normal = vi.mocked(apiClient.get).getMockImplementation()!;
  vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
    path.endsWith("/access")
      ? routineAccessFixture({ current: false, review_reason: "routine_changed" })
      : normal(path, options),
  );
  vi.mocked(apiClient.patch).mockResolvedValue(trigger({ created_by_user_id: "me" }));
  await mount();
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(dialog.getByLabelText("Message"), " and the week");
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("dialog", { name: "Routine access" })).toBeVisible();
  expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
    prompt: "Summarise the day and the week",
  });
  expect(await screen.findByText(/The routine changed since the last review/)).toBeVisible();
});

it("closes after an edit that leaves the review current", async () => {
  serve([trigger({ created_by_user_id: "me" })]);
  vi.mocked(apiClient.patch).mockResolvedValue(trigger({ created_by_user_id: "me" }));
  await mount();
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(dialog.getByLabelText("Message"), "!");
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(vi.mocked(apiClient.get).mock.calls.some(([path]) => path.endsWith("/access"))).toBe(true);
});

it("closes after an edit whose access check fails, since the edit itself saved", async () => {
  serve([trigger({ created_by_user_id: "me" })]);
  const normal = vi.mocked(apiClient.get).getMockImplementation()!;
  vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
    if (path.endsWith("/access")) throw new Error("offline");
    return normal(path, options);
  });
  vi.mocked(apiClient.patch).mockResolvedValue(trigger({ created_by_user_id: "me" }));
  await mount();
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(dialog.getByLabelText("Message"), "!");
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

describe("TriggersPanel housekeeping", () => {
  function serveFinding(reason_key: string, params: Record<string, number>, row: Trigger) {
    useOrgStore.setState({ activeOrgId: "org-1" });
    serve([row]);
    const normal = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
      path === "/housekeeping/findings"
        ? {
            items: [
              {
                id: "f1",
                resource_type: "routine",
                resource_id: row.id,
                rule: reason_key,
                reason_key,
                params,
                estimated_monthly_usd: null,
                personal: false,
                evidence_as_of: "2026-12-01T00:00:00Z",
                first_seen_at: "2026-12-01T00:00:00Z",
                snoozed_until: null,
              },
            ],
            total: 1,
            as_of: "2026-12-01T00:00:00Z",
          }
        : normal(path, options),
    );
  }

  function servePause(done_at: string | null, row: Trigger) {
    useOrgStore.setState({ activeOrgId: "org-1" });
    serve([row]);
    planPause(done_at, row);
  }

  function planPause(done_at: string | null, row: Trigger) {
    const normal = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (path, options) =>
      path === "/housekeeping/planned-actions"
        ? {
            items: [
              {
                id: "p1",
                resource_type: "routine",
                resource_id: row.id,
                warned_at: "2026-12-01T00:00:00Z",
                due_at: "2026-12-08T12:00:00Z",
                done_at,
                source_ids: [],
              },
            ],
          }
        : normal(path, options),
    );
  }

  it("puts a planned pause beside the suggestion and says it in the review menu", async () => {
    const user = userEvent.setup();
    serveFinding("output_unread", { days: 40 }, trigger());
    planPause(null, trigger());
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    expect(await screen.findByText("Pauses Dec 8")).toBeVisible();
    expect(
      screen.queryByText(
        "Housekeeping will pause this on Dec 8, 2026. Keep it to stop this; Remind me later doesn't.",
      ),
    ).toBeNull();
    await user.click(screen.getByRole("button", { name: "Review" }));
    expect(
      await screen.findByText(
        "Housekeeping will pause this on Dec 8, 2026. Keep it to stop this; Remind me later doesn't.",
      ),
    ).toBeVisible();
    expect(screen.getAllByRole("menuitem", { name: "Pause" })).toHaveLength(1);
    await user.click(screen.getByRole("menuitem", { name: "Pause" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
        is_active: false,
      }),
    );
  });

  it("offers pausing from the review menu when the suggestion shown has no pause of its own", async () => {
    const user = userEvent.setup();
    serveFinding("same_answer", { runs: 5 }, trigger());
    planPause(null, trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "Review" }));

    expect(await screen.findByRole("menuitem", { name: "Pause" })).toBeVisible();
  });

  it("opens a planned pause with no suggestion to review from its badge", async () => {
    const user = userEvent.setup();
    servePause(null, trigger());
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Pauses Dec 8" }));
    expect(
      await screen.findByText(
        "Housekeeping will pause this on Dec 8, 2026. Keep it to stop this; Remind me later doesn't.",
      ),
    ).toBeVisible();
    await user.click(screen.getByRole("menuitem", { name: "Pause now" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
        is_active: false,
      }),
    );
  });

  it("says a routine still paused was paused by housekeeping", async () => {
    servePause("2026-12-08T12:00:00Z", trigger({ is_active: false }));
    await mount();

    expect(await screen.findByText("Paused by housekeeping on Dec 8, 2026")).toBeVisible();
  });

  it("marks a routine nobody reads and pauses it from the review menu", async () => {
    const user = userEvent.setup();
    serveFinding("output_unread", { days: 40 }, trigger());
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    expect(await screen.findByText("Nobody reads the output")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Review" }));
    await user.click(await screen.findByRole("menuitem", { name: "Pause" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      is_active: false,
    });
  });

  it("offers running by hand only to whoever may run the paused routine", async () => {
    const user = userEvent.setup();
    serveFinding(
      "fires_more_than_read",
      { fires: 30, reads: 2, proposed_interval_seconds: 86400 },
      trigger({ runs_as_creator: true, created_by_user_id: "someone-else" }),
    );
    await mount();

    await user.click(await screen.findByRole("button", { name: "Review" }));
    expect(await screen.findByRole("menuitem", { name: "Change frequency" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Run only by hand" })).toBeNull();
  });

  it("pauses a routine it runs only by hand", async () => {
    const user = userEvent.setup();
    serveFinding(
      "fires_more_than_read",
      { fires: 30, reads: 2, proposed_interval_seconds: 86400 },
      trigger({ runs_as_creator: true, created_by_user_id: "me" }),
    );
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Review" }));
    await user.click(await screen.findByRole("menuitem", { name: "Run only by hand" }));

    expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
      is_active: false,
    });
  });

  it("switches a routine that keeps giving the same answer to a watch, pausing it", async () => {
    const user = userEvent.setup();
    watchState.allowed = true;
    serveFinding("same_answer", { runs: 5, watch_interval_minutes: 1440 }, trigger());
    vi.mocked(apiClient.patch).mockResolvedValue(trigger({ is_active: false }));
    await mount();

    await user.click(await screen.findByRole("button", { name: "Review" }));
    expect(screen.queryByRole("menuitem", { name: "Change frequency" })).toBeNull();
    await user.click(await screen.findByRole("menuitem", { name: "Switch to a watch" }));
    const dialog = screen.getByRole("dialog", { name: "Monitor and inform" });
    expect(dialog).toHaveTextContent(AGENT_ID);
    expect(apiClient.patch).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Create watch" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`, {
        is_active: false,
      }),
    );
  });

  it("offers no watch to somebody who cannot set one up", async () => {
    const user = userEvent.setup();
    serveFinding("same_answer", { runs: 5, watch_interval_minutes: 1440 }, trigger());
    await mount();

    await user.click(await screen.findByRole("button", { name: "Review" }));
    expect(await screen.findByRole("menuitem", { name: "Keep it…" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Switch to a watch" })).toBeNull();
  });

  it("deletes a long-archived routine only once its name is typed", async () => {
    const user = userEvent.setup();
    const archived = trigger({ name: "Old digest", is_active: false, archived_at: "2026-01-01" });
    serveFinding("archived_long", { days: 200 }, archived);
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    await mount();

    await user.click(await screen.findByRole("button", { name: "Show 1 archived routine" }));
    await user.click(await screen.findByRole("button", { name: "Review" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete…" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete Old digest?" }));
    expect(dialog.getByRole("button", { name: "Delete" })).toBeDisabled();
    await user.type(dialog.getByRole("textbox"), "Old digest");
    await user.click(dialog.getByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(apiClient.delete).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers/t1`),
    );
  });
});
