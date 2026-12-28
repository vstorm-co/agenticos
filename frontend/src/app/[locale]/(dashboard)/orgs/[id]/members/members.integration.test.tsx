import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import MembersPage from "./page";
import {
  OrganizationSettingsLayout,
  useOrganizationSettings,
} from "@/components/orgs/organization-settings-layout";
import { ActiveOrgGuard } from "@/components/layout/active-org-guard";
import { DEFAULT_CHAT_HOME, type ConsoleExperience } from "@/lib/console-experience-api";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { useAuthStore, useOrgStore } from "@/stores";
import { permissionsOf, ROLE_CATALOG } from "@/test-utils/role-catalog";
import { assignableRoles } from "@/lib/assignable-roles";
import {
  HOUSEKEEPING_RULES,
  HOUSEKEEPING_SWITCHES,
  type HousekeepingFinding,
  type HousekeepingSettings,
} from "@/lib/housekeeping-api";
import type { MyPermissions } from "@/types/permissions";
import { Perm } from "@/types/permissions";
import type { Organization, OrgRole } from "@/types/organization";

/**
 * Which rows offer a role picker, and which offer a label instead.
 *
 * The picker used to be drawn for every row an Admin could act on and filled
 * with every role in the catalog bar `owner` - so an Admin was offered Admin,
 * and `change_role` refused it. Worse on a *peer Admin's* row: Radix draws the
 * chosen item's text in the trigger, and `admin` was not among the items, so the
 * control rendered blank (#1028).
 */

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
// The tenant is the organization in the path, so this file needs to move it.
// The rest are what `vitest.setup.ts` provides, and for its reason.
const replace = vi.fn();
const path = vi.fn(() => "/");
const query = vi.fn(() => new URLSearchParams());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace, prefetch: vi.fn() }),
  useSearchParams: () => query(),
  usePathname: () => path(),
  useParams: () => ({}),
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));

const HOUSEKEEPING_SETTINGS = Object.fromEntries([
  ...HOUSEKEEPING_RULES.map((key) => [key, { enabled: true, days: 60 }]),
  ...HOUSEKEEPING_SWITCHES.map((key) => [key, { enabled: true }]),
]) as HousekeepingSettings;

const CONSOLE_EXPERIENCE: ConsoleExperience = {
  availability: DEFAULT_CHAT_HOME,
  organization_defaults: {},
  preferences: {},
  effective: DEFAULT_CHAT_HOME,
  reminders: {
    availability: true,
    organization_defaults: {},
    preferences: {},
    effective: { enabled: true, snooze_days: 1 },
  },
};

const ME = "user-me";

/**
 * Whether the caller may change this row's role, as the *server* answers it.
 *
 * Derived rather than hardcoded, and derived the same way `MemberService.list`
 * derives it: the caller holds `roles:manage` and their own role strictly
 * outranks the role this member holds now. A fixture that returned `true` for
 * every row would test a server this one is not.
 */
function mayChangeRole(callerRole: string, targetRole: string): boolean {
  return assignableRoles(ROLE_CATALOG, callerRole).includes(targetRole as OrgRole);
}

function member(
  id: string,
  email: string,
  role: string,
  canChangeRole = false,
  source: "manual" | "directory" = "manual",
  isAppAdmin = false,
) {
  return {
    // `id` as well as `user_id`: the table keys its rows on it, and four rows
    // keyed `undefined` collapse into one.
    id: `membership-${id}`,
    user_id: id,
    email,
    // Not the email: the row prints the name *and* the address, so a name that
    // is the address makes every `findByText` ambiguous.
    full_name: email.split("@")[0],
    avatar_url: null,
    avatar_color: null,
    role,
    is_app_admin: isAppAdmin,
    joined_at: "2026-07-01T00:00:00Z",
    // The server's own answer to whether `change_role` would accept this, so the
    // page draws a selector only where a change would land rather than one whose
    // result is a 403 toast (#700).
    can_change_role: canChangeRole,
    source,
  };
}

/** Answer every request the page makes, as a caller holding `role`. */
function serve(
  role: string,
  extraPermissions: MyPermissions["permissions"] = [],
  configuration: Partial<Organization> = {},
  peerRole = "admin",
) {
  // One Owner: a row of its own only when neither the caller nor the peer holds it.
  const members = [
    member(ME, "me@acme.test", role, mayChangeRole(role, role)),
    member("user-peer", "peer@acme.test", peerRole, mayChangeRole(role, peerRole)),
    member(
      "user-deployment-admin",
      "deployment@acme.test",
      "member",
      mayChangeRole(role, "member"),
      "manual",
      true,
    ),
    member(
      "user-builder",
      "builder@acme.test",
      "builder",
      mayChangeRole(role, "builder"),
      "directory",
    ),
    ...(role === "owner" || peerRole === "owner"
      ? []
      : [member("user-owner", "owner@acme.test", "owner", mayChangeRole(role, "owner"))]),
  ];
  vi.mocked(apiClient.get).mockImplementation((url: string) => {
    if (url === "/auth/me") return Promise.resolve(useAuthStore.getState().user);
    if (url === "/users/me/console-experience") return Promise.resolve(CONSOLE_EXPERIENCE);
    if (url === "/roles/catalog") return Promise.resolve(ROLE_CATALOG);
    if (url.startsWith("/me/permissions"))
      return Promise.resolve({
        ...permissionsOf(role),
        permissions: [...permissionsOf(role).permissions, ...extraPermissions],
      });
    if (url === "/system-agents")
      return Promise.resolve({
        items: [
          {
            role: "memory_maintenance",
            enabled: false,
            model_profile_id: null,
            model_label: null,
            monthly_budget_usd: null,
            spent_this_month: "0",
            unavailable: null,
            managed_in: null,
            runs: [],
          },
        ],
      });
    if (url === "/housekeeping/settings") return Promise.resolve(HOUSEKEEPING_SETTINGS);
    if (url === "/orgs")
      return Promise.resolve({
        items: [
          {
            id: "org-1",
            name: "Acme",
            slug: "acme",
            is_personal: false,
            avatar_color: null,
            ...configuration,
          },
        ],
        total: 1,
      });
    if (url.includes("/members")) return Promise.resolve({ items: members, total: members.length });
    return Promise.resolve({ items: [], total: 0 });
  });
}

