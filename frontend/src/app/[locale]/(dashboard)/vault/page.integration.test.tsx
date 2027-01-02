import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Perm, type Permission } from "@/types/permissions";
import type { ConnectedAccount } from "@/types/mirage";
import type { Secret } from "@/types/secrets";
import { TooltipProvider } from "@radix-ui/react-tooltip";
import { chooseRowAction, openRowActions } from "@/test-utils/row-actions";
import VaultPage from "./page";

vi.mock("@/components/vault/integration-providers", () => ({ IntegrationProviders: () => null }));
const state = vi.hoisted(() => ({
  permissions: new Set<Permission>(),
  loading: false,
  error: null as Error | null,
  personalError: null as Error | null,
  secrets: [] as Secret[],
  personal: [] as ConnectedAccount[],
  organization: [] as ConnectedAccount[],
  connect: vi.fn(),
  disconnect: vi.fn(),
  hook: vi.fn(),
  retrySecrets: vi.fn(),
  retryAccounts: vi.fn(),
  reauthorize: vi.fn(),
  outcome: vi.fn(),
  held: null as { name: string; description: string | null; visibility: string } | null,
  generation: 0,
  load: vi.fn(),
  discard: vi.fn(),
  dialog: vi.fn(),
}));
vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.permissions.has(permission) }),
  useMcpOAuthOutcome: () => {},
  useSecretPurposes: () => ({ purposes: [] }),
  useSecrets: () => ({
    secrets: state.secrets,
    kinds: [],
    isLoading: state.loading,
    listError: state.error,
    refetch: state.retrySecrets,
    create: { mutateAsync: vi.fn(), isPending: false },
    rotate: { mutateAsync: vi.fn(), isPending: false },
    remove: { mutate: vi.fn() },
  }),
}));
vi.mock("@/hooks/use-dropbox-authorize", () => ({
  useDropboxAuthorize: () => ({ reauthorize: { mutate: state.reauthorize } }),
}));
vi.mock("@/hooks/use-dropbox-hold", () => ({
  useDropboxHold: () => ({
    held: state.held,
    generation: state.generation,
    load: state.load,
    discard: state.discard,
    drop: vi.fn(),
    save: { mutateAsync: vi.fn(), isPending: false },
  }),
}));
vi.mock("@/hooks/use-dropbox-outcome", () => ({
  useDropboxOutcome: (options: unknown) => state.outcome(options),
}));
vi.mock("@/hooks/use-connected-accounts", () => ({
  INTEGRATION_PROVIDERS: ["google", "microsoft", "slack", "imap", "odoo"],
  useConnectedAccounts: (
    owner: "personal" | "organization",
    options?: { enabled?: boolean; provider?: string },
  ) => {
    state.hook(owner, options);
    return {
      accounts: state[owner],
      isLoading: false,
      error: owner === "personal" ? state.personalError : null,
      refetch: () => state.retryAccounts(owner),
      isConnecting: false,
      connect: (path: string) => state.connect(owner, path),
      disconnect: (id: string) => state.disconnect(owner, id),
    };
  },
}));
vi.mock("@/components/vault/connected-account-setup", () => ({
  ConnectedAccountSetup: ({
    target,
    onClose,
  }: {
    target: { owner: string; provider: string; products?: string[]; account?: ConnectedAccount };
    onClose: () => void;
  }) => (
    <div
      role="dialog"
      aria-label="Account setup"
      data-owner={target.owner}
      data-provider={target.provider}
      data-products={target.products?.join(",")}
      data-account={target.account?.id}
    >
      <button onClick={onClose}>Close setup</button>
    </div>
  ),
}));
vi.mock("@/components/vault/secret-dialog", () => ({
  AddSecretDialog: (props: Record<string, unknown>) => {
    state.dialog(props);
    return null;
  },
  RotateSecretDialog: () => null,
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  usePathname: () => "/en/vault",
}));
const account = (owner: "personal" | "organization"): ConnectedAccount => ({
  id: owner,
  owner,
  can_manage: owner === "organization" ? true : null,
  email: owner + "@example.test",
  provider: "google",
  scopes: [],
  needs_reconnect: true,
  created_at: "2026-11-01",
});

