import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PortalTriggerDialog } from "./portal-trigger-dialog";
import { apiClient } from "@/lib/api-client";
import type { PortalCatalogEntry } from "@/types/portals";
import { useAgentSelectionStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const GITHUB: PortalCatalogEntry = {
  key: "github",
  name: "GitHub",
  description: "…",
  category: "development",
  icon: "github",
  event_source: "github",
  delivery: "auto_webhook",
  webhook_admin_scopes: ["admin:repo_hook"],
  target_kind: "repo",
  connection_catalog_key: "github",
  connection_id: null,
  connection_state: null,
  connection_covers_webhook_scopes: false,
  connection_covers_write_scopes: false,
  poll_interval_minutes: null,
  connect_blocked_by: null,
  oauth_app_kind: "github_oauth_app",
  presets: [
    { key: "issue_opened", label: "New issue opened", description: "…", target_required: true },
  ],
};

const GMAIL: PortalCatalogEntry = {
  key: "google",
  name: "Gmail",
  description: "…",
  category: "productivity",
  icon: "gmail",
  event_source: "gmail",
  delivery: "polling",
  webhook_admin_scopes: [],
  target_kind: null,
  connection_catalog_key: null,
  connection_id: null,
  connection_state: null,
  connection_covers_webhook_scopes: false,
  connection_covers_write_scopes: false,
  poll_interval_minutes: null,
  connect_blocked_by: null,
  oauth_app_kind: "google_oauth_app",
  presets: [
    { key: "any_message", label: "Any new message", description: "…", target_required: false },
  ],
};

const FILES: PortalCatalogEntry = {
  ...GMAIL,
  key: "microsoft_files",
  name: "OneDrive & SharePoint",
  icon: "sharepoint",
  event_source: "microsoft_files",
  oauth_app_kind: "microsoft_oauth_app",
  presets: [{ key: "new_files", label: "New files", description: "…", target_required: false }],
};

const TRACKER: PortalCatalogEntry = {
  key: "tracker",
  name: "Tracker",
  description: "…",
  category: "productivity",
  icon: "linear",
  event_source: "webhook",
  delivery: "manual",
  webhook_admin_scopes: [],
  target_kind: null,
  connection_catalog_key: null,
  connection_id: null,
  connection_state: null,
  connection_covers_webhook_scopes: false,
  connection_covers_write_scopes: false,
  poll_interval_minutes: null,
  connect_blocked_by: null,
  oauth_app_kind: null,
  presets: [{ key: "new_ticket", label: "A new ticket", description: "…", target_required: false }],
};

function agent(id: string, name: string, status = "published", can_run = true) {
  return {
    id,
    slug: name.toLowerCase().replaceAll(" ", "-"),
    name,
    status,
    description: null,
    has_avatar: false,
    can_run,
  };
}

function serve(targets: { id: string; label: string }[] = [], scope: "own" | "shared" = "shared") {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/me/permissions") return { permissions: [{ permission: "mcp:manage", scope }] };
    if (path === "/agents") return { items: [agent("a1", "Analyst")], total: 1 };
    if (path.includes("/targets")) return { items: targets, total: targets.length };
    // Any agent's environments and triggers.
    return { items: [], total: 0 };
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  useAgentSelectionStore.getState().setDefault("a1");
});