/**
 * `params` is a promise the page unwraps with `use`, so the first render
 * suspends - and a suspension inside a synchronous `act` never resolves. Awaited
 * here, which is what React's own warning asks for.
 */
async function mount(orgId = "org-1") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      {/* Before the page, as the dashboard layout has it: the guard adopts the
          organization the path names, and it has to happen before the page's
          own requests go out (#1032). */}
      <ActiveOrgGuard />
      <Suspense>
        <OrganizationSettingsLayout id={orgId}>{children}</OrganizationSettingsLayout>
      </Suspense>
    </QueryClientProvider>
  );
  const params = Promise.resolve({ id: orgId });
  const result: { view?: { rerender: (ui: ReactNode) => void } } = {};
  await act(async () => {
    result.view = render(<MembersPage params={params} />, { wrapper });
  });
  return () => result.view?.rerender(<MembersPage params={params} />);
}

/** The table cell holding `email`'s role. */
async function roleCell(email: string): Promise<HTMLElement> {
  const cell = await screen.findByText(email);
  const row = cell.closest("tr");
  if (row === null) throw new Error(`no row for ${email}`);
  return row as HTMLElement;
}

async function openMember(email: string) {
  const row = await roleCell(email);
  await userEvent.click(within(row).getByRole("button", { name: /Details for/ }));
  return within(screen.getByRole("dialog"));
}

beforeEach(() => {
  vi.clearAllMocks();
  query.mockImplementation(() => new URLSearchParams());
  window.history.replaceState({}, "", "/orgs/org-1/members");
  path.mockReturnValue("/orgs/org-1/members");
  useOrgStore.setState({ activeOrgId: "org-1", refusedOrgIds: [] });
  useAuthStore.setState({
    user: {
      id: ME,
      email: "me@acme.test",
      full_name: "Me",
      is_active: true,
      created_at: "2026-07-01T00:00:00Z",
    },
    isAuthenticated: true,
  });
});

