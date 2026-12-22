import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CustomRolesCard } from "./custom-roles-card";
import { roleChanges } from "./custom-role-editor";
import { apiClient } from "@/lib/api-client";
import { toast } from "sonner";
import { qk } from "@/lib/query-keys";
import type { MyPermissions, RoleCatalog } from "@/types/permissions";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      get: vi.fn(),
      post: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
    },
  };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const AUDITOR = {
  name: "Auditor",
  custom_role_id: "r-1",
  version: "original",
  description: "Reads everything",
  holder_count: 3,
  permissions: [{ permission: "agents:view" as const, scope: "shared" as const }],
};

function catalog(manages: boolean): RoleCatalog {
  return {
    all_permissions: ["agents:view", "audit:read", "roles:manage"],
    resource_permissions: ["agents:view"],
    roles: [
      { name: "owner", permissions: [] },
      {
        ...AUDITOR,
        permissions: [...AUDITOR.permissions, { permission: "audit:read", scope: "none" }],
      },
    ],
    not_in_custom_roles: ["roles:manage"],
    can_manage_roles: manages,
  };
}

/** The caller: `agents:view` only as far as `shared`, and `audit:read`. */
const ME: MyPermissions = {
  organization_id: "org-1",
  user_id: "u-1",
  role: "admin",
  is_app_admin: false,
  permissions: [
    { permission: "agents:view", scope: "shared" },
    { permission: "audit:read", scope: "all" },
    { permission: "roles:manage", scope: "all" },
  ],
};

