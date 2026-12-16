import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import { OrgHousekeeping, OrgKeyAutoRevoke } from "./org-housekeeping";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type { HousekeepingSettings } from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import type { Organization } from "@/types";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), patch: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/components/teams/housekeeping-history", () => ({ HousekeepingHistory: () => null }));

const state = vi.hoisted(() => ({ mayChange: true, tenant: "org-1" }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: (perm: string) => perm === "org:settings" && state.mayChange }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => state.tenant }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const ORG = { id: "org-1", name: "Acme" } as Organization;

function settings(overrides: Partial<HousekeepingSettings> = {}): HousekeepingSettings {
  const rule = (days: number) => ({ enabled: true, days });
  return {
    enabled: true,
    agent: rule(60),
    workflow: rule(60),
    routine_unread: rule(30),
    routine_paused: rule(30),
    knowledge_base: rule(60),
    skill: rule(60),
    mcp_connection: rule(60),
    channel_bot: rule(60),
    model_profile: rule(30),
    member_inactive: rule(30),
    member_removal: { enabled: false, days: 90 },
    api_access_unused: rule(90),
    api_access_never_used: rule(30),
    vault_key: rule(30),
    key_auto_revoke_policy: { enabled: false, days: 90 },
    delete_after_archived: rule(180),
    routine_cadence: { enabled: true },
    routine_unchanged: { enabled: true },
    kb_sync_cadence: { enabled: true },
    kb_noop_sync: { enabled: true },
    eval_schedule_unchanged: { enabled: true },
    agent_expensive_model: { enabled: true },
    auto_pause: { enabled: false },
    ...overrides,
  };
}

function row(name: string): HTMLElement {
  return screen.getByText(name).closest("li") as HTMLElement;
}

beforeEach(() => {
  vi.clearAllMocks();
  state.mayChange = true;
  state.tenant = "org-1";
  useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
  vi.mocked(apiClient.get).mockResolvedValue(settings());
  vi.mocked(apiClient.patch).mockImplementation(async () =>
    settings({ agent: { enabled: false, days: 45 } }),
  );
});