describe("the members table's role control", () => {
  it("requires the tenant settings layout to provide page state", () => {
    expect(() => renderHook(useOrganizationSettings)).toThrow(
      "Organization settings must be rendered inside their layout",
    );
  });

  it("redirects a direct members link without reading a directory the role cannot view", async () => {
    serve("custom");
    await mount();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orgs/org-1/roles"));
    expect(screen.queryByRole("link", { name: "Members" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Groups" })).toBeNull();
    expect(
      vi
        .mocked(apiClient.get)
        .mock.calls.filter(([url]) => url.includes("/members") || url.includes("/invitations")),
    ).toEqual([]);
  });

  it("offers an Admin only the roles they outrank, on a row they may change", async () => {
    serve("admin");
    await mount();

    const details = await openMember("builder@acme.test");
    await userEvent.click(details.getByRole("combobox"));

    const labels = screen.getAllByRole("option").map((option) => option.textContent?.trim());
    expect(labels).toEqual(["builder", "operator", "member", "viewer"]);
  });

  it("offers a peer Admin no control at all, because the server would refuse it", async () => {
    // This asserted the opposite until #700, on the reading that `change_role`
    // judges the role being handed out and not the one being replaced - so an
    // Admin demoting a peer Admin to Builder was a supported action a picker
    // ought to offer. It was the hole: `remove` refuses one Admin removing
    // another, and demote-then-remove took the same authority by another door.
    // The server now refuses it, so the row shows the role as a label.
    serve("admin");
    await mount();

    const row = await roleCell("peer@acme.test");

    await waitFor(() => expect(within(row).getByText("admin")).toBeVisible());
    const details = await openMember("peer@acme.test");
    expect(details.queryByRole("combobox")).toBeNull();
  });

  it("judges the organization in its URL, not whichever one is active", async () => {
    // #1032: `X-Organization-Id` names the *active* organization on every
    // request, and the organizations list opens any org's members page without
    // switching - so this page judged Acme's members by the caller's role in
    // Globex. The guard adopts the path's organization, so what the page offers
    // is what the caller may do *there*.
    //
    // The mock answers per organization, which is what makes the difference
    // visible: an Owner of the org in the URL, an Admin of the active one.
    const URL_ORG = "22222222-2222-2222-2222-222222222222";
    path.mockReturnValue(`/orgs/${URL_ORG}/members`);
    useOrgStore.setState({ activeOrgId: "org-1", refusedOrgIds: [] });
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === "/users/me/console-experience") return Promise.resolve(CONSOLE_EXPERIENCE);
      if (url === "/roles/catalog") return Promise.resolve(ROLE_CATALOG);
      if (url.startsWith("/me/permissions")) {
        const asked = useOrgStore.getState().activeOrgId;
        return Promise.resolve(permissionsOf(asked === URL_ORG ? "owner" : "admin"));
      }
      if (url === "/system-agents")
        return Promise.resolve({
          items: [
            {
              role: "memory_maintenance",
              enabled: false,
              model_profile_id: null,
              model_label: null,
              monthly_budget_usd: null,
              spent_this_month: "0",
              unavailable: null,
              managed_in: null,
              runs: [],
            },
          ],
        });
      if (url === "/housekeeping/settings") return Promise.resolve(HOUSEKEEPING_SETTINGS);
      if (url === "/orgs")
        return Promise.resolve({
          items: [
            { id: "org-1", name: "Globex", avatar_color: null },
            { id: URL_ORG, name: "Acme", avatar_color: null },
          ],
          total: 2,
        });
      if (url.includes("/members"))
        return Promise.resolve({
          items: [
            member(ME, "me@acme.test", "owner", mayChangeRole("owner", "owner")),
            member("user-peer", "peer@acme.test", "admin", mayChangeRole("owner", "admin")),
          ],
          total: 2,
        });
      return Promise.resolve({ items: [], total: 0 });
    });

    await mount(URL_ORG);

    const details = await openMember("peer@acme.test");
    await userEvent.click(details.getByRole("combobox"));

    // An Owner's five, not an Admin's four - and `admin` selectable rather than
    // the disabled placeholder an Admin would see on this row.
    const options = screen.getAllByRole("option");
    expect(options.map((option) => option.textContent?.trim())).toEqual([
      "admin",
      "builder",
      "operator",
      "member",
      "viewer",
    ]);
    expect(options[0]).not.toHaveAttribute("data-disabled");
  });

  it("says so when the role catalog could not be read, rather than showing labels", async () => {
    // Offering nothing and being unable to answer are the same pixels and a
    // different fact.
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === "/users/me/console-experience") return Promise.resolve(CONSOLE_EXPERIENCE);
      if (url === "/roles/catalog") return Promise.reject(new Error("nope"));
      if (url.startsWith("/me/permissions")) return Promise.resolve(permissionsOf("admin"));
      if (url === "/system-agents")
        return Promise.resolve({
          items: [
            {
              role: "memory_maintenance",
              enabled: false,
              model_profile_id: null,
              model_label: null,
              monthly_budget_usd: null,
              spent_this_month: "0",
              unavailable: null,
              managed_in: null,
              runs: [],
            },
          ],
        });
      if (url === "/housekeeping/settings") return Promise.resolve(HOUSEKEEPING_SETTINGS);
      if (url === "/orgs")
        return Promise.resolve({
          items: [{ id: "org-1", name: "Acme", avatar_color: null }],
          total: 1,
        });
      if (url.includes("/members"))
        return Promise.resolve({ items: [member(ME, "me@acme.test", "admin")], total: 1 });
      return Promise.resolve({ items: [], total: 0 });
    });
    await mount();

    expect(await screen.findByText(/role list could not be loaded/i)).toBeVisible();
  });

  it("marks a membership the directory sync maintains, beside its role", async () => {
    serve("admin");
    await mount();

    const builder = await roleCell("builder@acme.test");
    const badge = within(builder).getByText("Directory");
    expect(badge.closest("[title]")).toHaveAttribute(
      "title",
      expect.stringContaining("Changing the role here takes it over"),
    );
    expect(within(await roleCell("peer@acme.test")).queryByText("Directory")).toBeNull();
  });

  it("confirms before replacing a directory-managed membership role", async () => {
    serve("admin");
    vi.mocked(apiClient.patch).mockResolvedValue(
      member("user-builder", "builder@acme.test", "viewer", true),
    );
    await mount();

    const details = await openMember("builder@acme.test");
    await userEvent.click(details.getByRole("combobox"));
    await userEvent.click(screen.getByRole("option", { name: "viewer" }));
    const confirmation = within(screen.getByRole("dialog", { name: /Role for builder/ }));
    expect(confirmation.getByText(/Changing the role here takes it over/)).toBeVisible();
    expect(apiClient.patch).not.toHaveBeenCalled();

    await userEvent.click(confirmation.getByRole("button", { name: "Cancel" }));
    expect(apiClient.patch).not.toHaveBeenCalled();
    await userEvent.click(details.getByRole("combobox"));
    await userEvent.click(screen.getByRole("option", { name: "viewer" }));
    await userEvent.click(
      within(screen.getByRole("dialog", { name: /Role for builder/ })).getByRole("button", {
        name: "Save",
      }),
    );
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/orgs/org-1/members/user-builder", {
        role: "viewer",
      }),
    );
    await waitFor(() => expect(details.queryByText("Directory")).not.toBeInTheDocument());
  });

  it("saves a manually assigned role directly and returns focus to the roster", async () => {
    serve("admin");
    vi.mocked(apiClient.patch).mockResolvedValue(
      member("user-deployment-admin", "deployment@acme.test", "operator", true, "manual", true),
    );
    await mount();

    const row = await roleCell("deployment@acme.test");
    const opener = within(row).getByRole("button", { name: /Details for/ });
    await userEvent.click(opener);
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("combobox"));
    await userEvent.click(screen.getByRole("option", { name: "operator" }));

    expect(apiClient.patch).toHaveBeenCalledWith("/orgs/org-1/members/user-deployment-admin", {
      role: "operator",
    });
    await waitFor(() => expect(within(dialog).getByRole("combobox")).toHaveTextContent("operator"));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it("shows a deployment admin badge independently of the member's organization role", async () => {
    serve("admin");
    await mount();

    const deploymentAdmin = within(await roleCell("deployment@acme.test"));
    expect(deploymentAdmin.getByText("member", { exact: true })).toBeVisible();
    expect(deploymentAdmin.getByText("Deployment admin")).toBeVisible();
    expect(
      deploymentAdmin.getByText(
        "Has all organization permissions here, regardless of the assigned role.",
      ),
    ).toHaveClass("sr-only");

    const organizationAdmin = within(await roleCell("peer@acme.test"));
    expect(organizationAdmin.getByText("admin", { exact: true })).toBeVisible();
    expect(organizationAdmin.queryByText("Deployment admin")).not.toBeInTheDocument();
  });

  it("marks it beside the plain label too, for a caller who cannot change it", async () => {
    serve("viewer");
    await mount();

    const builder = await roleCell("builder@acme.test");
    expect(within(builder).getByText("Directory")).toBeVisible();
    expect((await openMember("builder@acme.test")).queryByRole("combobox")).toBeNull();
  });

  it("links to the groups for everyone, and to the directory only for a member manager", async () => {
    serve("viewer");
    await mount();

    expect(await screen.findByRole("link", { name: "Groups" })).toHaveAttribute(
      "href",
      "/orgs/org-1/groups",
    );
    expect(screen.queryByRole("link", { name: "Directory" })).toBeNull();
  });

  it("links a member manager to the directory mappings", async () => {
    serve("admin");
    await mount();

    expect(await screen.findByRole("link", { name: "Directory" })).toHaveAttribute(
      "href",
      "/orgs/org-1/directory",
    );
  });

  it("lets an Owner change a peer Admin, whose role they do outrank", async () => {
    serve("owner");
    await mount();

    const details = await openMember("peer@acme.test");
    expect(details.getByRole("combobox")).toBeVisible();
  });
});

