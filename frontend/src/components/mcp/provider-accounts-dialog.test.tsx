import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ProviderAccountsDialog } from "./provider-accounts-dialog";
import type { ConnectedAccount } from "@/types/mirage";

function open(accounts: ConnectedAccount[], onConnect = vi.fn()) {
  render(
    <ProviderAccountsDialog
      provider="google"
      accounts={accounts}
      onClose={vi.fn()}
      onConnect={onConnect}
      onRepair={vi.fn()}
      onDisconnect={vi.fn()}
    />,
  );
  return onConnect;
}

describe("ProviderAccountsDialog", () => {
  it("says what connecting one is for and offers it once when nothing is connected", async () => {
    // #3959 review: a bare sentence and a button stranded at the left read as unfinished.
    const onConnect = open([]);

    expect(screen.getByText("No accounts connected yet.")).toBeVisible();
    expect(screen.getByText(/so your agents can work in Google as you/)).toBeVisible();
    const add = screen.getAllByRole("button", { name: "Add account" });
    expect(add).toHaveLength(1);
    await userEvent.click(add[0]!);
    expect(onConnect).toHaveBeenCalled();
  });

  it("lists each account under its own initial, with Add account in the footer", () => {
    open([
      {
        id: "a1",
        provider: "google",
        email: "anna@acme.example",
        label: null,
        scopes: [],
        owner: "personal",
        needs_reconnect: false,
        created_at: "2026-12-13T10:00:00Z",
      },
    ]);

    expect(screen.getByText("anna@acme.example")).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Add account" })).toHaveLength(1);
    expect(screen.queryByText("No accounts connected yet.")).toBeNull();
  });
});
