import { room } from "@/test-utils/rooms";
import { useAuthStore } from "@/stores/auth-store";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TriggerFormDialog } from "./trigger-form-dialog";
import { apiClient } from "@/lib/api-client";
import type { SourceProvider } from "@/lib/event-sources-api";
import type { Trigger } from "@/types/triggers";
import { routineAccessFixture } from "@/test-utils/routine-access";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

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
    trigger_type: "event",
    schedule_kind: "interval",
    interval_seconds: null,
    cron_expression: null,
    time_zone: null,
    overlap: "skip",
    event_source: "github",
    event_config: {},
    prompt: "Triage it",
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

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path.endsWith("/access")) return routineAccessFixture();
    return path === "/me/permissions" ? { permissions: [] } : { items: [], total: 0 };
  });
  vi.mocked(apiClient.put).mockResolvedValue(routineAccessFixture());
  vi.mocked(apiClient.patch).mockResolvedValue(trigger());
}

it.each([false, true])(
  "preserves an existing exact end or explicitly clears it (%s)",
  async (clear) => {
    serve();
    const user = userEvent.setup();
    vi.mocked(apiClient.patch).mockResolvedValue(trigger());
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        onOpenChange={vi.fn()}
        trigger={trigger({ ends_at: "2000-01-01T12:00:32.333Z" })}
      />,
      { wrapper },
    );
    const dialog = within(await screen.findByRole("dialog"));
    if (clear)
      fireEvent.change(dialog.getByLabelText("Ends at (device time)"), { target: { value: "" } });
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    const body = vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1];
    if (clear) expect(body).toHaveProperty("ends_at", null);
    else expect(body).not.toHaveProperty("ends_at");
  },
);

/** The event form, as reached from the portal grid's "Advanced: API trigger". */
async function openEvent(agentId: string | null = AGENT_ID) {
  render(<TriggerFormDialog agentId={agentId} open initialType="event" onOpenChange={vi.fn()} />, {
    wrapper,
  });
  return within(await screen.findByRole("dialog"));
}

/** Open-state controlled, so a "Done" that closes the dialog actually unmounts it. */
function ControlledEventDialog() {
  const [open, setOpen] = useState(true);
  return (
    <TriggerFormDialog agentId={AGENT_ID} open={open} initialType="event" onOpenChange={setOpen} />
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  serve();
});

/**
 * The raw source-and-secret event form - the "Advanced: API trigger" hatch for
 * a provider no portal covers. It is no longer a default create path (the portal
 * grid is), so it is exercised here directly rather than through a panel button.
 */