describe("PortalTriggerDialog", () => {
  it("inserts a sample field into the message for an existing provider preset", async () => {
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<PortalTriggerDialog portal={GMAIL} connectionId="mail" open onOpenChange={vi.fn()} />, {
      wrapper,
    });

    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: /Any new message/ }));
    await user.click(dialog.getByRole("button", { name: "Continue" }));
    await user.type(dialog.getByLabelText("Message"), "Summarize ");
    await user.click(dialog.getByText("Event fields"));
    await user.click(dialog.getByText("Or paste example JSON"));
    fireEvent.change(dialog.getByLabelText("Example JSON object"), {
      target: { value: JSON.stringify({ subject: "Review tomorrow", sender: "example" }) },
    });
    await user.click(dialog.getByRole("button", { name: "Use example" }));
    await user.click(dialog.getByRole("button", { name: "Insert subject" }));
    await user.click(dialog.getByRole("button", { name: "Create" }));

    expect(apiClient.post).toHaveBeenCalledWith(
      "/agents/a1/triggers",
      expect.objectContaining({
        portal_key: "google",
        preset_key: "any_message",
        prompt: "Summarize {{ subject }}",
        event_prompt_template: true,
      }),
    );
  });

  it.each([null, "contributors", "anyone"])(
    "creates from a preset with the chosen author policy %s",
    async (authors) => {
      const user = userEvent.setup();
      serve([{ id: "acme/repo", label: "acme/repo" }]);
      vi.mocked(apiClient.post).mockResolvedValue({});
      render(
        <PortalTriggerDialog portal={GITHUB} connectionId="o1" open onOpenChange={vi.fn()} />,
        {
          wrapper,
        },
      );

      const dialog = await screen.findByRole("dialog");
      await user.click(within(dialog).getByRole("button", { name: /New issue opened/ }));
      const authorFilter = within(dialog).getByRole("combobox", {
        name: "Whose events can start this routine",
      });
      expect(authorFilter).toHaveValue("members");
      if (authors) await user.selectOptions(authorFilter, authors);
      // The target Select is populated from the connected account.
      await user.click(await within(dialog).findByRole("combobox", { name: "Repository" }));
      await user.click(await screen.findByRole("option", { name: "acme/repo" }));
      await user.click(within(dialog).getByRole("button", { name: "Continue" }));
      await user.type(within(dialog).getByLabelText("Message"), "Triage it");
      await user.click(within(dialog).getByRole("button", { name: "Create" }));

      await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
      const [path, payload] = vi.mocked(apiClient.post).mock.calls[0] as [
        string,
        Record<string, unknown>,
      ];
      expect(path).toBe("/agents/a1/triggers");
      expect(payload).toMatchObject({
        prompt: "Triage it",
        trigger_type: "event",
        portal_key: "github",
        preset_key: "issue_opened",
        connection_id: "o1",
        target: "acme/repo",
      });
      // The server mints and seals the secret from the preset; the client sends none.
      expect(payload).not.toHaveProperty("event_secret");
      expect(payload).not.toHaveProperty("event_source");
      // A portal with no filters shows no inputs and sends no event_config.
      expect(within(dialog).queryByLabelText("Subject contains")).toBeNull();
      expect(within(dialog).queryByLabelText("Sender contains")).toBeNull();
      if (authors) expect(payload).toHaveProperty("event_config", { authors });
      else expect(payload).not.toHaveProperty("event_config");
    },
  );

  it("sends the Gmail subject and sender filters as event_config", async () => {
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "polling",
      webhook_url: null,
      reveal_secret: null,
    });
    render(<PortalTriggerDialog portal={GMAIL} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Any new message/ }));
    await user.type(within(dialog).getByLabelText("Subject contains"), "invoice");
    await user.type(within(dialog).getByLabelText("Sender contains"), "billing@acme.com");
    // A sender filter is a trust decision, and the form says what makes it hold.
    expect(within(dialog).getByText(/sender's domain signed/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText("Message"), "Read it");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const [, payload] = vi.mocked(apiClient.post).mock.calls[0] as [
      string,
      Record<string, unknown>,
    ];
    expect(payload).toMatchObject({
      portal_key: "google",
      preset_key: "any_message",
      event_config: { subject_contains: "invoice", sender_contains: "billing@acme.com" },
    });
  });

  it("keeps the OneDrive folder available without offering a SharePoint site at own scope", async () => {
    const user = userEvent.setup();
    serve([], "own");
    render(<PortalTriggerDialog portal={FILES} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /New files/ }));
    expect(within(dialog).getByLabelText("Folder")).toBeEnabled();
    expect(within(dialog).queryByLabelText("SharePoint site")).not.toBeInTheDocument();
  });

  it("asks a OneDrive/SharePoint trigger where to look, blank meaning the own drive", async () => {
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "polling",
      webhook_url: null,
      reveal_secret: null,
    });
    render(<PortalTriggerDialog portal={FILES} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /New files/ }));
    // Where, not a filter: the generic "blank fires on everything" would mislead.
    expect(within(dialog).getByText(/Leave blank for your own OneDrive/)).toBeInTheDocument();
    await user.type(
      within(dialog).getByLabelText("SharePoint site"),
      "https://contoso.sharepoint.com/sites/Finance",
    );
    await user.type(within(dialog).getByLabelText("Folder"), "Invoices");
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText("Message"), "File it");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const [, payload] = vi.mocked(apiClient.post).mock.calls[0] as [
      string,
      Record<string, unknown>,
    ];
    expect(payload).toMatchObject({
      portal_key: "microsoft_files",
      event_config: {
        site_url: "https://contoso.sharepoint.com/sites/Finance",
        folder_path: "Invoices",
      },
    });
  });

  it("offers no filter fields for a source that filters nothing", async () => {
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "manual",
      webhook_url: "https://api.example.com/api/v1/webhooks/triggers/webhook/t1",
      reveal_secret: null,
    });
    render(
      <PortalTriggerDialog portal={TRACKER} connectionId={null} open onOpenChange={vi.fn()} />,
      {
        wrapper,
      },
    );

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /A new ticket/ }));
    // Filters are driven off the source, not hardcoded: the API source takes
    // none, so the email fields must not leak into its form.
    expect(within(dialog).queryByLabelText("Subject contains")).toBeNull();
    expect(within(dialog).queryByLabelText("Sender contains")).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText("Message"), "Handle the ticket");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const [, payload] = vi.mocked(apiClient.post).mock.calls[0] as [
      string,
      Record<string, unknown>,
    ];
    expect(payload).toMatchObject({ portal_key: "tracker", preset_key: "new_ticket" });
    expect(payload.event_config).toBeUndefined();
  });

  it("omits event_config when both email filters are left blank", async () => {
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "polling",
      webhook_url: null,
      reveal_secret: null,
    });
    render(<PortalTriggerDialog portal={GMAIL} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Any new message/ }));
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText("Message"), "Read it");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    const [, payload] = vi.mocked(apiClient.post).mock.calls[0] as [
      string,
      Record<string, unknown>,
    ];
    expect(payload).not.toHaveProperty("event_config");
  });

  it("falls back to a free-text target when the account lists none", async () => {
    const user = userEvent.setup();
    serve([]);
    render(<PortalTriggerDialog portal={GITHUB} connectionId="o1" open onOpenChange={vi.fn()} />, {
      wrapper,
    });

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /New issue opened/ }));

    // No Select, an editable field instead - so a target the listing missed can
    // still be typed.
    expect(within(dialog).queryByRole("combobox", { name: "Repository" })).toBeNull();
    expect(within(dialog).getByPlaceholderText("e.g. owner/repository")).toBeInTheDocument();
  });

  async function createManual(response: Record<string, unknown>) {
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue(response);
    render(<PortalTriggerDialog portal={GMAIL} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Any new message/ }));
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText("Message"), "Read it");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));
    return user;
  }

  it("hands over nothing at all for a polled portal", async () => {
    // What the user saw instead: "Add this webhook URL to your provider" and a
    // reveal-once signing secret, under a Gmail trigger - for a door that refuses
    // a delivery naming a polled source (#1068).
    const user = userEvent.setup();
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "polling",
      webhook_url: null,
      reveal_secret: null,
    });
    render(<PortalTriggerDialog portal={GMAIL} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /Any new message/ }));
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText("Message"), "Read it");
    await user.click(within(dialog).getByRole("button", { name: "Create" }));

    expect(await screen.findByText(/connected service is checked every minute/)).toBeVisible();
    expect(screen.queryByLabelText("Webhook URL")).toBeNull();
    expect(screen.queryByLabelText("Signing secret")).toBeNull();
    expect(screen.queryByText(/add this webhook URL/i)).toBeNull();
  });

  it("reveals the webhook URL when the result is a manual delivery", async () => {
    await createManual({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "manual",
      webhook_url: "https://api.example.com/api/v1/webhooks/triggers/webhook/t1",
      reveal_secret: null,
    });

    expect(
      await screen.findByDisplayValue(
        "https://api.example.com/api/v1/webhooks/triggers/webhook/t1",
      ),
    ).toBeInTheDocument();
    // A manual portal carries no connection, so none is sent.
    const [, payload] = vi.mocked(apiClient.post).mock.calls[0] as [
      string,
      Record<string, unknown>,
    ];
    expect(payload).not.toHaveProperty("connection_id");
  });

  it("reveals the reveal-once signing secret with a copy button when one is returned", async () => {
    const user = await createManual({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "manual",
      webhook_url: "https://api.example.com/api/v1/webhooks/triggers/webhook/t1",
      reveal_secret: "s3cr3t-sign-me",
    });

    // The secret is shown so the user can wire their relay to sign deliveries.
    expect(await screen.findByLabelText("Signing secret")).toHaveValue("s3cr3t-sign-me");
    expect(screen.getByText(/won't be shown again/)).toBeInTheDocument();

    const copy = vi.fn();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: copy },
      configurable: true,
    });
    // Two copy buttons now (URL and secret); the secret's is the last.
    const copyButtons = screen.getAllByRole("button", { name: "Copy" });
    await user.click(copyButtons[copyButtons.length - 1] as HTMLElement);
    expect(copy).toHaveBeenCalledWith("s3cr3t-sign-me");
  });

  it("shows no secret field when the manual result carries none", async () => {
    await createManual({
      id: "t1",
      trigger_type: "event",
      delivery_mode: "manual",
      webhook_url: "https://api.example.com/api/v1/webhooks/triggers/webhook/t1",
      reveal_secret: null,
    });

    await screen.findByDisplayValue("https://api.example.com/api/v1/webhooks/triggers/webhook/t1");
    expect(screen.queryByLabelText("Signing secret")).toBeNull();
  });
});