describe("organization deletion in Security", () => {
  const settings: MyPermissions["permissions"][number] = {
    permission: Perm.orgSettings,
    scope: "all",
  };
  const ownerPermissions: MyPermissions["permissions"] = [
    settings,
    { permission: Perm.orgDelete, scope: "all" },
  ];

  async function openSecurity() {
    await mount();
    const security = await screen.findByRole("link", { name: "Security" });
    await userEvent.click(security);
    expect(security).toHaveAttribute("aria-current", "page");
  }

  async function openDeletion() {
    await userEvent.click(await screen.findByRole("button", { name: "Delete organization" }));
    return within(screen.getByRole("dialog", { name: "Delete Acme?" }));
  }

  it("requires the slug and returns to Organizations only after deletion succeeds", async () => {
    serve("owner", ownerPermissions);
    const response = Promise.withResolvers<void>();
    vi.mocked(apiClient.delete).mockReturnValueOnce(response.promise);
    await openSecurity();

    const dialog = await openDeletion();
    const confirm = dialog.getByRole("button", { name: "Delete organization" });
    expect(confirm).toBeDisabled();
    await userEvent.type(dialog.getByRole("textbox", { name: /type acme/i }), "acme");
    await userEvent.click(confirm);

    expect(apiClient.delete).toHaveBeenCalledExactlyOnceWith("/orgs/org-1");
    expect(confirm).toBeDisabled();
    expect(confirm).toHaveAttribute("aria-busy", "true");
    expect(dialog.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(replace).not.toHaveBeenCalled();

    await act(async () => response.resolve());
    expect(replace).toHaveBeenCalledExactlyOnceWith("/orgs");
  });

  it("hides deletion from an Admin with organization settings access", async () => {
    serve("admin", [settings]);
    await openSecurity();

    expect(screen.queryByRole("button", { name: "Delete organization" })).not.toBeInTheDocument();
  });

  it("hides deletion for a personal organization", async () => {
    serve("owner", ownerPermissions, { is_personal: true });
    await openSecurity();

    expect(screen.queryByRole("button", { name: "Delete organization" })).not.toBeInTheDocument();
  });

  it("cancels without sending a deletion request", async () => {
    serve("owner", ownerPermissions);
    await openSecurity();

    const dialog = await openDeletion();
    await userEvent.click(dialog.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(apiClient.delete).not.toHaveBeenCalled();
  });

  it("shows how to resolve a deletion conflict and keeps the confirmation open", async () => {
    serve("owner", ownerPermissions);
    const message = "End all telephone calls before deleting this organization";
    vi.mocked(apiClient.delete).mockRejectedValueOnce(
      new ApiError(409, message, { error: { code: "CONFLICT", message, details: null } }),
    );
    await openSecurity();

    const dialog = await openDeletion();
    await userEvent.type(dialog.getByRole("textbox"), "acme");
    await userEvent.click(dialog.getByRole("button", { name: "Delete organization" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(message));
    expect(replace).not.toHaveBeenCalled();
    expect(dialog.getByRole("button", { name: "Delete organization" })).toBeEnabled();
    expect(dialog.getByRole("button", { name: "Cancel" })).toBeEnabled();
  });
});

describe("members' account activity", () => {
  function activityRequests() {
    return vi
      .mocked(apiClient.get)
      .mock.calls.filter(([path]) => path.startsWith("/audit/member-accounts"));
  }

  it("fetches organization-wide activity only when an Owner opens its tab", async () => {
    serve("owner", [
      { permission: Perm.orgDelete, scope: "all" },
      { permission: Perm.orgSettings, scope: "all" },
    ]);
    await mount();

    await screen.findByText("peer@acme.test");
    await userEvent.click(await screen.findByRole("link", { name: "Security" }));
    expect(screen.queryByText("Members' account activity")).not.toBeInTheDocument();
    expect(activityRequests()).toEqual([]);
    await userEvent.click(screen.getByRole("link", { name: "Account activity" }));

    expect(await screen.findByText("Nothing yet.")).toBeVisible();
    expect(apiClient.get).toHaveBeenCalledWith("/audit/member-accounts?limit=20", {
      headers: { "X-Organization-Id": "org-1" },
    });
  });

  it("lets an Admin read the selected member's history without opening the whole trail", async () => {
    serve("admin", [{ permission: Perm.auditRead, scope: "all" }]);
    await mount();
    expect(screen.queryByRole("link", { name: "Account activity" })).not.toBeInTheDocument();
    expect(activityRequests()).toEqual([]);

    const details = await openMember("peer@acme.test");

    expect(await details.findByText("Nothing yet.")).toBeVisible();
    expect(activityRequests()).toEqual([
      ["/audit/member-accounts/user-peer?limit=20", { headers: { "X-Organization-Id": "org-1" } }],
    ]);
  });

  it("leaves activity out of a regular member's details", async () => {
    serve("member");
    await mount();

    const details = await openMember("peer@acme.test");

    expect(details.queryByText("Recent security activity")).not.toBeInTheDocument();
    expect(activityRequests()).toEqual([]);
  });
});

describe("organization settings tabs", () => {
  it("keeps setup controls outside the tablist", async () => {
    serve("owner", [{ permission: Perm.orgSettings, scope: "all" }]);
    await mount();
    await screen.findByRole("link", { name: "AI & services" });
    expect(
      within(screen.getByRole("navigation", { name: "Organizations" })).queryByRole("button"),
    ).not.toBeInTheDocument();
  });

  it("opens the workspace in a modal and guards closing an edited name", async () => {
    serve("owner");
    await mount();
    await userEvent.click(await screen.findByRole("button", { name: "Edit workspace" }));
    const dialog = screen.getByRole("dialog", { name: "Edit workspace" });
    expect(within(dialog).queryByRole("heading", { name: "Voice" })).not.toBeInTheDocument();
    const name = within(dialog).getByDisplayValue("Acme");
    await userEvent.clear(name);
    await userEvent.type(name, "New workspace");
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(dialog).toBeVisible();
    const store = (await import("@/stores/unsaved-changes-store")).useUnsavedChangesStore;
    expect(store.getState().prompt?.ids).toEqual(["org-profile:org-1"]);
    await act(async () => {
      await store.getState().answer("discard");
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit workspace" }));
    expect(screen.getByDisplayValue("Acme")).toBeVisible();
  });

  it("keeps public data controls reachable with only the settings grant", async () => {
    serve("viewer", [{ permission: Perm.orgSettings, scope: "all" }]);
    await mount();
    await userEvent.click(await screen.findByRole("link", { name: "Budget and approvals" }));
    expect(screen.getByRole("switch", { name: "Public pages with live data" })).toBeVisible();
  });

  it("opens Voice in services from its legacy URL", async () => {
    query.mockImplementation(() => new URLSearchParams("tab=voice"));
    serve("owner", [{ permission: Perm.orgSettings, scope: "all" }]);
    await mount();
    await waitFor(() =>
      expect(screen.getByRole("link", { name: "AI & services" })).toHaveAttribute(
        "aria-current",
        "page",
      ),
    );
    expect(document.querySelector('[data-tour="org-voice"]')).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getAllByRole("region", { name: "AI & services" })).toHaveLength(1);
  });

  it("follows a profile deep link without remounting", async () => {
    serve("viewer");
    const rerender = await mount();
    await screen.findByText("peer@acme.test");
    query.mockImplementation(() => new URLSearchParams("tab=profile"));
    await act(async () => {
      rerender();
    });
    expect(await screen.findByRole("dialog", { name: "Edit workspace" })).toBeVisible();
    expect(screen.getByDisplayValue("Acme")).toBeVisible();
  });

  it("combines service settings while preserving drafts across tabs and disclosure changes", async () => {
    serve(
      "owner",
      [
        { permission: Perm.orgSettings, scope: "all" },
        { permission: Perm.budgetsManage, scope: "all" },
      ],
      { proactive_model_profile_id: "profile-1" },
    );
    await mount();
    await screen.findByRole("link", { name: "AI & services" });
    expect(
      within(screen.getByRole("navigation", { name: "Organizations" }))
        .getAllByRole("link")
        .map((item) => item.textContent),
    ).toEqual([
      "Members",
      "AI & services",
      "Groups",
      "Directory",
      "Budget and approvals",
      "Security",
      "Data retention",
      "Reports",
      "Roles",
    ]);
    await userEvent.click(screen.getByRole("link", { name: "AI & services" }));
    const expand = screen.getByRole("button", {
      name: "Daily briefing & suggestions",
    });
    await userEvent.click(expand);
    const nightly = screen.getByRole("switch", { name: "Daily briefing & suggestions" });
    await userEvent.click(nightly);
    expect(nightly).toBeChecked();
    const limit = screen.getByLabelText("Limit per person (USD a month)");
    await userEvent.clear(limit);
    await userEvent.type(limit, "5");
    await userEvent.click(expand);
    expect(nightly).toBeVisible();
    expect(limit).not.toBeVisible();
    await userEvent.click(screen.getByRole("link", { name: "Members" }));
    await userEvent.click(screen.getByRole("link", { name: "AI & services" }));
    await userEvent.click(expand);
    expect(nightly).toBeChecked();
    expect(nightly).toBeVisible();
    expect(limit).toHaveValue("5");
    expect(limit).toBeVisible();
  });

  it("keeps the unused-key revocation on the Security tab, out of Governance", async () => {
    serve("owner", [{ permission: Perm.orgSettings, scope: "all" }]);
    query.mockReturnValue(new URLSearchParams("tab=security"));
    await mount();

    expect(await screen.findByText("Unused API keys")).toBeVisible();
    expect(
      await screen.findByText(
        "Revoke an API key unused this long; its owner is warned a week before",
      ),
    ).toBeVisible();
    const governance = document.querySelector<HTMLElement>('[data-tour="org-housekeeping"]');
    expect(within(governance!).queryByText(/Revoke an API key/)).toBeNull();
  });

  describe("for a Builder who manages models but not the organization's settings", () => {
    const UNUSED_MODEL: HousekeepingFinding = {
      id: "f-model",
      resource_type: "model_profile",
      resource_id: "m1",
      resource_name: "Old GPT",
      rule: "model_profile_no_history",
      reason_key: "model_never_used",
      params: { days: 40 },
      estimated_monthly_usd: null,
      personal: false,
      evidence_as_of: "2026-12-01T00:00:00Z",
      first_seen_at: "2026-11-01T00:00:00Z",
      snoozed_until: null,
    };

    function serveBuilder(models: HousekeepingFinding[]) {
      serve("builder", [{ permission: Perm.modelsManage, scope: "all" }]);
      const original = vi.mocked(apiClient.get).getMockImplementation()!;
      vi.mocked(apiClient.get).mockImplementation((url, options) => {
        const params = options?.params;
        const type = Array.isArray(params) ? undefined : params?.resource_type;
        if (url === "/housekeeping/findings" && type === "model_profile")
          return Promise.resolve({
            items: models,
            total: models.length,
            as_of: null,
            enabled: true,
          });
        return original(url, options);
      });
      query.mockReturnValue(new URLSearchParams("tab=assistant"));
    }

    it("opens AI & services on the models to review, and on nothing else", async () => {
      serveBuilder([UNUSED_MODEL]);
      await mount();

      expect(await screen.findByRole("link", { name: "AI & services" })).toHaveAttribute(
        "aria-current",
        "page",
      );
      const services = screen.getByRole("region", { name: "AI & services" });
      expect(await within(services).findByText("Old GPT")).toBeInTheDocument();
      expect(within(services).queryByText("Assistant and conversations")).toBeNull();
      expect(within(services).queryByText("Background services")).toBeNull();
    });

    it("says there is nothing to review rather than showing an empty tab", async () => {
      serveBuilder([]);
      await mount();

      const services = await screen.findByRole("region", { name: "AI & services" });
      expect(await within(services).findByText("Nothing to review")).toBeInTheDocument();
    });
  });

  it("says a settings tab the caller may not open is unavailable, and drops it from the URL", async () => {
    serve("member");
    query.mockReturnValue(new URLSearchParams("tab=security"));
    window.history.replaceState({}, "", "/orgs/org-1/members?tab=security");
    await mount();

    expect(
      await screen.findByText(
        "That tab isn't available to you in this organization, so Members is shown instead.",
      ),
    ).toBeVisible();
    await waitFor(() => expect(window.location.search).toBe(""));
  });

  it("clears the old section anchor when opening a different organization tab", async () => {
    serve("owner", [{ permission: Perm.orgSettings, scope: "all" }]);
    query.mockReturnValue(new URLSearchParams("tab=voice"));
    window.history.replaceState({}, "", "/orgs/org-1/members?tab=voice#voice");
    await mount();

    expect(await screen.findByRole("link", { name: "AI & services" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const security = screen.getByRole("link", { name: "Security" });
    await userEvent.click(security);
    expect(security).toHaveAttribute("aria-current", "page");
    expect(window.location.search).toBe("?tab=security");
    expect(window.location.hash).toBe("");
  });

  it("uses one service-card header for all seven functions, with independent keyboard disclosures", async () => {
    serve(
      "owner",
      [
        { permission: Perm.orgSettings, scope: "all" },
        { permission: Perm.budgetsManage, scope: "all" },
      ],
      { welcome_dm_enabled: true },
    );
    const original = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === "/users/me/console-experience") return Promise.resolve(CONSOLE_EXPERIENCE);
      if (url === "/assistant")
        return Promise.resolve({
          status: "ready",
          agent_id: "architect",
          slug: "ai-architect",
          name: "Architect",
          named_by_default: true,
          greeting: null,
          avatar_url: null,
          avatar_color: null,
          wears_mark: true,
          can_use: true,
          can_configure: true,
        });
      return original(url);
    });
    await mount();
    await userEvent.click(await screen.findByRole("link", { name: "AI & services" }));
    const aiServices = screen.getByRole("region", { name: "AI & services" });
    const titles = [
      "Memory maintenance",
      "AI Architect",
      "Daily briefing & suggestions",
      "Allow read-only monitoring routines",
      "Welcome message in chat apps",
      "Speech to text",
      "Text to speech",
    ];
    const headers: HTMLElement[] = [];
    for (const title of titles) {
      const card = await within(aiServices).findByRole("region", { name: title });
      expect(card).toHaveAttribute("data-slot", "service-card");
      const chatHome = within(aiServices).getByRole("region", { name: "Chat home" });
      expect(
        card.compareDocumentPosition(chatHome) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
      const header = card.querySelector("header");
      expect(header).not.toBeNull();
      headers.push(header!);
      // A title and its description, with no icon tile beside them.
      expect(header!.querySelector("h2")).toHaveTextContent(title);
      expect(header!.querySelector('[data-slot="service-icon"]')).toBeNull();
      if (title === "AI Architect") {
        expect(within(card).queryByRole("link", { name: "Open in Agent Builder" })).toBeNull();
        expect(within(header!).queryByRole("link", { name: "Open in Agent Builder" })).toBeNull();
        expect(within(header!).queryByRole("button", { name: title })).toBeNull();
        expect(within(header!).getByRole("switch")).toBeVisible();
        continue;
      }
      const trigger = within(header!).getByRole("button", { name: title });
      const toggle = within(header!).getByRole("switch");
      expect(trigger).not.toContainElement(toggle);
      expect(trigger).toHaveAttribute("aria-expanded", "false");
      trigger.focus();
      await userEvent.keyboard("{Enter}");
      expect(trigger).toHaveAttribute("aria-expanded", "true");
      await userEvent.keyboard(" ");
      expect(trigger).toHaveAttribute("aria-expanded", "false");
      expect(toggle).toBeVisible();
    }
    expect(new Set(headers.map((header) => header.className)).size).toBe(1);
    const serviceTitles = [...titles, "Chat home", "Setup reminders"];
    for (const title of serviceTitles) {
      expect(within(aiServices).getByRole("region", { name: title })).toHaveAttribute(
        "data-slot",
        "service-card",
      );
    }
  });

  it("groups background services without adding a second interactive disclosure", async () => {
    serve("viewer", [{ permission: Perm.budgetsManage, scope: "all" }]);
    await mount();
    await userEvent.click(await screen.findByRole("link", { name: "AI & services" }));
    expect(screen.getByRole("heading", { name: "Background services", level: 2 })).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Assistant and conversations", level: 2 }),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Background services" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Memory maintenance/ }));
    expect(await screen.findByRole("region", { name: "Memory maintenance" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Voice" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "AI Architect" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Speech to text" })).not.toBeInTheDocument();
    const services = screen.getByRole("region", { name: "AI & services" });
    const cards = services.querySelectorAll('[data-slot="service-card"]');
    expect(Array.from(cards, (card) => card.getAttribute("aria-label"))).toEqual([
      "Daily briefing & suggestions",
      "Allow read-only monitoring routines",
      "Memory maintenance",
    ]);
  });

  it("shows actionable Voice setup without warning about disabled services", async () => {
    serve(
      "owner",
      [
        { permission: Perm.orgSettings, scope: "all" },
        { permission: Perm.budgetsManage, scope: "all" },
      ],
      {
        speech_to_text_provider: null,
        speech_to_text_model: null,
        speech_to_text_secret_id: null,
        proactive_enabled: false,
      },
    );
    await mount();
    const services = await screen.findByRole("link", { name: "AI & services" });
    await waitFor(() =>
      expect(services).toHaveAccessibleDescription(/Voice has no default provider/),
    );
    expect(services).not.toHaveAccessibleDescription(/Nightly suggestions|Memory maintenance/);
    expect(screen.queryByRole("link", { name: "Workspace" })).not.toBeInTheDocument();
  });

  it("filters members by name or email and role, with a recoverable empty result", async () => {
    serve("owner");
    await mount();
    await screen.findByText("peer@acme.test");
    const search = screen.getByPlaceholderText("Search members…");
    await userEvent.type(search, "PEER@");
    expect(screen.getByText("peer@acme.test")).toBeVisible();
    expect(screen.queryByText("builder@acme.test")).not.toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.click(screen.getByRole("combobox", { name: "Filter by role" }));
    await userEvent.click(screen.getByRole("option", { name: "builder" }));
    expect(screen.getByText("builder@acme.test")).toBeVisible();
    expect(screen.queryByText("peer@acme.test")).not.toBeInTheDocument();
    await userEvent.type(search, "missing");
    expect(screen.getByText("No members match your search.")).toBeVisible();
  });

  it.each(["voice", "governance", "proactivity", "assistant", "unknown"])(
    "falls back to members for unavailable tab %s",
    async (tab) => {
      query.mockImplementation(() => new URLSearchParams({ tab }));
      serve("viewer");
      await mount();
      await screen.findByText("peer@acme.test");
      expect(screen.getByRole("link", { name: "Members" })).toHaveAttribute("aria-current", "page");
      expect(
        within(screen.getByRole("navigation", { name: "Organizations" }))
          .getAllByRole("link")
          .map((item) => item.textContent),
      ).toEqual(["Members", "Groups", "Roles"]);
    },
  );
});

it("shows the membership's onboarding status and readable current step", async () => {
  serve("owner");
  const fallback = vi.mocked(apiClient.get).getMockImplementation()!;
  vi.mocked(apiClient.get).mockImplementation((url) =>
    url.includes("/members")
      ? Promise.resolve({
          items: [
            {
              ...member(ME, "me@acme.test", "owner"),
              onboarding_completed_at: null,
              onboarding_current_step: "member.profile",
              onboarding_updated_at: "2026-11-22T10:00:00Z",
            },
          ],
          total: 1,
        })
      : fallback(url),
  );
  await mount();
  const row = await roleCell("me@acme.test");
  expect(within(row).getByText("In progress")).toBeVisible();
  expect(within(row).getByText("Your profile")).toBeVisible();
});

describe("transferring ownership", () => {
  async function actions(email = "peer@acme.test") {
    const details = await openMember(email);
    await userEvent.click(details.getByRole("tab", { name: "Account actions" }));
    return details;
  }

  it("does not offer a transfer to the Owner themselves", async () => {
    serve("owner", [], { is_personal: false });
    await mount();
    expect(
      (await actions("me@acme.test")).queryByRole("button", { name: /Transfer ownership/ }),
    ).toBeNull();
  });

  it("waits for the signed-in user even when permissions say Owner", async () => {
    serve("owner", [], { is_personal: false });
    useAuthStore.setState({ user: null });
    await mount();
    expect((await actions()).queryByRole("button", { name: /Transfer ownership/ })).toBeNull();
  });

  it("hides the action when a deployment admin impersonates the Owner", async () => {
    serve("owner", [], { is_personal: false });
    useAuthStore.setState({
      user: {
        ...useAuthStore.getState().user!,
        impersonation: {
          session_id: "s-1",
          impersonator: { id: "admin", email: "admin@acme.test" },
          expires_at: "2030-01-01T00:00:00Z",
        },
      },
    });
    await mount();
    expect((await actions()).queryByRole("button", { name: /Transfer ownership/ })).toBeNull();
  });

  it("is not offered to an Admin, who manages members but does not own the organization", async () => {
    serve("admin", [], { is_personal: false });
    await mount();
    expect((await actions()).queryByRole("button", { name: /Transfer ownership/ })).toBeNull();
  });

  it("is not offered to a deployment admin who is not the Owner, whatever they may do", async () => {
    // A deployment admin holds every permission in any organization, `org:delete`
    // among them, while the server lets only the Owner transfer.
    serve("admin", [{ permission: Perm.orgDelete, scope: "all" }], { is_personal: false });
    const served = vi.mocked(apiClient.get).getMockImplementation()!;
    vi.mocked(apiClient.get).mockImplementation(async (url: string) =>
      url.startsWith("/me/permissions")
        ? { ...((await served(url)) as MyPermissions), is_app_admin: true }
        : served(url),
    );
    await mount();
    expect((await actions()).queryByRole("button", { name: /Transfer ownership/ })).toBeNull();
  });

  it("is not offered in a personal organization, which cannot change owner", async () => {
    serve("owner", [], { is_personal: true });
    await mount();
    expect((await actions()).queryByRole("button", { name: /Transfer ownership/ })).toBeNull();
  });

  it("returns to the member's actions without posting when the Owner cancels", async () => {
    serve("owner", [], { is_personal: false });
    await mount();
    const details = await actions();
    const transfer = details.getByRole("button", { name: "Transfer ownership to peer…" });
    await userEvent.click(transfer);
    const dialog = screen.getByRole("dialog", { name: "Transfer ownership to peer?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(dialog).not.toBeInTheDocument();
    expect(transfer).toBeVisible();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("names the new owner, says what the caller keeps, and drops the owner's controls", async () => {
    serve("owner", [], { is_personal: false });
    // The server's answers after the transfer: the caller is an Admin, the peer the Owner.
    const transfer = Promise.withResolvers<void>();
    vi.mocked(apiClient.post).mockImplementation(async () => {
      await transfer.promise;
      serve("admin", [], { is_personal: false }, "owner");
    });
    await mount();
    await userEvent.click(
      (await actions()).getByRole("button", { name: "Transfer ownership to peer…" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Transfer ownership to peer?" });
    expect(dialog).toHaveTextContent(
      "peer@acme.test becomes the owner of this organization and you become an admin. Only the new owner can give ownership back.",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Transfer ownership" }));

    expect(within(dialog).getByRole("button", { name: "Transfer ownership" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeDisabled();
    transfer.resolve();
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/orgs/org-1/transfer-ownership", {
      new_owner_user_id: "user-peer",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(toast.success).toHaveBeenCalledWith("Ownership transferred");
    expect(within(await roleCell("peer@acme.test")).getByText("owner")).toBeVisible();
    expect(within(await roleCell("me@acme.test")).getByText("admin")).toBeVisible();
    expect(
      (await actions("builder@acme.test")).queryByRole("button", { name: /Transfer ownership/ }),
    ).toBeNull();
  });

  it("leaves no owner's control behind when the permissions cannot be read again", async () => {
    serve("owner", [], { is_personal: false });
    vi.mocked(apiClient.post).mockImplementation(async () => {
      serve("admin", [], { is_personal: false }, "owner");
      const served = vi.mocked(apiClient.get).getMockImplementation()!;
      vi.mocked(apiClient.get).mockImplementation((url: string) =>
        url.startsWith("/me/permissions")
          ? Promise.reject(new ApiError(503, "Service unavailable"))
          : served(url),
      );
    });
    await mount();
    await userEvent.click(
      (await actions()).getByRole("button", { name: "Transfer ownership to peer…" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Transfer ownership to peer?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Transfer ownership" }));

    // The permissions read is retried once, a second later, before it fails for good.
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Ownership transferred"), {
      timeout: 3000,
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByText("Service unavailable")).toBeVisible();
  });

  it.each([
    [
      "the server refuses it",
      400,
      "BAD_REQUEST",
      "The new owner already owns as many organizations as this deployment allows",
      { limit: 1 },
    ],
    // The API client keeps this refusal when the owner cancels its sign-in prompt.
    [
      "the owner does not confirm it's them",
      403,
      "STEP_UP_REQUIRED",
      "Confirm it's you to continue",
      null,
    ],
  ])("keeps the dialog open and usable when %s", async (_, status, code, reason, details) => {
    serve("owner", [], { is_personal: false });
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(status, reason, { error: { code, message: reason, details } }),
    );
    await mount();
    await userEvent.click(
      (await actions()).getByRole("button", { name: "Transfer ownership to peer…" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Transfer ownership to peer?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Transfer ownership" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(reason));
    expect(dialog).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Transfer ownership" })).toBeEnabled();
  });
});
