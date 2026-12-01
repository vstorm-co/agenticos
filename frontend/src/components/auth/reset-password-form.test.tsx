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

beforeEach(() => vi.clearAllMocks());

async function reset() {
  await userEvent.type(screen.getByLabelText("New password"), "a-new-password");
  await userEvent.type(screen.getByLabelText("Confirm"), "a-new-password");
  await userEvent.click(screen.getByRole("button", { name: /Update password/ }));
}

describe("resetting a forgotten password", () => {
  it("updates the password without disconnecting integrations", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({});
    render(<ResetPasswordForm token="a-reset-token" />);

    expect(screen.queryByRole("checkbox")).toBeNull();
    await reset();

    expect(apiClient.post).toHaveBeenCalledWith("/auth/password-reset/confirm", {
      token: "a-reset-token",
      new_password: "a-new-password",
    });
  });
});