describe("TriggerFormDialog custom-webhook event form", () => {
  it("renders a shared source subscription filter exactly once on edit", async () => {
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        onOpenChange={vi.fn()}
        trigger={trigger({
          source_id: "shared-source",
          event_config: { event: "issue_comment", mention: "@review" },
        })}
      />,
      { wrapper },
    );
    expect(await screen.findAllByLabelText("Mention phrase")).toHaveLength(1);
  });

  function serveSharedSource(provider: SourceProvider, canUse = true) {
    const get = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (path, options) => {
      if (path === "/me/permissions") {
        return { permissions: [{ permission: "event_sources:view", scope: "shared" }] };
      }
      if (path === "/event-sources/shared-source/listen/token") {
        return {
          state: "caught",
          delivery: { delivery_id: "example-delivery", body: { issue: { title: "New request" } } },
        };
      }
      if (path === "/agents") {
        return {
          items: [
            {
              id: "run-only",
              name: "Run only",
              slug: "run-only",
              status: "published",
              can_run: true,
              can_edit: false,
            },
            {
              id: AGENT_ID,
              name: "Editable agent",
              slug: "editable-agent",
              status: "published",
              can_run: true,
              can_edit: true,
            },
          ],
          total: 2,
        };
      }
      if (
        path === "/event-sources" ||
        path === "/event-sources/shared-source" ||
        path === "/event-sources/replacement-source"
      ) {
        const source = {
          id: "shared-source",
          name: "Shared incoming",
          provider,
          auth: { method: provider === "webhook" ? "hmac" : "provider" },
          is_active: true,
          visibility: "private",
          can_use: canUse,
          can_edit: false,
          webhook_url: "https://example.test/api/v1/webhooks/shared-source",
        };
        const replacement = {
          ...source,
          id: "replacement-source",
          name: "Replacement incoming",
          webhook_url: "https://example.test/api/v1/webhooks/replacement-source",
        };
        if (path === "/event-sources") return { items: [source, replacement], total: 2 };
        return path.endsWith(replacement.id) ? replacement : source;
      }
      return get(path, options);
    });
  }

  it("keeps run-only targets for dedicated webhooks but not for shared subscriptions", async () => {
    serveSharedSource("webhook");
    const user = userEvent.setup();
    const dialog = await openEvent(null);
    await user.type(dialog.getByLabelText("Signing secret"), "dedicated-signing-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("combobox", { name: "Agent" }));
    await user.click(await screen.findByRole("option", { name: "Run only" }));
    await user.click(dialog.getByRole("button", { name: "Back" }));
    await user.click(await dialog.findByRole("combobox", { name: "Event source" }));
    await user.click(await screen.findByRole("option", { name: "Shared incoming" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    const agentPicker = dialog.getByRole("combobox", { name: "Agent" });
    expect(agentPicker).toHaveTextContent("Editable agent");
    await user.click(agentPicker);
    expect(screen.queryByRole("option", { name: "Run only" })).toBeNull();
    await user.click(await screen.findByRole("option", { name: "Editable agent" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Handle it");
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ source_id: "shared-source" }));
    await user.click(dialog.getByRole("button", { name: "Create" }));
    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ source_id: "shared-source" }),
    );
  });

  it("does not offer shared sources when the fixed target can only be run", async () => {
    serveSharedSource("webhook");
    const dialog = await openEvent("run-only");
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/agents", undefined));
    expect(dialog.queryByRole("combobox", { name: "Event source" })).toBeNull();
    expect(dialog.getByLabelText("Signing secret")).toBeVisible();
  });

  it.each([AGENT_ID, "run-only"])(
    "allows source users to listen regardless of whether they can rebind the routine (%s)",
    async (agentId) => {
      serveSharedSource("webhook");
      render(
        <TriggerFormDialog
          agentId={agentId}
          open
          trigger={trigger({
            agent_id: agentId,
            event_source: "webhook",
            source_id: "shared-source",
          })}
          onOpenChange={vi.fn()}
        />,
        { wrapper },
      );
      await waitFor(() =>
        expect(screen.getByRole("combobox", { name: "Event source" })).toHaveTextContent(
          "Shared incoming",
        ),
      );
      const picker = screen.getByRole("combobox", { name: "Event source" });
      if (agentId === "run-only") expect(picker).toBeDisabled();
      else expect(picker).toBeEnabled();
      vi.mocked(apiClient.post).mockResolvedValue({ listener_id: "token", expires_at: "later" });
      await userEvent.click(screen.getByText("Event fields"));
      await userEvent.click(await screen.findByRole("button", { name: "Listen for event" }));
      expect(apiClient.post).toHaveBeenCalledWith("/event-sources/shared-source/listen", {});
      const field = await screen.findByRole("button", { name: "Insert issue.title" });
      await userEvent.click(field);
      expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(
        "Triage it{{ issue.title }}",
      );
    },
  );

  it("keeps the saved message visible while blocking field controls after source use is revoked", async () => {
    serveSharedSource("webhook", false);
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        trigger={trigger({
          source_id: "shared-source",
          prompt: "Triage {{ issue.title }}",
          event_prompt_template: true,
        })}
        onOpenChange={vi.fn()}
      />,
      { wrapper },
    );
    const field = await screen.findByRole("checkbox", { name: "Use inline event fields" });
    expect(field).toBeChecked();
    expect(field).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(
      "Triage {{ issue.title }}",
    );
    expect(screen.queryByText("Or paste example JSON")).not.toBeInTheDocument();
  });

  it("discards the old sample and preview on a source change but saves the authored message", async () => {
    serveSharedSource("webhook");
    const user = userEvent.setup();
    const prompt = 'Read {{ issue["title "] }} here';
    vi.mocked(apiClient.post).mockResolvedValue({ rendered_prompt: "Read OLD SAMPLE here" });
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        trigger={trigger({
          event_source: "webhook",
          source_id: "shared-source",
          prompt,
          event_prompt_template: true,
        })}
        onOpenChange={vi.fn()}
      />,
      { wrapper },
    );
    await user.click(await screen.findByText("Or paste example JSON"));
    fireEvent.change(screen.getByLabelText("Example JSON object"), {
      target: { value: JSON.stringify({ issue: { "title ": "OLD SAMPLE" } }) },
    });
    await user.click(screen.getByRole("button", { name: "Use example" }));
    await user.click(screen.getByRole("button", { name: "Preview with sample" }));
    const oldPreview = await screen.findByRole("region", { name: "Composed prompt" });
    expect(oldPreview).toHaveTextContent("Read OLD SAMPLE here");

    await user.click(await screen.findByRole("combobox", { name: "Event source" }));
    await user.click(await screen.findByRole("option", { name: "Replacement incoming" }));
    expect(oldPreview).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Preview with sample" })).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(prompt);
    expect(screen.getByRole("checkbox", { name: "Use inline event fields" })).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(apiClient.patch).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers/t1`,
      expect.objectContaining({
        source_id: "replacement-source",
      }),
    );
    expect(vi.mocked(apiClient.patch).mock.calls[0]?.[1]).not.toHaveProperty(
      "event_prompt_template",
    );
  });

  it.each([
    {
      provider: "linear",
      inputs: { "Event types": "Issue, Comment", Actions: "create, update" },
      eventConfig: { event_types: ["Issue", "Comment"], actions: ["create", "update"] },
    },
    {
      provider: "hubspot",
      inputs: {
        "Subscription types": "deal.propertyChange",
        "Property names": "amount, dealstage",
      },
      eventConfig: {
        subscription_types: ["deal.propertyChange"],
        property_names: ["amount", "dealstage"],
      },
    },
    {
      provider: "zendesk",
      inputs: { "Event types": "zen:event-type:ticket.created" },
      eventConfig: { event_types: ["zen:event-type:ticket.created"] },
    },
  ] satisfies {
    provider: SourceProvider;
    inputs: Record<string, string>;
    eventConfig: Record<string, string[]>;
  }[])(
    "saves the selected $provider subscription filters with the routine",
    async ({ provider, inputs, eventConfig }) => {
      serveSharedSource(provider);
      vi.mocked(apiClient.post).mockResolvedValue(trigger({ event_source: provider }));
      const dialog = await openEvent();
      await userEvent.click(await dialog.findByRole("combobox", { name: "Event source" }));
      await userEvent.click(await screen.findByRole("option", { name: "Shared incoming" }));
      for (const [label, value] of Object.entries(inputs)) {
        await userEvent.type(dialog.getByLabelText(label), value);
      }
      await userEvent.click(dialog.getByRole("button", { name: "Continue" }));
      await userEvent.click(dialog.getByRole("button", { name: "Continue" }));
      await userEvent.type(dialog.getByLabelText("Message"), "Triage the event");
      await userEvent.click(dialog.getByRole("button", { name: "Create" }));
      expect(apiClient.post).toHaveBeenCalledWith(
        `/agents/${AGENT_ID}/triggers`,
        expect.objectContaining({
          source_id: "shared-source",
          event_source: provider,
          event_config: eventConfig,
        }),
      );
    },
  );

  it("saves the literal message without requiring a sample or copying source credentials", async () => {
    serveSharedSource("webhook");
    vi.mocked(apiClient.post).mockResolvedValue(
      trigger({ event_source: "webhook", source_id: "shared-source" }),
    );
    const dialog = await openEvent();
    await userEvent.type(dialog.getByLabelText("Signing secret"), "unused-dedicated-secret");
    await userEvent.click(await dialog.findByRole("combobox", { name: "Event source" }));
    await userEvent.click(await screen.findByRole("option", { name: "Shared incoming" }));
    expect(dialog.queryByLabelText("Signing secret")).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Continue" }));
    await userEvent.click(dialog.getByRole("button", { name: "Continue" }));
    fireEvent.change(dialog.getByLabelText("Message"), {
      target: { value: "Triage {{issue.title}}" },
    });
    await userEvent.click(dialog.getByRole("button", { name: "Create" }));
    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({
        source_id: "shared-source",
        prompt: "Triage {{issue.title}}",
      }),
    );
    const request = vi
      .mocked(apiClient.post)
      .mock.calls.find(([path]) => path === `/agents/${AGENT_ID}/triggers`)?.[1];
    expect(request).not.toHaveProperty("event_secret");
    expect(request).not.toHaveProperty("event_prompt_template");
    expect(request).not.toHaveProperty("source_mode");
    expect(request).not.toHaveProperty("review_before_activation");
    const confirmation = within(await screen.findByRole("dialog", { name: "Trigger created" }));
    expect(apiClient.patch).not.toHaveBeenCalled();
    expect(
      confirmation.getByText(/uses the event source’s existing URL and credentials/),
    ).toBeVisible();
    expect(confirmation.queryByLabelText("Signing secret")).toBeNull();
    expect(confirmation.queryByDisplayValue("unused-dedicated-secret")).toBeNull();
  });

  it("creates a raw-body HMAC trigger and refuses an invalid header", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ event_source: "webhook" }));
    const dialog = await openEvent();
    await user.type(dialog.getByLabelText("Signing secret"), "a-provider-issued-secret");
    await user.click(dialog.getByRole("combobox", { name: "Signature format" }));
    await user.click(await screen.findByRole("option", { name: "HMAC-SHA256 (base64)" }));
    expect(dialog.getByText(/does not authenticate a timestamp or prevent replay/)).toBeVisible();
    const header = dialog.getByLabelText("Signature header");
    expect(dialog.getByRole("button", { name: "Continue" })).toBeDisabled();
    await user.type(header, "bad header");
    expect(dialog.getByRole("button", { name: "Continue" })).toBeDisabled();
    await user.clear(header);
    await user.type(header, "X-Shopify-Hmac-Sha256");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Handle it");
    await user.click(dialog.getByRole("button", { name: "Create" }));
    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({
        event_secret: "a-provider-issued-secret",
        event_config: {
          signature_scheme: "hmac-sha256-base64",
          signature_header: "X-Shopify-Hmac-Sha256",
        },
      }),
    );
  });

  it("does not send webhook signature settings when switching to another source", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ event_source: "hubspot" }));
    const dialog = await openEvent();
    await user.type(dialog.getByLabelText("Signing secret"), "a-provider-issued-secret");
    await user.click(dialog.getByRole("combobox", { name: "Signature format" }));
    await user.click(await screen.findByRole("option", { name: "HMAC-SHA256 (hex)" }));
    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "A HubSpot webhook" }));
    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "API (your own code)" }));
    expect(dialog.getByRole("button", { name: "Continue" })).toBeDisabled();
    await user.type(dialog.getByLabelText("Signature header"), "x-signature");
    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "A HubSpot webhook" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Handle it");
    await user.click(dialog.getByRole("button", { name: "Create" }));
    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ event_source: "hubspot", event_config: undefined }),
    );
  });

  it("preserves a saved HMAC configuration on unrelated edits and can switch back to the default", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.patch).mockResolvedValue(trigger());
    const configured = trigger({
      event_source: "webhook",
      event_config: { signature_scheme: "hmac-sha256-hex", signature_header: "x-signature" },
    });
    const { unmount } = render(
      <TriggerFormDialog agentId={AGENT_ID} open onOpenChange={vi.fn()} trigger={configured} />,
      { wrapper },
    );
    let dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText<HTMLInputElement>("Signature header").value).toBe("x-signature");
    await user.clear(dialog.getByLabelText("Signature header"));
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.type(dialog.getByLabelText("Signature header"), "x-signature");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    expect(vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1]).not.toHaveProperty("event_config");
    unmount();
    vi.mocked(apiClient.patch).mockClear();
    render(
      <TriggerFormDialog agentId={AGENT_ID} open onOpenChange={vi.fn()} trigger={configured} />,
      { wrapper },
    );
    dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("combobox", { name: "Signature format" }));
    await user.click(await screen.findByRole("option", { name: "Default relay signature" }));
    expect(dialog.queryByLabelText("Signature header")).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    expect(vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1]).toHaveProperty("event_config", {});
  });

  it("updates the signature header and encoding of an existing webhook", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.patch).mockResolvedValue(trigger());
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        onOpenChange={vi.fn()}
        trigger={trigger({ event_source: "webhook", event_config: {} })}
      />,
      { wrapper },
    );
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("combobox", { name: "Signature format" }));
    await user.click(await screen.findByRole("option", { name: "HMAC-SHA256 (hex)" }));
    await user.type(dialog.getByLabelText("Signature header"), "X-Custom-Signature");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    expect(vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1]).toHaveProperty("event_config", {
      signature_scheme: "hmac-sha256-hex",
      signature_header: "X-Custom-Signature",
    });
  });

  it("offers no schedule/event type switch - the kind is fixed by the entry point", async () => {
    const dialog = await openEvent();

    expect(dialog.queryByRole("tab", { name: "Every so often" })).toBeNull();
    expect(dialog.getByLabelText("Signing secret")).toBeInTheDocument();
  });

  it("creates an API event trigger with its signing secret", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValue(trigger());
    const dialog = await openEvent();

    await user.type(dialog.getByLabelText("Signing secret"), "a-strong-shared-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Triage it");
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: false,
      prompt: "Triage it",
      name: null,
      trigger_type: "event",
      environment_id: null,
      // `webhook` because this form is the API-trigger path: the portal grid is
      // how somebody reaches a GitHub or Gmail trigger, and defaulting to GitHub
      // here opened the card they had just chosen *instead of* GitHub on "Fires
      // on: a GitHub issue".
      event_source: "webhook",
      event_secret: "a-strong-shared-secret",
      event_config: undefined,
    });
  });

  it("inserts sample references at the cursor and previews before persisting the authored text", async () => {
    const user = userEvent.setup();
    const previewUrl = `/agents/${AGENT_ID}/triggers/preview-event-prompt`;
    const rendered =
      'Summarize <event_content>true</event_content>! in <event_content>"West"</event_content>. Repeat <event_content>"West"</event_content>.';
    vi.mocked(apiClient.post).mockImplementation(async (path) =>
      path === previewUrl ? { rendered_prompt: rendered } : trigger(),
    );
    const dialog = await openEvent();

    await user.type(dialog.getByLabelText("Signing secret"), "example-signing-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    const message = dialog.getByRole<HTMLTextAreaElement>("textbox", { name: "Message" });
    await user.type(message, "Summarize TEAM in . Repeat .");
    const team = message.value.indexOf("TEAM");
    message.setSelectionRange(team, team + "TEAM".length);
    await user.click(dialog.getByText("Event fields"));
    await user.click(dialog.getByText("Or paste example JSON"));
    const sample = {
      "team/name": { "~active": true },
      rows: [{ region: "West" }],
      untouched: "sample only",
    };
    fireEvent.change(dialog.getByLabelText("Example JSON object"), {
      target: { value: JSON.stringify(sample) },
    });
    await user.click(dialog.getByRole("button", { name: "Use example" }));
    expect(dialog.getByText('"West"')).toBeVisible();
    const token = '{{ ["team/name"]["~active"] }}';
    await user.click(dialog.getByRole("button", { name: 'Insert ["team/name"]["~active"]' }));
    expect(message).toHaveValue(`Summarize ${token} in . Repeat .`);
    expect(message).toHaveFocus();
    expect(message.selectionStart).toBe(team + token.length);
    expect(message.selectionEnd).toBe(team + token.length);
    await user.keyboard("!");
    const region = dialog.getByRole("button", { name: "Insert rows[0].region" });
    const firstPeriod = message.value.indexOf(".");
    message.setSelectionRange(firstPeriod, firstPeriod);
    await user.click(region);
    message.setSelectionRange(message.value.length - 1, message.value.length - 1);
    await user.click(region);
    const prompt = `Summarize ${token}! in {{ rows[0].region }}. Repeat {{ rows[0].region }}.`;
    expect(message).toHaveValue(prompt);
    expect(dialog.getByRole("checkbox", { name: "Use inline event fields" })).toBeChecked();
    expect(apiClient.post).not.toHaveBeenCalled();

    await user.click(dialog.getByRole("button", { name: "Preview with sample" }));
    expect(apiClient.post).toHaveBeenCalledWith(previewUrl, { prompt, sample });
    const preview = await dialog.findByRole("region", { name: "Composed prompt" });
    expect(preview).toHaveTextContent(rendered);
    expect(preview.querySelector("event_content")).toBeNull();
    fireEvent.change(message, { target: { value: `${prompt}!` } });
    expect(preview).not.toBeInTheDocument();
    fireEvent.change(message, { target: { value: prompt } });
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({
        prompt,
        event_prompt_template: true,
      }),
    );
    const save = vi.mocked(apiClient.post).mock.calls.find(([path]) => path !== previewUrl)?.[1];
    expect(JSON.stringify(save)).not.toContain("sample only");
  });

  it("opens a saved inline prompt without a sample and can restore literal rendering", async () => {
    const user = userEvent.setup();
    const prompt = "Read {{ issue.title }} and {{ issue.title }}";
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        trigger={trigger({ prompt, event_prompt_template: true })}
        onOpenChange={vi.fn()}
      />,
      { wrapper },
    );
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(prompt);
    const inline = await screen.findByRole("checkbox", { name: "Use inline event fields" });
    expect(inline).toBeChecked();
    expect(screen.queryByRole("button", { name: "Preview with sample" })).not.toBeInTheDocument();
    await user.click(inline);
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(apiClient.patch).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers/t1`,
      expect.objectContaining({ event_prompt_template: false }),
    );
    expect(vi.mocked(apiClient.patch).mock.calls[0]?.[1]).not.toHaveProperty("prompt");
  });

  it("lets an author type an inline reference without a sample", async () => {
    const user = userEvent.setup();
    render(
      <TriggerFormDialog agentId={AGENT_ID} open trigger={trigger()} onOpenChange={vi.fn()} />,
      {
        wrapper,
      },
    );
    await user.click(screen.getByText("Event fields"));
    await user.click(screen.getByRole("checkbox", { name: "Use inline event fields" }));
    const prompt = "Triage {{ issue.title }}";
    fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
      target: { value: prompt },
    });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(apiClient.patch).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers/t1`,
      expect.objectContaining({ event_prompt_template: true, prompt }),
    );
  });

  it("reveals the webhook url to paste after creating an event trigger", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    vi.mocked(apiClient.post).mockResolvedValue(
      trigger({ webhook_url: "https://api.example.com/api/v1/webhooks/triggers/github/t1" }),
    );
    render(<ControlledEventDialog />, { wrapper });
    let dialog = within(await screen.findByRole("dialog"));

    await user.type(dialog.getByLabelText("Signing secret"), "a-strong-shared-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Triage");
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(screen.queryByRole("dialog", { name: "Routine access" })).not.toBeInTheDocument();

    // The dialog does not just close: an event trigger needs its URL pasted into
    // the provider, so it stays open on that URL with a way to copy it.
    dialog = within(await screen.findByRole("dialog"));
    const url = dialog.getByLabelText<HTMLInputElement>("Webhook URL");
    expect(url.value).toBe("https://api.example.com/api/v1/webhooks/triggers/github/t1");
    // And on the secret beside it: the provider form asks for both at once, and
    // the server never echoes a raw trigger's secret back, so the dialog's own
    // copy is the last chance to read a generated one.
    expect(dialog.getByLabelText<HTMLInputElement>("Signing secret").value).toBe(
      "a-strong-shared-secret",
    );
    await user.click(
      within(url.closest("div") as HTMLElement).getByRole("button", { name: "Copy" }),
    );
    expect(writeText).toHaveBeenCalledWith(url.value);

    await user.click(dialog.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("creates a generic API trigger, which takes no filters", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ event_source: "webhook" }));
    const dialog = await openEvent();

    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "API (your own code)" }));
    await user.type(dialog.getByLabelText("Signing secret"), "a-strong-shared-secret");
    // No filter inputs for the generic webhook - filtering is the sender's job.
    expect(dialog.queryByLabelText("Subject contains")).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Handle it");
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(`/agents/${AGENT_ID}/triggers`, {
      chat_mode: "shared",
      runs_as_creator: false,
      prompt: "Handle it",
      name: null,
      trigger_type: "event",
      environment_id: null,
      event_source: "webhook",
      event_secret: "a-strong-shared-secret",
      event_config: undefined,
    });
  });

  it("creates a HubSpot trigger from the secret HubSpot issued, with nothing to generate", async () => {
    // HubSpot signs with the app's own client secret, so a generated one would
    // be a secret no delivery is ever signed with.
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValue(trigger({ event_source: "hubspot" }));
    const dialog = await openEvent();

    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "A HubSpot webhook" }));
    expect(dialog.queryByRole("button", { name: "Generate" })).toBeNull();
    expect(dialog.getByText(/Issued by the provider/)).toBeInTheDocument();
    expect(dialog.getByLabelText("Signing secret")).toHaveAttribute(
      "placeholder",
      "Paste the secret the provider shows",
    );
    await user.type(dialog.getByLabelText("Signing secret"), "hubspot-app-client-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Qualify the deal");
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({
        event_source: "hubspot",
        event_secret: "hubspot-app-client-secret",
      }),
    );
  });

  it("offers Zendesk with its own instructions", async () => {
    const user = userEvent.setup();
    const dialog = await openEvent();

    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "A Zendesk webhook" }));

    expect(dialog.getByText(/Create a Zendesk webhook pointing at this URL/)).toBeInTheDocument();
  });

  it("uses a shared Linear secret and shows the webhook URL", async () => {
    const user = userEvent.setup();
    const url = "https://api.example.com/api/v1/webhooks/triggers/linear/t1";
    vi.mocked(apiClient.post).mockResolvedValue(
      trigger({ event_source: "linear", webhook_url: url }),
    );
    const dialog = await openEvent();

    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    await user.click(await screen.findByRole("option", { name: "A Linear webhook" }));
    expect(dialog.queryByRole("button", { name: "Generate" })).toBeNull();
    expect(dialog.getByText(/Keep it to create the Linear webhook/)).toBeVisible();
    await user.type(dialog.getByLabelText("Signing secret"), "linear-signing-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Triage the issue");
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      `/agents/${AGENT_ID}/triggers`,
      expect.objectContaining({ event_source: "linear", event_secret: "linear-signing-secret" }),
    );
    expect(screen.queryByRole("dialog", { name: "Routine access" })).not.toBeInTheDocument();
    const createdDialog = within(await screen.findByRole("dialog", { name: "One more step" }));
    expect(createdDialog.getByLabelText<HTMLInputElement>("Webhook URL").value).toBe(url);
    expect(createdDialog.getByText(/Linear API accepts both/)).toBeInTheDocument();
    expect(createdDialog.getByLabelText<HTMLInputElement>("Signing secret").value).toBe(
      "linear-signing-secret",
    );
  });

  it("does not offer Gmail at all, because this form is the signed-POST one", async () => {
    // Gmail is read from a connected mailbox: no inbound door, no per-trigger
    // secret. Offering it here would put a Signing secret field on a source that
    // has none, so it is created from its portal card instead (#1068).
    const user = userEvent.setup();
    const dialog = await openEvent();

    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));

    expect(await screen.findByRole("option", { name: "A GitHub issue" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /email/i })).toBeNull();
    expect(screen.queryByRole("option", { name: /Gmail/i })).toBeNull();
  });

  it("fills the signing secret with a generated one", async () => {
    const user = userEvent.setup();
    const dialog = await openEvent();

    await user.click(dialog.getByRole("button", { name: "Generate" }));

    expect(
      dialog.getByLabelText<HTMLInputElement>("Signing secret").value.length,
    ).toBeGreaterThanOrEqual(16);
  });

  it("offers the source's message templates and prefills the prompt from one", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/me/permissions") return { permissions: [] };
      if (path === "/trigger-templates") {
        return {
          items: [
            {
              key: "github_triage",
              label: "Triage the new issue",
              description: "Propose a priority and labels",
              prompt: "Triage this issue.",
              trigger_type: "event",
              event_source: "github",
            },
            {
              key: "email_reply",
              label: "Draft a reply",
              description: "Answer the sender",
              prompt: "Draft a reply.",
              trigger_type: "event",
              event_source: "gmail",
            },
            {
              key: "webhook_handle",
              label: "Act on the payload",
              description: "Do something with what was posted",
              prompt: "Act on this payload.",
              trigger_type: "event",
              event_source: "webhook",
            },
          ],
          total: 3,
        };
      }
      return { items: [], total: 0 };
    });
    const dialog = await openEvent();

    await user.type(dialog.getByLabelText("Signing secret"), "a-strong-shared-secret");
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));

    // Only the templates written for the source picked on step one - a prompt
    // about an email makes no sense against a signed POST from your own code, and
    // neither does one about a GitHub issue.
    await user.click(dialog.getByRole("button", { name: "Start from a template" }));
    expect(screen.queryByRole("button", { name: /Draft a reply/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Triage the new issue/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: /Act on the payload/ }));
    expect(dialog.getByLabelText<HTMLTextAreaElement>("Message").value).toBe(
      "Act on this payload.",
    );
  });

  it("marks each event source in the Fires on picker", async () => {
    const user = userEvent.setup();
    const dialog = await openEvent();

    await user.click(dialog.getByRole("combobox", { name: "Fires on" }));
    // Every source carries a mark beside its name, not three bare words.
    const option = await screen.findByRole("option", { name: "API (your own code)" });
    expect(option.querySelector("svg")).not.toBeNull();
  });
});

it("refuses an invalid budget without removing the saved spending cap", async () => {
  serve();
  vi.mocked(apiClient.patch).mockResolvedValue(trigger({ monthly_budget_usd: null }));
  render(
    <TriggerFormDialog
      agentId={AGENT_ID}
      open
      onOpenChange={vi.fn()}
      trigger={trigger({ monthly_budget_usd: "10" })}
    />,
    { wrapper },
  );
  const dialog = within(await screen.findByRole("dialog"));
  const budget = dialog.getByLabelText("Monthly budget (USD, optional)");
  fireEvent.change(budget, { target: { value: "-2" } });
  expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(
    dialog.getByText("Enter a positive amount, or leave blank to remove this limit."),
  ).toBeVisible();
  expect(apiClient.patch).not.toHaveBeenCalled();
  fireEvent.change(budget, { target: { value: "" } });
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
  expect(vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1]).toHaveProperty(
    "monthly_budget_usd",
    null,
  );
});

it("keeps a new schedule on configuration until its budget is valid", async () => {
  serve();
  render(<TriggerFormDialog agentId={AGENT_ID} open onOpenChange={vi.fn()} />, { wrapper });
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.change(dialog.getByLabelText("Monthly budget (USD, optional)"), {
    target: { value: "not a number" },
  });
  expect(dialog.getByRole("button", { name: "Create" })).toBeDisabled();
  expect(apiClient.post).not.toHaveBeenCalled();
});

it("locks edited trigger fields and dismissal until a refused save restores the draft", async () => {
  let reject!: (reason: Error) => void;
  vi.mocked(apiClient.patch).mockImplementationOnce(
    () =>
      new Promise((_resolve, refuse) => {
        reject = refuse;
      }),
  );
  const onOpenChange = vi.fn();
  render(
    <TriggerFormDialog agentId={AGENT_ID} open trigger={trigger()} onOpenChange={onOpenChange} />,
    { wrapper },
  );
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(dialog.getByLabelText("Name"), "Customer review");
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
  expect(dialog.getByLabelText("Name")).toBeDisabled();
  expect(dialog.getByRole("textbox", { name: "Message" })).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Preview" })).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Cancel" })).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Close" })).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Run now" })).toBeDisabled();
  await userEvent.keyboard("{Escape}");
  expect(onOpenChange).not.toHaveBeenCalled();
  reject(new Error("Controlled save refusal"));
  await waitFor(() => expect(dialog.getByLabelText("Name")).toBeEnabled());
  expect(dialog.getByLabelText("Name")).toHaveValue("Customer review");
  expect(dialog.getByRole("textbox", { name: "Message" })).toHaveValue("Triage it");
  expect(onOpenChange).not.toHaveBeenCalled();
});

it.each([undefined, "members", "contributors", "anyone"])(
  "shows and preserves the stored author policy %s",
  async (authors) => {
    serve();
    const user = userEvent.setup();
    const config = {
      ...(authors ? { authors } : {}),
      mention: "@agent",
      event: "issue_comment",
      ignore_login: "connected-user",
    };
    vi.mocked(apiClient.patch).mockResolvedValue(trigger());
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        onOpenChange={vi.fn()}
        trigger={trigger({ event_config: config })}
      />,
      { wrapper },
    );
    const dialog = within(await screen.findByRole("dialog"));
    expect(
      dialog.getByRole("combobox", { name: "Whose events can start this routine" }),
    ).toHaveValue(authors ?? "members");
    fireEvent.change(dialog.getByLabelText("Mention phrase"), { target: { value: "@reviewer" } });
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    expect(vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1]).toHaveProperty("event_config", {
      ...config,
      mention: "@reviewer",
    });
  },
);

it("saves an explicitly widened author policy", async () => {
  serve();
  const user = userEvent.setup();
  vi.mocked(apiClient.patch).mockResolvedValue(trigger());
  render(<TriggerFormDialog agentId={AGENT_ID} open onOpenChange={vi.fn()} trigger={trigger()} />, {
    wrapper,
  });
  const dialog = within(await screen.findByRole("dialog"));
  await user.selectOptions(
    dialog.getByRole("combobox", { name: "Whose events can start this routine" }),
    "contributors",
  );
  await user.click(dialog.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
  expect(vi.mocked(apiClient.patch).mock.calls.at(-1)?.[1]).toHaveProperty("event_config", {
    authors: "contributors",
  });
});

describe("a routine that answers in a room (#3902)", () => {
  const edit = async (over: Parameters<typeof trigger>[0] = {}) => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path.endsWith("/access")) return routineAccessFixture();
      if (path.startsWith("/rooms?")) return { items: [room()], total: 1 };
      return path === "/me/permissions" ? { permissions: [] } : { items: [], total: 0 };
    });
    useAuthStore.setState({ user: { id: "u-maker" } as never });
    render(
      <TriggerFormDialog
        agentId={AGENT_ID}
        open
        onOpenChange={vi.fn()}
        trigger={trigger({ created_by_user_id: "u-maker", ...over })}
      />,
      { wrapper },
    );
    const dialog = within(await screen.findByRole("dialog"));
    return { dialog, field: await dialog.findByRole("combobox", { name: "Post in a room" }) };
  };
  const saved = async (dialog: Awaited<ReturnType<typeof edit>>["dialog"]) => {
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(apiClient.patch).toHaveBeenCalled());
    return vi.mocked(apiClient.patch).mock.calls.at(-1)![1];
  };

  it("is given one, keeping the chat it runs in", async () => {
    const { dialog, field } = await edit({ chat_mode: "shared" });
    await userEvent.selectOptions(field, "Launch");
    expect(await saved(dialog)).toMatchObject({
      answer_to: "conversation",
      delivery_conversation_id: "r-launch",
      chat_mode: "shared",
    });
  });

  it("is taken out of it", async () => {
    const { dialog, field } = await edit({
      answer_to: "conversation",
      delivery_conversation_id: "r-launch",
    });
    expect(field).toHaveValue("r-launch");
    await userEvent.selectOptions(field, "No room");
    const body = await saved(dialog);
    expect(body).toMatchObject({ answer_to: "run_log" });
    expect(body).not.toHaveProperty("delivery_conversation_id");
  });
});