function mount({
  data = catalog(true),
  me = ME,
  currentRoleId,
}: {
  data?: RoleCatalog;
  me?: MyPermissions;
  currentRoleId?: string;
} = {}) {
  vi.mocked(apiClient.get).mockImplementation((url: string) =>
    url.startsWith("/me/permissions")
      ? Promise.resolve(me)
      : Promise.resolve({ items: [], total: 0 }),
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const view = render(<CustomRolesCard catalog={data} currentRoleId={currentRoleId} />, {
    wrapper,
  });
  return { ...view, client };
}

describe("the organization's custom roles", () => {
  beforeEach(() => vi.clearAllMocks());

  it("offers a first role when the organization only has built-in roles", () => {
    const data = catalog(true);
    data.roles = data.roles.filter((role) => !role.custom_role_id);
    mount({ data });
    expect(screen.getByText("No custom roles yet.")).toBeVisible();
    expect(screen.getByRole("button", { name: "New role" })).toBeEnabled();
  });

  it("lists each role with how many people hold it", () => {
    mount();
    expect(screen.getByText("Auditor")).toBeInTheDocument();
    expect(screen.getByText(/3 people hold it/)).toBeInTheDocument();
  });

  it("offers no controls to somebody who may not manage roles", () => {
    mount({ data: catalog(false), currentRoleId: AUDITOR.custom_role_id });
    expect(screen.getByText("You")).toBeVisible();
    expect(screen.queryByRole("button", { name: "New role" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit Auditor" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete Auditor" })).toBeNull();
  });

  it("rejects a whitespace-only name even when the form is submitted directly", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "New role" }));
    const dialog = within(await screen.findByRole("dialog"));
    const name = dialog.getByLabelText<HTMLInputElement>("Name");
    await userEvent.type(name, "  ");
    expect(dialog.getByRole("button", { name: "Create role" })).toBeDisabled();
    if (!name.form) throw new Error("Missing role form");
    name.form.requestSubmit();
    expect(apiClient.post).not.toHaveBeenCalled();
    expect(name).toHaveValue("  ");
  });

  it("uses the API ID to preview a permission the console cannot name yet", async () => {
    const next = catalog(true);
    next.all_permissions.push("reports:export");
    const me: MyPermissions = {
      ...ME,
      permissions: [...ME.permissions, { permission: "reports:export", scope: "all" }],
    };
    mount({ data: next, me });
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = within(await screen.findByRole("dialog"));
    const select = dialog.getByLabelText("Scope for reports:export");
    await waitFor(() => expect(select).toBeEnabled());
    await userEvent.click(select);
    await userEvent.click(screen.getByRole("option", { name: "Allowed" }));
    expect(dialog.getByRole("status")).toHaveTextContent("They gain: reports:export");
  });

  it("defines a role from what the caller holds, never wider and never role administration", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    mount();
    await userEvent.click(screen.getByRole("button", { name: "New role" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Reviewer");

    // Administering roles is never offered.
    expect(within(dialog).queryByText("roles:manage")).toBeNull();
    // `agents:view` is held as far as `shared`, so `team` and `all` are not offered.
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Scope for agents:view")).toBeEnabled(),
    );
    await userEvent.click(within(dialog).getByLabelText("Scope for agents:view"));
    expect(screen.getByRole("option", { name: "Shared" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "All" })).toBeNull();
    await userEvent.click(screen.getByRole("option", { name: "Shared" }));

    await userEvent.click(within(dialog).getByRole("button", { name: "Create role" }));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/roles/custom", {
        name: "Reviewer",
        description: null,
        permissions: { "agents:view": "shared" },
      }),
    );
  });

  it("says who a change reaches and what they gain before it is saved", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({});
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Scope for audit:read")).toBeEnabled(),
    );
    await userEvent.click(within(dialog).getByLabelText("Scope for audit:read"));
    await userEvent.click(screen.getByRole("option", { name: "Allowed" }));

    const summary = within(dialog).getByRole("status");
    expect(summary).toHaveTextContent("3 people hold this role");
    expect(summary).toHaveTextContent("They gain: Audit log · Read");
    expect(summary).toHaveTextContent("API keys change too");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save role" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/roles/custom/r-1", {
        expected_version: "original",
        permissions: { "agents:view": "shared", "audit:read": "all" },
      }),
    );
  });

  it("drops a removed grant and never sends explicit none entries back", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({});
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = await screen.findByRole("dialog");
    const scope = within(dialog).getByLabelText("Scope for agents:view");
    await waitFor(() => expect(scope).toBeEnabled());
    await userEvent.click(scope);
    await userEvent.click(screen.getByRole("option", { name: "Not allowed" }));
    expect(within(dialog).getByRole("status")).toHaveTextContent("They lose: Agents · View");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save role" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/roles/custom/r-1", {
        expected_version: "original",
        permissions: {},
      }),
    );
  });

  it("filters by translated names and assigned scopes without saving on Enter", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = within(await screen.findByRole("dialog"));
    const search = dialog.getByRole("textbox", { name: "Search permissions…" });
    await userEvent.type(search, "audit log{Enter}");
    expect(dialog.getByText("audit:read")).toBeVisible();
    expect(dialog.queryByText("agents:view")).toBeNull();
    await userEvent.click(dialog.getByRole("checkbox", { name: "Granted only" }));
    expect(dialog.getByText("No permissions match your search")).toBeVisible();
    await userEvent.clear(search);
    expect(dialog.getByText("agents:view")).toBeVisible();
    expect(dialog.queryByText("audit:read")).toBeNull();
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("keeps the editor and draft open if the server refuses a save", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(new Error("Cannot assign this scope"));
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText("Name"), " team");
    await userEvent.click(dialog.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(dialog.getByLabelText("Name")).toHaveValue("Auditor team");
  });

  it("preserves the original version and the description draft while live holder counts change", async () => {
    vi.mocked(apiClient.patch).mockRejectedValue(new Error("Role changed"));
    const snapshot = (count: number, version: string) => ({
      ...catalog(true),
      roles: [{ ...AUDITOR, holder_count: count, version }],
    });
    const { rerender } = mount({ data: snapshot(0, "original") });
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText("Description"), " now");
    const scope = dialog.getByLabelText("Scope for agents:view");
    await userEvent.click(scope);
    await userEvent.click(screen.getByRole("option", { name: "Not allowed" }));
    for (const count of [0, 1, 0]) {
      rerender(<CustomRolesCard catalog={snapshot(count, "newer")} />);
      expect(dialog.getByRole("status")).toHaveTextContent(count ? /1 person/ : /Nobody/);
    }
    await userEvent.click(scope);
    await userEvent.click(screen.getByRole("option", { name: "Shared" }));
    await userEvent.click(dialog.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(apiClient.patch).toHaveBeenCalledWith("/roles/custom/r-1", {
      description: "Reads everything now",
      expected_version: "original",
    });
    expect(dialog.getByLabelText("Description")).toHaveValue("Reads everything now");
  });

  it("invalidates cached Discord mappings when a custom role is renamed", async () => {
    vi.mocked(apiClient.patch).mockResolvedValue({});
    const { client } = mount();
    const key = qk.channelBots.discordRoleMappings("bot");
    client.setQueryData(key, [{ custom_role_name: "Auditor" }]);
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText("Name"), " team");
    await userEvent.click(dialog.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(client.getQueryState(key)?.isInvalidated).toBe(true));
  });

  it("deletes a role after asking", async () => {
    vi.mocked(apiClient.delete).mockResolvedValue(undefined);
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Delete Auditor" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete role" }));
    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith("/roles/custom/r-1"));
  });
});