describe("the housekeeping thresholds card", () => {
  it("shows every suggestion type with its threshold", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });

    expect(
      await screen.findByRole("spinbutton", { name: "Agent with no real runs days" }),
    ).toHaveValue(60);
    expect(screen.getAllByRole("switch")).toHaveLength(23);
    expect(
      within(row("Archived, before suggesting to delete it")).getByRole("spinbutton"),
    ).toHaveValue(180);
    expect(
      screen.getByRole("spinbutton", { name: "Member who stopped acting here days" }),
    ).toHaveValue(30);
    expect(screen.queryByText(/Revoke an API key unused this long/)).toBeNull();
    expect(apiClient.get).toHaveBeenCalledWith("/housekeeping/settings");
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("sends only what changed and confirms it", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const agent = row("Agent with no real runs");

    const days = within(agent).getByRole("spinbutton");
    await userEvent.clear(days);
    await userEvent.type(days, "45");
    await userEvent.click(within(agent).getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        agent: { enabled: false, days: 45 },
      }),
    );
    expect(toast.success).toHaveBeenCalledWith("Housekeeping thresholds saved");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Save" })).toBeNull());
  });

  it("switches a pattern type off without a number of days", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const cadence = row("Routine that runs more often than it is read");

    expect(within(cadence).queryByRole("spinbutton")).toBeNull();
    await userEvent.click(within(cadence).getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        routine_cadence: { enabled: false },
      }),
    );
  });

  it("switches the automatic pause on, which is off until asked", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const autoPause = within(row("Pause unread routines and unsearched syncs automatically"));

    expect(autoPause.getByRole("switch")).not.toBeChecked();
    expect(screen.getByText(/never archives or deletes/)).toBeInTheDocument();
    await userEvent.click(autoPause.getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        auto_pause: { enabled: true },
      }),
    );
  });

  it("refreshes the planned pauses once a change is saved", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const planned = qk.housekeeping.planned("org-1", "routine");
    client.setQueryData(planned, []);
    render(
      <QueryClientProvider client={client}>
        <OrgHousekeeping org={ORG} />
      </QueryClientProvider>,
    );
    await screen.findAllByRole("switch");

    await userEvent.click(
      within(row("Pause unread routines and unsearched syncs automatically")).getByRole("switch"),
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(client.getQueryState(planned)?.isInvalidated).toBe(true));
  });

  it("offers member removal off by default, after the member review, and says it is never automatic", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const names = screen.getAllByRole("listitem").map((item) => item.textContent ?? "");
    const review = names.findIndex((name) => name.startsWith("Member who stopped acting here"));
    const removal = within(row("Remove a reviewed member inactive this long"));

    expect(names[review + 1]).toMatch(/^Remove a reviewed member inactive this long/);
    expect(removal.getByRole("switch")).not.toBeChecked();
    expect(removal.getByText(/never done on its own/)).toBeInTheDocument();
    await userEvent.click(removal.getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        member_removal: { enabled: true },
      }),
    );
  });

  it("lists the knowledge base sync patterns right under the knowledge base threshold", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const names = screen.getAllByRole("listitem").map((item) => item.textContent ?? "");
    const base = names.findIndex((name) => name.startsWith("Knowledge base nobody searches"));

    expect(names[base + 1]).toMatch(/^Knowledge base synced more often than it is searched/);
    expect(names[base + 2]).toMatch(/^Knowledge base whose scheduled syncs change nothing/);
    await userEvent.click(
      within(row("Knowledge base whose scheduled syncs change nothing")).getByRole("switch"),
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        kb_noop_sync: { enabled: false },
      }),
    );
  });

  it("switches off the eval suite pattern, listed after the channel bot threshold", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const names = screen.getAllByRole("listitem").map((item) => item.textContent ?? "");
    const bots = names.findIndex((name) => name.startsWith("Channel bot with no messages"));

    expect(names[bots + 1]).toMatch(/^Scheduled eval suite whose runs check nothing that changed/);
    await userEvent.click(
      within(row("Scheduled eval suite whose runs check nothing that changed")).getByRole("switch"),
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        eval_schedule_unchanged: { enabled: false },
      }),
    );
  });

  it("lists the costly-model pattern under agents and the model threshold after bots", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const names = screen.getAllByRole("listitem").map((item) => item.textContent ?? "");
    const agents = names.findIndex((name) => name.startsWith("Agent with no real runs"));

    expect(names[agents + 1]).toMatch(/^Rarely used agent on one of the costliest models/);
    expect(names.some((name) => name.startsWith("Model never used since it was added"))).toBe(true);
    await userEvent.click(
      within(row("Rarely used agent on one of the costliest models")).getByRole("switch"),
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        agent_expensive_model: { enabled: false },
      }),
    );
  });

  it("refuses a threshold outside the type's bounds before asking the server", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");

    const days = within(row("Archived, before suggesting to delete it")).getByRole("spinbutton");
    await userEvent.clear(days);
    await userEvent.type(days, "30");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Enter a whole number of days from 90 to 1095.",
    );
    expect(days).toHaveAttribute("aria-invalid", "true");
    expect(apiClient.patch).not.toHaveBeenCalled();

    await userEvent.type(days, "0");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("switches the unused-key revocation on from its header, within its own bounds", async () => {
    render(<OrgKeyAutoRevoke org={ORG} />, { wrapper });
    const header = await screen.findByRole("switch", { name: "Unused API keys" });
    expect(screen.getAllByRole("switch")).toHaveLength(1);
    expect(screen.queryByText(/Pause unread routines/)).toBeNull();
    const policy = row("Revoke an API key unused this long; its owner is warned a week before");
    const days = within(policy).getByRole("spinbutton");

    expect(within(policy).queryByRole("switch")).toBeNull();
    expect(header).not.toBeChecked();
    expect(days).toBeDisabled();
    expect(policy).toHaveTextContent(
      "A revoked key cannot be restored. Keep it to stop this; Remind me later doesn't.",
    );
    await userEvent.click(header);
    expect(days).toBeEnabled();
    await userEvent.clear(days);
    await userEvent.type(days, "29");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await within(policy).findByRole("alert")).toHaveTextContent(
      "Enter a whole number of days from 30 to 365.",
    );
    expect(apiClient.patch).not.toHaveBeenCalled();

    await userEvent.clear(days);
    await userEvent.type(days, "60");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        key_auto_revoke_policy: { enabled: true, days: 60 },
      }),
    );
    expect(toast.success).toHaveBeenCalledWith("Unused key revocation saved");
  });

  it("puts the server's refusal under the field it names", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(
      new ApiError(422, "Invalid request", {
        error: {
          code: "VALIDATION_ERROR",
          message: "Invalid request",
          details: { fields: [{ field: "skill.days", message: "Too many days" }] },
        },
      }),
    );
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");

    const days = within(row("Skill no agent loads")).getByRole("spinbutton");
    await userEvent.clear(days);
    await userEvent.type(days, "100");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await within(row("Skill no agent loads")).findByRole("alert")).toHaveTextContent(
      "Too many days",
    );
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("says so in a toast when the refusal names no field", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(new Error("Needs org:settings"));
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");

    await userEvent.click(within(row("Routine paused")).getByRole("switch"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Needs org:settings"));
    expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
      routine_paused: { enabled: false },
    });
  });

  it("puts the stored thresholds back when leaving discards the edit", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const days = within(row("Workflow with no runs")).getByRole("spinbutton");
    await userEvent.clear(days);
    await userEvent.type(days, "3");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toBeVisible();

    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("discard"));

    expect(days).toHaveValue(60);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(proceed).toHaveBeenCalledOnce();
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("is read-only for somebody who may not change organization settings", async () => {
    state.mayChange = false;
    render(<OrgHousekeeping org={ORG} />, { wrapper });

    for (const control of await screen.findAllByRole("switch")) expect(control).toBeDisabled();
    for (const input of screen.getAllByRole("spinbutton")) expect(input).toBeDisabled();
    expect(
      screen.getByText(
        "Only somebody who may change the organization's settings can change these thresholds.",
      ),
    ).toBeVisible();
  });

  it("disables the days of a switched-off type", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      settings({ channel_bot: { enabled: false, days: 60 } }),
    );
    render(<OrgHousekeeping org={ORG} />, { wrapper });

    await screen.findAllByRole("switch");
    const bot = row("Channel bot with no messages");
    expect(within(bot).getByRole("switch")).not.toBeChecked();
    expect(within(bot).getByRole("spinbutton")).toBeDisabled();
  });

  it("offers a retry when the thresholds cannot be loaded", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("down"));
    render(<OrgHousekeeping org={ORG} />, { wrapper });

    expect(
      await screen.findByText("The housekeeping thresholds could not be loaded."),
    ).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findAllByRole("switch")).toHaveLength(23);
  });

  it("puts the Housekeeping switch in the card header and the rules behind a closed Customise rules", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    const master = (await screen.findAllByRole("switch"))[0]!;

    expect(master).toHaveAccessibleName("Housekeeping");
    expect(master).toBeChecked();
    expect(master.closest("header")).toHaveTextContent(/^Housekeeping/);
    expect(screen.getAllByText("Housekeeping")).toHaveLength(1);
    const disclosure = screen.getByText("Customise rules").closest("details") as HTMLElement;
    expect(disclosure).not.toHaveAttribute("open");
    expect(within(disclosure).getByText("Agent with no real runs")).toBeInTheDocument();
    await userEvent.click(screen.getByText("Customise rules"));
    expect(disclosure).toHaveAttribute("open");
  });

  it("opens Customise rules and scrolls to it when a link names its anchor", async () => {
    const scroll = vi.fn();
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scroll;
    window.history.replaceState(null, "", "#housekeeping-rules");
    try {
      render(<OrgHousekeeping org={ORG} />, { wrapper });
      await screen.findAllByRole("switch");

      const disclosure = screen.getByText("Customise rules").closest("details") as HTMLElement;
      expect(disclosure).toHaveAttribute("open");
      expect(disclosure).toHaveAttribute("id", "housekeeping-rules");
      expect(scroll).toHaveBeenCalled();
    } finally {
      window.history.replaceState(null, "", "#");
      Element.prototype.scrollIntoView = original;
    }
  });

  it("opens Customise rules on a threshold it refuses", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");
    const days = within(row("Skill no agent loads")).getByRole("spinbutton");

    await userEvent.clear(days);
    await userEvent.type(days, "0");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByText("Customise rules").closest("details")).toHaveAttribute("open");
  });

  it("switches housekeeping off, hiding the rules, and sends only that", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue(settings({ enabled: false }));
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    const master = (await screen.findAllByRole("switch"))[0]!;

    await userEvent.click(master);

    expect(screen.queryByText("Customise rules")).toBeNull();
    expect(screen.queryByText("Agent with no real runs")).toBeNull();
    expect(screen.getByText(/Suggestions already open come back/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", { enabled: false }),
    );
  });

  it("shows only the switch, read-only, when housekeeping is off and may not be changed", async () => {
    state.mayChange = false;
    vi.mocked(apiClient.get).mockResolvedValue(settings({ enabled: false }));
    render(<OrgHousekeeping org={ORG} />, { wrapper });

    const master = (await screen.findAllByRole("switch"))[0]!;
    expect(screen.getAllByRole("switch")).toHaveLength(1);
    expect(master).not.toBeChecked();
    expect(master).toBeDisabled();
  });

  it("says on the key card that revocation waits while housekeeping is off", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(settings({ enabled: false }));
    render(<OrgKeyAutoRevoke org={ORG} />, { wrapper });

    expect(
      await screen.findByText(/no key is warned about or revoked until it is switched on again/),
    ).toBeVisible();
    expect(screen.getAllByRole("switch")).toHaveLength(1);
  });

  it("switches the unused-key revocation off from its header and sends only that", async () => {
    vi.mocked(apiClient.get).mockResolvedValue(
      settings({ key_auto_revoke_policy: { enabled: true, days: 90 } }),
    );
    render(<OrgKeyAutoRevoke org={ORG} />, { wrapper });
    const header = await screen.findByRole("switch", { name: "Unused API keys" });

    await userEvent.click(header);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/housekeeping/settings", {
        key_auto_revoke_policy: { enabled: false },
      }),
    );
  });

  it("puts every rule switch at the end of its row, under the header's", async () => {
    render(<OrgHousekeeping org={ORG} />, { wrapper });
    await screen.findAllByRole("switch");

    for (const name of [
      "Agent with no real runs",
      "Routine that runs more often than it is read",
    ]) {
      const item = row(name);
      expect(item.lastElementChild).toBe(within(item).getByRole("switch"));
    }
  });

  it("is not drawn on another organization's page", () => {
    state.tenant = "org-2";
    render(<OrgHousekeeping org={ORG} />, { wrapper });

    expect(screen.queryByText("Housekeeping")).toBeNull();
    expect(apiClient.get).not.toHaveBeenCalled();
  });
});
