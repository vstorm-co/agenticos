import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { IntegrationSetup } from "@/hooks/use-integration-setup";
import type { ConnectedAccount } from "@/types/mirage";
import type { AccountSetupTarget } from "@/components/vault/connected-account-setup";
import { BuiltInIntegrations } from "./built-in-integrations";

const state = vi.hoisted(() => ({
  accounts: [] as ConnectedAccount[],
  disconnect: vi.fn(),
  bridgeStatus: "disabled" as IntegrationSetup["bridge_status"],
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
vi.mock("@/hooks/use-integration-setup", () => ({
  useIntegrationSetup: () => ({ data: { bridge_status: state.bridgeStatus } }),
}));
vi.mock("@/components/vault/connected-account-setup", () => ({
  ConnectedAccountSetup: ({ target }: { target: AccountSetupTarget }) => (
    <div role="dialog" aria-label="Connect account" data-source={target.credentialsSource}>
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

function googleCard() {
  return within(screen.getByRole("group", { name: "Google" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  state.accounts = [];
  state.error = null;
  state.loading = false;
  state.bridgeStatus = "disabled";
});

it("lists built-in services and leaves the managed option visible when access is missing", async () => {
  render(<BuiltInIntegrations />);
  expect(screen.getAllByText("Built-in", { exact: true })).toHaveLength(5);
  expect(googleCard().getByText(/Gmail/)).toBeVisible();
  expect(googleCard().getByRole("button", { name: "Continue with AgenticOS" })).toBeDisabled();
  expect(screen.getByRole("link", { name: "kacper.wlodarczyk@vstorm.co" })).toBeVisible();

  await userEvent.click(googleCard().getByRole("button", { name: "Use your own credentials" }));
  const setup = screen.getByRole("dialog", { name: "Connect account" });
  expect(setup).toHaveTextContent("personal:google:");
  expect(setup).toHaveAttribute("data-source", "own");
});

it("opens the selected provider with shared credentials when Bridge allows it", async () => {
  state.bridgeStatus = "ready";
  render(<BuiltInIntegrations />);

  await userEvent.click(googleCard().getByRole("button", { name: "Continue with AgenticOS" }));
  const setup = screen.getByRole("dialog", { name: "Connect account" });
  expect(setup).toHaveTextContent("personal:google:");
  expect(setup).toHaveAttribute("data-source", "agenticos");
});

it("shows only the selected provider's accounts and repairs the chosen one", async () => {
  state.accounts = [
    account,
    { ...account, id: "second", email: "two@example.com", needs_reconnect: true },
    { ...account, id: "slack", email: "other@example.com", provider: "slack" },
  ];
  render(<BuiltInIntegrations />);

  await userEvent.click(googleCard().getByRole("button", { name: "2 accounts" }));
  expect(screen.getByText("one@example.com")).toBeVisible();
  expect(screen.queryByText("other@example.com")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Reconnect two@example.com" }));
  expect(screen.getByRole("dialog", { name: "Connect account" })).toHaveTextContent(
    "personal:google:second",
  );
});

it("requires confirmation to disconnect the selected account", async () => {
  state.accounts = [account];
  render(<BuiltInIntegrations />);

  await userEvent.click(googleCard().getByRole("button", { name: "1 account" }));
  await userEvent.click(screen.getByRole("button", { name: "Disconnect one@example.com" }));
  expect(state.disconnect).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  expect(state.disconnect).toHaveBeenCalledWith("first");
});

it("keeps the catalog visible when the account list fails", () => {
  state.error = new Error("offline");
  render(<BuiltInIntegrations />);
  expect(screen.getByText("offline")).toBeVisible();
  expect(googleCard().getByRole("button", { name: "Use your own credentials" })).toBeVisible();
});
