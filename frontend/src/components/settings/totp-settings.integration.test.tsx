import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import { apiClient } from "@/lib/api-client";
import { useAuthStore } from "@/stores";
import type { User } from "@/types";
import { MFA_STEP_DEADLINE_MS, TotpSettings } from "./totp-settings";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});

it("enrolls an authenticator, reveals recovery codes once, and replaces the session", async () => {
  vi.mocked(apiClient.get).mockResolvedValueOnce({ available: true, enabled: false });
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({
      enrollment: "pending-setup",
      provisioning_uri: "otpauth://totp/Example?secret=EXAMPLE",
      manual_key: "EXAMPLE",
    })
    .mockResolvedValueOnce({
      recovery_codes: ["one-use-recovery-code"],
      access_token: "new-token",
    });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TotpSettings userId="u-1" />
    </QueryClientProvider>,
  );

  await userEvent.click(
    await screen.findByRole("button", { name: "Enable two-step verification" }),
  );
  expect(screen.getByLabelText("Current password")).toHaveFocus();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.getByRole("button", { name: "Enable two-step verification" })).toHaveFocus();
  await userEvent.click(screen.getByRole("button", { name: "Enable two-step verification" }));
  await userEvent.type(screen.getByLabelText("Current password"), "my-password");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(
    await screen.findByRole("img", { name: "Authenticator setup QR code" }),
  ).toBeInTheDocument();
  expect(apiClient.post).toHaveBeenCalledWith(
    "/auth/mfa/totp/enroll",
    { password: "my-password" },
    { signal: expect.any(AbortSignal) },
  );
  expect(screen.getByText("Scan this QR code with your authenticator app.")).toHaveFocus();
  const manualKey = screen.getByText("EXAMPLE", { exact: true });
  const revealKey = screen.getByText("Or enter this setup key manually.");
  expect(revealKey.closest("details")).not.toHaveAttribute("open");
  await userEvent.click(revealKey);
  expect(revealKey.closest("details")).toHaveAttribute("open");
  expect(manualKey).toBeVisible();

  await userEvent.type(screen.getByLabelText("Six-digit code"), "012345");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(await screen.findByText("one-use-recovery-code")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Save your recovery codes" })).toHaveFocus();
  expect(screen.getByRole("button", { name: "Download .txt" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Copy all codes" })).toBeVisible();
  expect(apiClient.post).toHaveBeenCalledWith(
    "/auth/mfa/totp/confirm",
    { enrollment: "pending-setup", code: "012345" },
    { lockWaitDeadline: expect.any(AbortSignal) },
  );
  expect(useAuthStore.getState().accessToken).toBe("new-token");

  await userEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.queryByText("one-use-recovery-code")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Download .txt" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Copy all codes" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Disable two-step verification" })).toBeInTheDocument();
});

it("clears the current session's verified state after disabling the authenticator", async () => {
  useAuthStore.setState({ user: { id: "u-1", mfa_verified: true } as User });
  vi.mocked(apiClient.get).mockResolvedValueOnce({ available: true, enabled: true });
  vi.mocked(apiClient.post).mockResolvedValueOnce({ access_token: "replacement" });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TotpSettings userId="u-1" />
    </QueryClientProvider>,
  );
  try {
    await userEvent.click(
      await screen.findByRole("button", { name: "Disable two-step verification" }),
    );
    await userEvent.type(screen.getByLabelText("Current password"), "my-password");
    await userEvent.type(screen.getByLabelText("Authenticator code or recovery code"), "012345");
    await userEvent.click(screen.getByRole("button", { name: "Disable two-step verification" }));
    expect(
      await screen.findByRole("button", { name: "Enable two-step verification" }),
    ).toBeVisible();
    expect(apiClient.post).toHaveBeenCalledWith(
      "/auth/mfa/totp/disable",
      { password: "my-password", code: "012345" },
      { lockWaitDeadline: expect.any(AbortSignal) },
    );
    expect(useAuthStore.getState().user?.mfa_verified).toBe(false);
  } finally {
    useAuthStore.setState({ user: null, accessToken: null });
  }
});

it.each(["totp", "recovery"])(
  "does not disable MFA when %s attempts are locked and permits an alternate factor",
  async (factor) => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ available: true, enabled: true });
    vi.mocked(apiClient.post)
      .mockRejectedValueOnce(
        new ApiError(401, "Locked", {
          error: {
            code: "AUTHENTICATION_ERROR",
            message: "Locked",
            details: { reason: "mfa_factor_locked", factor },
          },
        }),
      )
      .mockResolvedValueOnce({ access_token: "replacement" });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TotpSettings userId="u-1" />
      </QueryClientProvider>,
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "Disable two-step verification" }),
    );
    const password = screen.getByLabelText("Current password");
    const code = screen.getByLabelText("Authenticator code or recovery code");
    await userEvent.type(password, "my-password");
    await userEvent.type(code, factor === "totp" ? "123456" : "a".repeat(32));
    await userEvent.click(screen.getByRole("button", { name: "Disable two-step verification" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      factor === "totp" ? "Use a recovery code" : "Use your authenticator app",
    );
    expect(password).toHaveValue("my-password");
    expect(
      screen.queryByRole("button", { name: "Enable two-step verification" }),
    ).not.toBeInTheDocument();
    await userEvent.clear(code);
    const alternative = factor === "totp" ? "b".repeat(32) : "654321";
    await userEvent.type(code, alternative);
    await userEvent.click(screen.getByRole("button", { name: "Disable two-step verification" }));
    expect(
      await screen.findByRole("button", { name: "Enable two-step verification" }),
    ).toBeVisible();
    expect(apiClient.post).toHaveBeenLastCalledWith(
      "/auth/mfa/totp/disable",
      { password: "my-password", code: alternative },
      { lockWaitDeadline: expect.any(AbortSignal) },
    );
  },
);