describe("a role with nothing but a name", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lists it, and a narrowing names only what is lost", async () => {
    const bare = {
      name: "Reader",
      custom_role_id: "r-2",
      permissions: [{ permission: "agents:view" as const, scope: "shared" as const }],
    };
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      url.startsWith("/me/permissions")
        ? Promise.resolve(ME)
        : Promise.resolve({ items: [], total: 0 }),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <CustomRolesCard
          catalog={{
            all_permissions: ["agents:view"],
            resource_permissions: ["agents:view"],
            roles: [bare],
            can_manage_roles: true,
          }}
        />
      </QueryClientProvider>,
    );
    expect(screen.getByText("Nobody holds it")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit Reader" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() =>
      expect(within(dialog).getByLabelText("Scope for agents:view")).toBeEnabled(),
    );
    await userEvent.click(within(dialog).getByLabelText("Scope for agents:view"));
    await userEvent.click(screen.getByRole("option", { name: "Own" }));
    const summary = within(dialog).getByRole("status");
    expect(summary).toHaveTextContent("Nobody holds this role yet.");
    expect(summary).toHaveTextContent("They lose: Agents · View (Shared → Own)");
    expect(summary).not.toHaveTextContent("They gain");
  });
});

describe("leaving without a change", () => {
  beforeEach(() => vi.clearAllMocks());

  it("closes the editor on Escape and keeps a typed description until then", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Edit Auditor" }));
    const dialog = await screen.findByRole("dialog");
    const description = within(dialog).getByLabelText("Description");
    await userEvent.clear(description);
    await userEvent.type(description, "Audits");
    expect(description).toHaveValue("Audits");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.patch).not.toHaveBeenCalled();
  });

  it("deletes nothing when the confirmation is cancelled", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Delete Auditor" }));
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(apiClient.delete).not.toHaveBeenCalled();
  });

  it("says why a delete was refused, the server naming what still uses the role", async () => {
    vi.mocked(apiClient.delete).mockRejectedValue(new Error("Move everyone off this role first"));
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Delete Auditor" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete role" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });
});

describe("roleChanges", () => {
  it("separates what is gained or widened from what is lost or narrowed", () => {
    expect(
      roleChanges(
        { "agents:view": "all", "runs:view": "all" },
        { "agents:view": "own", "audit:read": "all", "runs:view": "all" },
      ),
    ).toEqual({ gains: ["audit:read"], losses: ["agents:view"] });
  });
});
