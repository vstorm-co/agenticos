import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";

import AccountSettingsPage from "./page";
import { apiClient } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import type { User } from "@/types";

vi.mock("@/components/dashboard/active-sessions", () => ({
  ActiveSessions: () => <div>Session list</div>,
}));
const auth = vi.hoisted(() => ({ impersonation: false }));
vi.mock("@/hooks", () => ({
  useAuth: () => ({ user: { id: "u1", impersonation: auth.impersonation }, logout: vi.fn() }),
}));
vi.mock("@/components/settings/totp-settings", () => ({
  TotpSettings: () => <div>Authenticator settings</div>,
}));
vi.mock("@/components/settings/account-activity", () => ({
  SecurityActivitySection: () => null,
}));
vi.mock("@/components/settings/pre-confirmation-review", () => ({
  PreConfirmationReview: () => <div>Set up before confirmation</div>,
}));
vi.mock("@/components/settings/blocked-members", () => ({
  BlockedMembersSection: () => <div>Blocked members</div>,
}));
vi.mock("@/components/memory/forget-me", () => ({
  ForgetMyself: () => <section>forget-what-agents-remember</section>,
}));
vi.mock("@/components/settings/acting-credentials", () => ({
  ActingCredentialsSection: () => <div>What acts as you</div>,
  RevokeCredentialsChoice: ({
    checked,
    onCheckedChange,
    disabled,
  }: {
    checked: boolean;
    onCheckedChange: (checked: boolean) => void;
    disabled?: boolean;
  }) => (
    <input
      type="checkbox"
      aria-label="Also revoke"
      checked={checked}
      disabled={disabled}
      onChange={(event) => onCheckedChange(event.target.checked)}
    />
  ),
}));
vi.mock("@/lib/api-client", async () => ({
  ...(await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client")),
  apiClient: { post: vi.fn(), delete: vi.fn(), get: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  vi.clearAllMocks();
  auth.impersonation = false;
  useAuthStore.setState({ user: null });
});

let queryClient: QueryClient;

function renderPage() {
  queryClient = new QueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <AccountSettingsPage />
    </QueryClientProvider>,
  );
}

/** The password form stays a one-line row until somebody asks to change it. */
function openPasswordForm() {
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
}

function fill(next: string, confirmation = next) {
  fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "old-secret" } });
  fireEvent.change(screen.getByLabelText("New password"), { target: { value: next } });
  fireEvent.change(screen.getByLabelText("Confirm new password"), {
    target: { value: confirmation },
  });
}

describe("account security form", () => {
  it("leads with two-step verification, the password and sessions, and folds the rest", () => {
    renderPage();
    expect(screen.getByText("Session list")).toBeVisible();
    expect(screen.getByText("Authenticator settings")).toBeVisible();
    expect(screen.queryByLabelText("Current password")).toBeNull();
    // Forgetting what agents noted sits unfolded, right after deleting the account.
    const forget = screen.getByText("forget-what-agents-remember");
    expect(forget).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Delete my account" }).compareDocumentPosition(forget) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // Folded but mounted: what acts as you is one click away, not gone.
    expect(screen.getByText("What acts as you")).not.toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: /More account settings/ }));
    expect(screen.getByText("What acts as you")).toBeVisible();
    expect(screen.getByText("Set up before confirmation")).toBeVisible();
    openPasswordForm();
    expect(screen.getByRole("button", { name: "Update password" })).toBeDisabled();
    expect(screen.getByLabelText("Current password")).toHaveAttribute(
      "autocomplete",
      "current-password",
    );
  });

  it("does not allow authenticator management during impersonation", () => {
    auth.impersonation = true;
    renderPage();
    expect(screen.queryByText("Authenticator settings")).not.toBeInTheDocument();
  });

  it.each([
    ["short", "short"],
    ["new-secret", "different-secret"],
  ])("refuses invalid password pair %s", async (next, confirmation) => {
    renderPage();
    openPasswordForm();
    fill(next, confirmation);
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));
    expect(toast.error).toHaveBeenCalled();
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("submits its form once and closes it, cleared, only on success", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    const { container } = renderPage();
    openPasswordForm();
    fill("new-secret");
    const form = container.querySelector("form");
    if (!form) throw new Error("missing password form");
    fireEvent.submit(form);
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/auth/password/change", {
        current_password: "old-secret",
        new_password: "new-secret",
        revoke_credentials: false,
      }),
    );
    await waitFor(() => expect(screen.queryByLabelText("New password")).toBeNull());
    openPasswordForm();
    expect(screen.getByLabelText("New password")).toHaveValue("");
    expect(screen.getByLabelText("Current password")).toHaveValue("");
    expect(screen.getByLabelText("Confirm new password")).toHaveValue("");
  });

  it("retains the draft after a failed password update", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new Error("offline"));
    renderPage();
    openPasswordForm();
    fill("new-secret");
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByLabelText("New password")).toHaveValue("new-secret");
  });

  it("keeps integrations unless the person ticks the choice, and then asks to review them", async () => {
    const user = { id: "u1", email: "ada@example.com" } as User;
    useAuthStore.setState({ user });
    vi.mocked(apiClient.post).mockResolvedValue({});
    vi.mocked(apiClient.get).mockResolvedValue({ credential_review_at: "2026-12-14T10:00:00Z" });
    renderPage();
    openPasswordForm();
    expect(screen.getByRole("checkbox", { name: "Also revoke" })).not.toBeChecked();
    fill("new-secret");
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));

    await waitFor(() =>
      expect(useAuthStore.getState().user?.credential_review_at).toBe("2026-12-14T10:00:00Z"),
    );
    expect(apiClient.get).toHaveBeenCalledWith("/users/me");
    expect(toast.success).toHaveBeenCalledWith("Password updated");
  });

  it("revokes what acts as the person in the same change when they choose it", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    renderPage();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    openPasswordForm();
    fill("new-secret");
    fireEvent.click(screen.getByRole("checkbox", { name: "Also revoke" }));
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/auth/password/change", {
        current_password: "old-secret",
        new_password: "new-secret",
        revoke_credentials: true,
      }),
    );
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Password updated. Everything that acted as you was revoked.",
      ),
    );
    expect(apiClient.get).not.toHaveBeenCalled();
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith());
  });

  it("does not call a changed password a failure when reading the account back fails", async () => {
    useAuthStore.setState({ user: { id: "u1", email: "ada@example.com" } as User });
    vi.mocked(apiClient.post).mockResolvedValue({});
    vi.mocked(apiClient.get).mockRejectedValue(new Error("offline"));
    renderPage();
    openPasswordForm();
    fill("new-secret");
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/users/me"));
    expect(toast.success).toHaveBeenCalledWith("Password updated");
    expect(toast.error).not.toHaveBeenCalled();
    expect(useAuthStore.getState().user?.credential_review_at).toBeUndefined();
  });

  it("does not offer the choice to an administrator acting as the person", () => {
    auth.impersonation = true;
    renderPage();
    openPasswordForm();
    expect(screen.getByRole("checkbox", { name: "Also revoke" })).toBeDisabled();
  });
});