beforeEach(() => {
  vi.clearAllMocks();
  state.permissions = new Set([
    Perm.secretsView,
    Perm.secretsEdit,
    Perm.secretsCreate,
    Perm.connectionsView,
    Perm.mcpManage,
  ]);
  state.held = null;
  state.generation = 0;
  state.loading = false;
  state.error = null;
  state.personalError = null;
  state.secrets = [
    {
      id: "s1",
      name: "Main key",
      description: null,
      kind: "api_key",
      hint: "1234",
      can_edit: true,
    },
  ];
  state.personal = [account("personal")];
  state.organization = [account("organization")];
});

describe("authorizing Dropbox again", () => {
  const dropbox: Secret = {
    id: "d1",
    name: "Team Dropbox",
    description: null,
    kind: "dropbox_app",
    hint: "h567",
    can_edit: true,
  };

  it("announces a returning authorization once, from the page, and asks to be told of a held grant", () => {
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(state.outcome).toHaveBeenCalledWith({
      onHeld: expect.any(Function),
      onCreateFailed: expect.any(Function),
    });
  });

  it("keeps the Add dialog closed and plain when nothing has come back", () => {
    render(<VaultPage />, { wrapper: TooltipProvider });

    const props = state.dialog.mock.lastCall?.[0];
    expect(props.open).toBe(false);
    expect(props.initial).toBeUndefined();
    expect(props.purposeId).toBeUndefined();
  });

  it("opens the Add dialog on Dropbox, prefilled, once a grant has been loaded", async () => {
    state.load.mockImplementation(async () => {
      state.held = { name: "Team Dropbox", description: "Folders", visibility: "org" };
      state.generation = 3;
      return true;
    });
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(state.dialog.mock.lastCall?.[0].open).toBe(false);

    await act(() => state.outcome.mock.lastCall?.[0].onHeld());

    const props = state.dialog.mock.lastCall?.[0];
    expect(props.open).toBe(true);
    expect(props.purposeId).toBe("dropbox");
    expect(props.initial).toEqual({
      name: "Team Dropbox",
      description: "Folders",
      visibility: "org",
    });
    expect(props.dropboxHold).toMatchObject({ held: state.held, discard: state.discard });
  });

  it("does not open the dialog when there was no grant to load", async () => {
    state.load.mockResolvedValue(false);
    render(<VaultPage />, { wrapper: TooltipProvider });

    await act(() => state.outcome.mock.lastCall?.[0].onHeld());

    expect(state.dialog.mock.lastCall?.[0].open).toBe(false);
  });

  it("offers it on a Dropbox credential and starts the renewal of that one", async () => {
    state.secrets = [dropbox];
    render(<VaultPage />, { wrapper: TooltipProvider });
    await chooseRowAction("Team Dropbox", "Authorize again");
    expect(state.reauthorize).toHaveBeenCalledWith("d1", expect.any(Object));
  });

  it("offers it on no other credential", async () => {
    render(<VaultPage />, { wrapper: TooltipProvider });
    const menu = await openRowActions("Main key");
    expect(menu.getByRole("menuitem", { name: "Delete" })).toBeVisible();
    expect(menu.queryByRole("menuitem", { name: /again/ })).toBeNull();
  });
});