it("blocks closing and stepping back while a portal write is pending", async () => {
  serve([{ id: "acme/repo", label: "acme/repo" }]);
  let reject!: (reason: Error) => void;
  vi.mocked(apiClient.post).mockImplementationOnce(
    () =>
      new Promise((_resolve, refuse) => {
        reject = refuse;
      }),
  );
  const onOpenChange = vi.fn();
  render(
    <PortalTriggerDialog portal={GITHUB} connectionId="o1" open onOpenChange={onOpenChange} />,
    { wrapper },
  );
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(dialog.getByRole("button", { name: /New issue opened/ }));
  await userEvent.click(await dialog.findByRole("combobox", { name: "Repository" }));
  await userEvent.click(await screen.findByRole("option", { name: "acme/repo" }));
  await userEvent.click(dialog.getByRole("button", { name: "Continue" }));
  await userEvent.type(dialog.getByLabelText("Message"), "Triage it");
  await userEvent.click(dialog.getByRole("button", { name: "Create" }));
  await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
  expect(dialog.getByLabelText("Message")).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Close" })).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Back" })).toBeDisabled();
  await userEvent.keyboard("{Escape}");
  expect(onOpenChange).not.toHaveBeenCalled();
  reject(new Error("Controlled portal refusal"));
  await waitFor(() => expect(dialog.getByLabelText("Message")).toBeEnabled());
  expect(dialog.getByLabelText("Message")).toHaveValue("Triage it");
  expect(onOpenChange).not.toHaveBeenCalled();
});

it("does not borrow creator identity during administrator impersonation", async () => {
  const previous = useAuthStore.getState().user;
  useAuthStore.setState({
    user: {
      id: "person",
      email: "person@example.com",
      is_active: true,
      created_at: "2026-11-23T00:00:00Z",
      impersonation: {
        session_id: "session",
        impersonator: { id: "admin", email: "admin@example.com" },
        expires_at: "2026-11-24T00:00:00Z",
      },
    },
  });
  try {
    serve();
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<PortalTriggerDialog portal={GMAIL} connectionId={null} open onOpenChange={vi.fn()} />, {
      wrapper,
    });
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: /Any new message/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Continue" }));
    await userEvent.type(dialog.getByLabelText("Message"), "Check incoming messages");
    await userEvent.click(dialog.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/agents/a1/triggers",
        expect.objectContaining({ runs_as_creator: false }),
      ),
    );
  } finally {
    useAuthStore.setState({ user: previous });
  }
});
