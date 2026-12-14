import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ActingCredentialsSection,
  ActingCredentialSummary,
  CredentialReviewPrompt,
} from "./acting-credentials";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";
import type { ActingCredential } from "@/types/credentials";

const useActingCredentialsMock = vi.fn();
const mutateAsync = vi.fn();
const success = vi.fn();
const failure = vi.fn();
const dismissAsync = vi.fn();
const dismissQuietly = vi.fn();

vi.mock("@/hooks/use-acting-credentials", () => ({
  useActingCredentials: (...args: unknown[]) => useActingCredentialsMock(...args),
  useRevokeActingCredentials: () => ({ mutateAsync, isPending: false }),
  useDismissCredentialReview: () => ({ mutateAsync: dismissAsync, mutate: dismissQuietly }),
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

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: null });
});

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

  it("stays away when nothing acts as the person", () => {
    useActingCredentialsMock.mockReturnValue({ data: { items: [], total: 0 } });
    const { container } = render(<ActingCredentialsSection />);

    expect(container).toBeEmptyDOMElement();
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

describe("CredentialReviewPrompt", () => {
  const reviewing = (overrides: Partial<User> = {}) =>
    useAuthStore.setState({
      user: {
        id: "u1",
        email: "ada@example.com",
        credential_review_at: "2026-12-14T10:00:00Z",
        ...overrides,
      } as User,
    });

  it("reads nothing while no password change left anything to review", () => {
    reviewing({ credential_review_at: null });
    const { container } = render(<CredentialReviewPrompt />);

    expect(container).toBeEmptyDOMElement();
    expect(useActingCredentialsMock).not.toHaveBeenCalled();
  });

  it("is never shown to an administrator acting as the person", () => {
    reviewing({
      impersonation: {
        session_id: "s1",
        impersonator: { id: "a1", email: "admin@example.com" },
        expires_at: "2026-12-14T11:00:00Z",
      },
    } as Partial<User>);
    render(<CredentialReviewPrompt />);

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(useActingCredentialsMock).not.toHaveBeenCalled();
  });

  it("shows nothing once nothing acts as the person, and settles the review", () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({
      data: { items: [], total: 0 },
      isSuccess: true,
      isFetchedAfterMount: true,
    });
    render(<CredentialReviewPrompt />);

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(dismissQuietly).toHaveBeenCalledTimes(1);
    expect(useActingCredentialsMock).toHaveBeenCalledWith(true, { fresh: true });
  });

  it("does not settle the review on a list cached before the change", () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({
      data: { items: [], total: 0 },
      isSuccess: true,
      isFetchedAfterMount: false,
    });
    const { rerender } = render(<CredentialReviewPrompt />);

    expect(dismissQuietly).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();

    useActingCredentialsMock.mockReturnValue({
      data: { items: [KEY], total: 1 },
      isSuccess: true,
      isFetchedAfterMount: true,
    });
    rerender(<CredentialReviewPrompt />);

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(dismissQuietly).not.toHaveBeenCalled();
  });

  it("leaves the review open while the list is still loading", () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({ isLoading: true });
    render(<CredentialReviewPrompt />);

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(dismissQuietly).not.toHaveBeenCalled();
  });

  it("names what still acts as the person, and keeps it on their word", async () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({
      data: { items: [KEY, CHAT], total: 2 },
      isFetchedAfterMount: true,
    });
    dismissAsync.mockResolvedValue(undefined);
    render(<CredentialReviewPrompt />);

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("deploy script")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep them" }));

    expect(dismissAsync).toHaveBeenCalled();
    expect(mutateAsync).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("revokes it all from the prompt", async () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({
      data: { items: [KEY], total: 1 },
      isFetchedAfterMount: true,
    });
    mutateAsync.mockResolvedValue({ api_keys: 1, connected_apps: 0 });
    render(<CredentialReviewPrompt />);

    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Revoke all" }),
    );

    expect(success).toHaveBeenCalledWith("Revoked 1 credential");
    expect(dismissAsync).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("stays open when revoking failed, and says so", async () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({
      data: { items: [KEY], total: 1 },
      isFetchedAfterMount: true,
    });
    mutateAsync.mockRejectedValue(new Error("down"));
    render(<CredentialReviewPrompt />);

    await userEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Revoke all" }),
    );

    expect(failure).toHaveBeenCalledWith("Couldn't revoke them. Try again.");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("says when closing it could not be recorded", async () => {
    reviewing();
    useActingCredentialsMock.mockReturnValue({
      data: { items: [KEY], total: 1 },
      isFetchedAfterMount: true,
    });
    dismissAsync.mockRejectedValue(new Error("down"));
    render(<CredentialReviewPrompt />);

    await userEvent.keyboard("{Escape}");

    expect(dismissAsync).toHaveBeenCalled();
    expect(failure).toHaveBeenCalledWith("Couldn't close this. Try again.");
  });
});
