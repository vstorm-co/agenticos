import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { ProfileIdentitySettings } from "@/components/settings/profile-identity-settings";
import ProfileSettingsPage from "./page";
import ConnectedAccountsPage from "../connected-accounts/page";

vi.mock("@/components/settings/personal-integration-accounts", () => ({
  PersonalIntegrationAccounts: () => <div>Personal integration accounts</div>,
}));
vi.mock("@/hooks/use-mcp-oauth-outcome", () => ({ useMcpOAuthOutcome: vi.fn() }));
vi.mock("@/hooks", () => ({ useAuth: () => ({ user: useAuthStore((state) => state.user) }) }));
vi.mock("@/lib/api-client", () => ({ apiClient: { patch: vi.fn() } }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock("@/components/dashboard/active-sessions", () => ({ ActiveSessions: () => null }));
vi.mock("@/components/settings/appearance-settings", () => ({
  AppearanceSettings: () => <h2>Appearance</h2>,
}));
vi.mock("@/components/settings/chat-home-preferences", () => ({
  ChatHomePreferences: () => <h2>Chat home</h2>,
}));
vi.mock("@/components/settings/personal-model-keys", () => ({ PersonalModelKeys: () => null }));
vi.mock("@/components/settings/coding-accounts", () => ({
  CodingAccounts: () => <h2>Coding accounts</h2>,
}));
vi.mock("@/components/settings/subscription-accounts", () => ({
  SubscriptionAccounts: () => <h2>Subscription accounts</h2>,
}));
vi.mock("@/components/settings/chat-accounts", () => ({
  ChatAccounts: () => <h2>Connected accounts</h2>,
}));
vi.mock("@/components/memory/forget-me", () => ({ ForgetMe: () => null }));

const USER: User = {
  id: "u1",
  email: "member@example.com",
  full_name: "Jamie",
  is_active: true,
  created_at: "2026-01-01T00:00:00Z",
};
beforeEach(() => {
  vi.mocked(apiClient.patch).mockReset();
  useAuthStore.setState({ user: USER });
});

it("puts personal integration accounts on their own settings page", () => {
  const { unmount } = render(<ProfileSettingsPage />);
  expect(screen.queryByText("Personal integration accounts")).not.toBeInTheDocument();
  unmount();

  render(<ConnectedAccountsPage />);
  expect(screen.getByText("Personal integration accounts")).toBeVisible();
});

it("offers saving only when the profile differs from the stored values", async () => {
  render(<ProfileSettingsPage />);
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), " edited");
  expect(screen.getByRole("region", { name: "Unsaved changes" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  await userEvent.clear(screen.getByRole("textbox", { name: "Display name" }));
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), "Jamie");
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  expect(apiClient.patch).not.toHaveBeenCalled();
});

it("discards both halves of the combined profile form from the save bar", async () => {
  render(<ProfileSettingsPage />);
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), " edited");
  await userEvent.type(screen.getByRole("textbox", { name: "Your role" }), "Analyst");
  await userEvent.click(screen.getByRole("button", { name: "Discard" }));
  expect(screen.getByRole("textbox", { name: "Display name" })).toHaveValue("Jamie");
  expect(screen.getByRole("textbox", { name: "Your role" })).toHaveValue("");
  expect(screen.queryByRole("region", { name: "Unsaved changes" })).not.toBeInTheDocument();
});

it("still saves the combined form with Enter in a field", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue({ ...USER, full_name: "Jamie edited" });
  render(<ProfileSettingsPage />);
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), " edited{Enter}");
  await waitFor(() =>
    expect(apiClient.patch).toHaveBeenCalledWith(
      "/users/me",
      expect.objectContaining({ full_name: "Jamie edited" }),
    ),
  );
});

it("saves the changed name and settles back to an unchanged profile", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue({ ...USER, full_name: "Jamie edited" });
  render(<ProfileSettingsPage />);
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), " edited");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(apiClient.patch).toHaveBeenCalledWith(
    "/users/me",
    expect.objectContaining({ full_name: "Jamie edited" }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument(),
  );
});

it("keeps the confirmed email after staging a new address and prevents sending it again", async () => {
  vi.mocked(apiClient.patch).mockResolvedValue({ ...USER, pending_email: "new@example.com" });
  render(<ProfileSettingsPage />);
  await userEvent.clear(screen.getByRole("textbox", { name: "Email" }));
  await userEvent.type(screen.getByRole("textbox", { name: "Email" }), "new@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Email" })).toHaveValue(USER.email),
  );
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  expect(apiClient.patch).toHaveBeenCalledWith(
    "/users/me",
    expect.objectContaining({ email: "new@example.com" }),
  );
  expect(screen.getByText(/new@example.com/)).toBeVisible();
});

it("preserves the edited value when saving fails", async () => {
  vi.mocked(apiClient.patch).mockRejectedValue(new Error("offline"));
  render(<ProfileSettingsPage />);
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), " edited");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
  expect(screen.getByRole("textbox", { name: "Display name" })).toHaveValue("Jamie edited");
});

it("saves the guided identity before moving to the next question", async () => {
  const next = vi.fn();
  vi.mocked(apiClient.patch)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ ...USER, full_name: "Jamie edited" });
  render(<ProfileIdentitySettings section="identity" onContinue={next} saveLabel="Continue" />);
  await userEvent.type(screen.getByRole("textbox", { name: "Display name" }), " edited");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled());
  expect(next).not.toHaveBeenCalled();
  expect(screen.getByRole("textbox", { name: "Display name" })).toHaveValue("Jamie edited");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  await waitFor(() => expect(next).toHaveBeenCalledOnce());
});

it("places appearance before connected accounts in reading and keyboard order", () => {
  render(<ProfileSettingsPage />);
  const headings = screen
    .getAllByRole("heading", { level: 2 })
    .map((heading) => heading.textContent);
  expect(headings.indexOf("Connected accounts")).toBeLessThan(headings.indexOf("Coding accounts"));
  expect(headings.indexOf("Appearance")).toBeLessThan(headings.indexOf("Connected accounts"));
  expect(screen.queryByRole("heading", { name: "Subscription accounts" })).not.toBeInTheDocument();
});

it("lays the profile out as one column of cards, with no save at its top", () => {
  const { container } = render(<ProfileSettingsPage />);
  const column = container.firstElementChild;
  expect(column).toHaveClass("flex", "flex-col");
  expect(column).not.toHaveClass("grid");
  expect(screen.queryByRole("button", { name: /save/i })).not.toBeInTheDocument();
});
