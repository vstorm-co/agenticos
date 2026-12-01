import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ActingCredentialsSection, ActingCredentialSummary } from "./acting-credentials";
import type { ActingCredential } from "@/types/credentials";

const useActingCredentialsMock = vi.fn();
const mutateAsync = vi.fn();
const success = vi.fn();
const failure = vi.fn();

vi.mock("@/hooks/use-acting-credentials", () => ({
  useActingCredentials: () => useActingCredentialsMock(),
  useRevokeActingCredentials: () => ({ mutateAsync, isPending: false }),
}));
vi.mock("sonner", () => ({
  toast: { success: (m: string) => success(m), error: (m: string) => failure(m) },
}));

const KEY: ActingCredential = {
  kind: "api_key",
  id: "k1",
  name: "deploy script",
  detail: "aos_1234",
  organization_id: "o1",
  organization_name: "Acme",
  created_at: null,
  last_used_at: null,
};
const CHAT: ActingCredential = {
  ...KEY,
  kind: "chat_account",
  id: "c1",
  name: "ada_tg",
  detail: "telegram",
  organization_id: null,
  organization_name: null,
};

beforeEach(() => vi.clearAllMocks());

describe("ActingCredentialSummary", () => {
  it("names each thing, what it is and where it lives", () => {
    render(<ActingCredentialSummary items={[KEY, CHAT]} />);

    const rows = screen.getAllByRole("listitem");
    expect(within(rows[0]!).getByText("API key")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("deploy script")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("in Acme")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Chat account")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("ada_tg")).toBeInTheDocument();
    expect(within(rows[1]!).queryByText(/^in /)).toBeNull();
  });

  it("says when nothing acts as the person", () => {
    render(<ActingCredentialSummary items={[]} />);

    expect(screen.getByText("Nothing acts as you outside your sessions.")).toBeInTheDocument();
  });
});

describe("ActingCredentialsSection", () => {
  it("revokes everything after the person sees what goes", async () => {
    useActingCredentialsMock.mockReturnValue({ data: { items: [KEY, CHAT], total: 2 } });
    mutateAsync.mockResolvedValue({
      api_keys: 1,
      connected_apps: 0,
      chat_accounts: 1,
      routine_secrets: 0,
      workflow_secrets: 0,
      event_sources: 1,
      source_subscriptions: 0,
    });
    render(<ActingCredentialsSection />);

    await userEvent.click(screen.getByRole("button", { name: "Revoke all" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("deploy script")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke all" }));

    expect(mutateAsync).toHaveBeenCalled();
    expect(success).toHaveBeenCalledWith("Revoked 3 credentials");
  });

  it("says when revoking failed", async () => {
    useActingCredentialsMock.mockReturnValue({ data: { items: [KEY], total: 1 } });
    mutateAsync.mockRejectedValue(new Error("down"));
    render(<ActingCredentialsSection />);

    await userEvent.click(screen.getByRole("button", { name: "Revoke all" }));
    await userEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Revoke all" }),
    );

    expect(failure).toHaveBeenCalledWith("Couldn't revoke them. Try again.");
  });

  it("offers nothing to revoke when nothing acts as the person", () => {
    useActingCredentialsMock.mockReturnValue({ data: { items: [], total: 0 } });
    render(<ActingCredentialsSection />);

    expect(screen.queryByRole("button", { name: "Revoke all" })).toBeNull();
    expect(screen.getByText("Nothing acts as you outside your sessions.")).toBeInTheDocument();
  });

  it("says when the list could not be read, and shows nothing while it loads", () => {
    useActingCredentialsMock.mockReturnValue({ isError: true });
    const { rerender } = render(<ActingCredentialsSection />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load what acts as you.");

    useActingCredentialsMock.mockReturnValue({ isLoading: true });
    rerender(<ActingCredentialsSection />);
    expect(screen.queryByRole("list")).toBeNull();
  });
});
