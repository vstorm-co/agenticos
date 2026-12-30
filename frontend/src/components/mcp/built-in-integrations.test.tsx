import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { ConnectedAccount } from "@/types/mirage";
import type { AccountSetupTarget } from "@/components/vault/connected-account-setup";
import { BuiltInIntegrationCards, useBuiltInCatalog } from "./built-in-integrations";

const state = vi.hoisted(() => ({
  accounts: [] as ConnectedAccount[],
  disconnect: vi.fn(),
  error: null as Error | null,
  loading: false,
}));

vi.mock("@/hooks/use-connected-accounts", () => ({
  INTEGRATION_PROVIDERS: ["google", "microsoft", "slack", "imap", "odoo"],
  useConnectedAccounts: () => ({
    accounts: state.accounts,
    error: state.error,
    isLoading: state.loading,
    disconnect: state.disconnect,
  }),
}));
vi.mock("@/components/vault/connected-account-setup", () => ({
  ConnectedAccountSetup: ({ target }: { target: AccountSetupTarget }) => (
    <div role="dialog" aria-label="Connect account">
      {target.owner}:{target.provider}:{target.account?.id}
    </div>
  ),
}));

const account: ConnectedAccount = {
  id: "first",
  provider: "google",
  email: "one@example.com",
  scopes: [],
  owner: "personal",
  needs_reconnect: false,
  created_at: "2026-11-16",
};

function NativeCards({ query = "" }: { query?: string }) {
  const catalog = useBuiltInCatalog({
    enabled: true,
    query,
    category: "all",
    auth: "all",
    state: "all",
  });
  return <BuiltInIntegrationCards catalog={catalog} />;
}

function googleCard() {
  return within(screen.getByRole("group", { name: "Google" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  state.accounts = [];
  state.error = null;
  state.loading = false;
});

it("lists compact built-in cards and opens provider setup from Connect", async () => {
  render(<NativeCards />);
  // On the shelf a service is its logo and name; what it covers is its description.
  expect(screen.getAllByRole("group")).toHaveLength(5);
  expect(screen.getByRole("group", { name: "Google" })).toHaveAccessibleDescription(/Gmail/);
  expect(screen.queryByText("Continue with AgenticOS")).not.toBeInTheDocument();
  await userEvent.click(googleCard().getByRole("button", { name: /^Connect$/ }));
  expect(screen.getByRole("dialog", { name: "Connect account" })).toHaveTextContent(
    "personal:google:",
  );
});

it("finds Google through a product name without surfacing unrelated providers", () => {
  render(<NativeCards query="Gmail" />);
  expect(screen.getAllByRole("group")).toHaveLength(1);
  expect(screen.getByRole("group", { name: "Google" })).toBeVisible();
});

it("shows only the selected provider's accounts and repairs the chosen one", async () => {
  state.accounts = [
    account,
    { ...account, id: "second", email: "two@example.com", needs_reconnect: true },
    { ...account, id: "slack", email: "other@example.com", provider: "slack" },
  ];
  render(<NativeCards />);

  await userEvent.click(googleCard().getByRole("button", { name: /Manage.*Google/ }));
  expect(screen.getByText("one@example.com")).toBeVisible();
  expect(screen.queryByText("other@example.com")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Reconnect two@example.com" }));
  expect(screen.getByRole("dialog", { name: "Connect account" })).toHaveTextContent(
    "personal:google:second",
  );
});

it("draws a connected service large, and plugs a new one in once", () => {
  state.accounts = [account];
  const { container, rerender } = render(<NativeCards />);
  expect(googleCard().getByText("Built-in")).toBeVisible();
  expect(googleCard().getByText("Only you")).toBeVisible();
  expect(container.querySelector(".plug-in")).toBeNull();

  state.accounts = [{ ...account, created_at: new Date().toISOString() }];
  rerender(<NativeCards query="" />);
  expect(container.querySelector(".plug-in")).toBeInTheDocument();
});

it("requires confirmation to disconnect the selected account", async () => {
  state.accounts = [account];
  render(<NativeCards />);

  await userEvent.click(googleCard().getByRole("button", { name: /Manage.*Google/ }));
  await userEvent.click(screen.getByRole("button", { name: "Disconnect one@example.com" }));
  expect(state.disconnect).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  expect(state.disconnect).toHaveBeenCalledWith("first");
});