describe("vault inventory", () => {
  it("renders one table without separate account cards or a count strip", () => {
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(screen.getAllByRole("table")).toHaveLength(1);
    for (const name of ["Main key", "personal@example.test", "organization@example.test"])
      expect(screen.getByText(name)).toBeInTheDocument();
    expect(screen.queryByText("Your connected accounts")).toBeNull();
    expect(screen.queryByText(/keys stored/)).toBeNull();
  });
  it("allows adding a key without displaying or retrying the stored inventory", async () => {
    state.permissions = new Set([Perm.secretsCreate]);
    state.personalError = new Error("Accounts unavailable");
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(screen.getByRole("button", { name: "Add key" })).toBeEnabled();
    expect(screen.queryByText("Main key")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.retrySecrets).not.toHaveBeenCalled();
    expect(state.retryAccounts).toHaveBeenCalledWith("personal");
  });
  it("does not list organization accounts without view access", async () => {
    state.permissions.delete(Perm.connectionsView);
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(state.hook).toHaveBeenCalledWith("organization", { enabled: false, provider: "all" });
    expect(screen.queryByText("organization@example.test")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Connect account" }));
    expect(screen.queryByRole("radio", { name: "Organization account" })).toBeNull();
  });
  it("respects organization management authority while retaining personal actions", async () => {
    state.permissions.delete(Perm.mcpManage);
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(
      screen.queryByRole("button", { name: "More actions for organization@example.test" }),
    ).toBeNull();
    const own = await openRowActions("personal@example.test");
    expect(own.getByRole("menuitem", { name: "Disconnect" })).toBeVisible();
  });
  it("lists accounts outside the manager's scope without management actions", async () => {
    state.organization = [{ ...account("organization"), can_manage: false }];
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(screen.getByText("organization@example.test")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "More actions for organization@example.test" }),
    ).toBeNull();
    const own = await openRowActions("personal@example.test");
    expect(own.getByRole("menuitem", { name: "Disconnect" })).toBeVisible();
  });
  it("opens native setup in the selected owner scope", async () => {
    render(<VaultPage />, { wrapper: TooltipProvider });
    await userEvent.click(screen.getByRole("button", { name: "Connect account" }));
    await userEvent.click(screen.getByRole("radio", { name: "My account" }));
    await userEvent.click(screen.getByRole("button", { name: "Gmail" }));
    expect(screen.getByRole("dialog", { name: "Account setup" })).toHaveAttribute(
      "data-owner",
      "personal",
    );
    expect(screen.getByRole("dialog", { name: "Account setup" })).toHaveAttribute(
      "data-provider",
      "google",
    );
    expect(screen.getByRole("dialog", { name: "Account setup" })).toHaveAttribute(
      "data-products",
      "gmail",
    );
  });
  it("requires confirmation before disconnecting the selected account", async () => {
    render(<VaultPage />, { wrapper: TooltipProvider });
    await chooseRowAction("organization@example.test", "Disconnect");
    expect(state.disconnect).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /^Disconnect$/ }));
    expect(state.disconnect).toHaveBeenCalledWith("organization", "organization");
  });
  it("keeps available entries visible when one account list fails", () => {
    state.personalError = new Error("Accounts unavailable");
    state.personal = [];
    render(<VaultPage />, { wrapper: TooltipProvider });
    expect(screen.getByText("Accounts unavailable")).toBeVisible();
    expect(screen.getByText("Main key")).toBeVisible();
    expect(screen.queryByText("No credentials yet")).toBeNull();
  });
  it("keeps table headers while loading and shows one combined empty state", () => {
    state.loading = true;
    const { rerender } = render(<VaultPage />, { wrapper: TooltipProvider });
    expect(screen.getByRole("table")).toHaveAttribute("aria-busy", "true");
    state.loading = false;
    state.secrets = [];
    state.personal = [];
    state.organization = [];
    rerender(<VaultPage />);
    expect(screen.getByText("No credentials yet")).toBeVisible();
  });
  it("retries readable inventories without requesting inaccessible organization accounts", async () => {
    state.permissions.delete(Perm.connectionsView);
    state.personalError = new Error("Accounts unavailable");
    render(<VaultPage />, { wrapper: TooltipProvider });
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.retrySecrets).toHaveBeenCalledOnce();
    expect(state.retryAccounts).toHaveBeenCalledWith("personal");
    expect(state.retryAccounts).not.toHaveBeenCalledWith("organization");
  });
});

it("repairs the selected provider account and clears it before creating another", async () => {
  state.personal = [
    { ...account("personal"), provider: "slack", needs_reconnect: false, polling_failed: true },
  ];
  render(<VaultPage />, { wrapper: TooltipProvider });
  await chooseRowAction("personal@example.test", "Reconnect");
  const setup = screen.getByRole("dialog", { name: "Account setup" });
  expect(setup).toHaveAttribute("data-provider", "slack");
  expect(setup).toHaveAttribute("data-account", "personal");
  await userEvent.click(screen.getByRole("button", { name: "Close setup" }));
  await userEvent.click(screen.getByRole("button", { name: "Connect account" }));
  await userEvent.click(screen.getByRole("button", { name: "Odoo" }));
  const fresh = screen.getByRole("dialog", { name: "Account setup" });
  expect(fresh).toHaveAttribute("data-owner", "organization");
  expect(fresh).toHaveAttribute("data-provider", "odoo");
  expect(fresh).not.toHaveAttribute("data-account");
});
