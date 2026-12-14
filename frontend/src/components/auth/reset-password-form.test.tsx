import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ResetPasswordForm } from "./reset-password-form";
import { apiClient } from "@/lib/api-client";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: { post: vi.fn() },
}));
vi.mock("@/components/branding/branding-provider", () => ({
  useBranding: () => ({ passwordSignInEnabled: true }),
}));

const push = vi.hoisted(() => vi.fn());
const searchParams = vi.hoisted(() => ({ value: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => searchParams.value,
}));

beforeEach(() => {
  vi.clearAllMocks();
  searchParams.value = new URLSearchParams();
});

async function reset() {
  await userEvent.type(screen.getByLabelText("New password"), "a-new-password");
  await userEvent.type(screen.getByLabelText("Confirm"), "a-new-password");
  await userEvent.click(screen.getByRole("button", { name: /Update password/ }));
}

describe("resetting a forgotten password", () => {
  it("updates the password without disconnecting integrations", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<ResetPasswordForm token="a-reset-token" />);

    expect(
      screen.getByRole("checkbox", { name: "Also revoke everything that acts as me" }),
    ).not.toBeChecked();
    await reset();

    expect(apiClient.post).toHaveBeenCalledWith("/auth/password-reset/confirm", {
      token: "a-reset-token",
      new_password: "a-new-password",
      revoke_credentials: false,
    });
  });

  it("revokes what acts as the person too when they choose it", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<ResetPasswordForm token="a-reset-token" />);

    await userEvent.click(
      screen.getByRole("checkbox", { name: "Also revoke everything that acts as me" }),
    );
    await reset();

    expect(apiClient.post).toHaveBeenCalledWith("/auth/password-reset/confirm", {
      token: "a-reset-token",
      new_password: "a-new-password",
      revoke_credentials: true,
    });
  });
});

describe("after the new password is set", () => {
  it("signs in toward the invitation the reset was asked for", async () => {
    const landing = "/invitations/pending?flow=0123456789abcdef0123456789abcdef";
    searchParams.value = new URLSearchParams({ token: "a-reset-token", returnTo: landing });
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<ResetPasswordForm token="a-reset-token" />);

    await reset();

    expect(push).toHaveBeenCalledWith(`/login?returnTo=${encodeURIComponent(landing)}`);
  });

  it("signs in plainly when the link carried no destination", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<ResetPasswordForm token="a-reset-token" />);

    await reset();

    expect(push).toHaveBeenCalledWith("/login");
  });
});