it("ends a Verify stuck behind another session writer with an error to retry", async () => {
  vi.mocked(apiClient.get).mockResolvedValueOnce({ available: true, enabled: false });
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({
      enrollment: "pending-setup",
      provisioning_uri: "otpauth://totp/Example?secret=EXAMPLE",
      manual_key: "EXAMPLE",
    })
    .mockImplementationOnce(
      (_path, _body, options) =>
        new Promise((_resolve, reject) => {
          // The lock wait is the one thing the deadline may end.
          const deadline = (options as { lockWaitDeadline: AbortSignal }).lockWaitDeadline;
          deadline.addEventListener("abort", () => reject(deadline.reason), { once: true });
        }),
    );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TotpSettings userId="u-1" required />
    </QueryClientProvider>,
  );
  await userEvent.click(
    await screen.findByRole("button", { name: "Enable two-step verification" }),
  );
  await userEvent.type(screen.getByLabelText("Current password"), "my-password");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  await userEvent.type(await screen.findByLabelText("Six-digit code"), "012345");

  const controller = new AbortController();
  const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(controller.signal);
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(timeout).toHaveBeenCalledWith(MFA_STEP_DEADLINE_MS);
  controller.abort(new DOMException("Timed out", "TimeoutError"));

  expect(await screen.findByText(/did not answer in time/i)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Verify" })).toBeEnabled();
  timeout.mockRestore();
});

it("lets a Verify the server has received answer after the deadline", async () => {
  vi.mocked(apiClient.get).mockResolvedValueOnce({ available: true, enabled: false });
  let answer: (value: { recovery_codes: string[]; access_token: string }) => void = () => {};
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({
      enrollment: "pending-setup",
      provisioning_uri: "otpauth://totp/Example?secret=EXAMPLE",
      manual_key: "EXAMPLE",
    })
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          answer = resolve;
        }),
    );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TotpSettings userId="u-1" required />
    </QueryClientProvider>,
  );
  await userEvent.click(
    await screen.findByRole("button", { name: "Enable two-step verification" }),
  );
  await userEvent.type(screen.getByLabelText("Current password"), "my-password");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  await userEvent.type(await screen.findByLabelText("Six-digit code"), "012345");

  const controller = new AbortController();
  const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(controller.signal);
  try {
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    controller.abort(new DOMException("Timed out", "TimeoutError"));
    answer({ recovery_codes: ["late-recovery-code"], access_token: "late-token" });

    expect(await screen.findByText("late-recovery-code")).toBeInTheDocument();
    expect(screen.queryByText(/did not answer in time/i)).not.toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBe("late-token");
  } finally {
    timeout.mockRestore();
    useAuthStore.setState({ accessToken: null });
  }
});
