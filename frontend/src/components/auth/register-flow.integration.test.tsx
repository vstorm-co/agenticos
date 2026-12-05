import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as renderBare, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api-error";
import { RegisterForm } from "./register-form";
import { BrandingProvider } from "@/components/branding/branding-provider";
import { BUILT_IN_BRANDING } from "@/lib/branding";
const env = vi.hoisted(() => ({
  register: vi.fn(),
  login: vi.fn(),
  push: vi.fn(),
  preview: vi.fn(),
  search: new URLSearchParams(),
}));
vi.mock("@/lib/api-client", () => ({
  apiClient: { get: env.preview },
  ApiError: class ApiError extends Error {},
}));
function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderBare(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}
vi.mock("@/hooks", () => ({ useAuth: () => ({ register: env.register, login: env.login }) }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: env.push }),
  useSearchParams: () => env.search,
}));
vi.mock("@/components/auth/oauth-buttons", () => ({ OAuthBlock: () => null }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
beforeEach(() => {
  vi.clearAllMocks();
  env.register.mockResolvedValue({});
  env.login.mockResolvedValue({});
  env.search = new URLSearchParams();
  env.preview.mockRejectedValue(new Error("404"));
});
async function submit() {
  await userEvent.type(screen.getByLabelText(/^email$/i), "person@example.com");
  await userEvent.type(screen.getByLabelText(/^password$/i), "ValidPassword123!");
  await userEvent.type(screen.getByLabelText(/confirm password/i), "ValidPassword123!");
  await userEvent.click(screen.getByRole("button", { name: /^register$/i }));
}
it("signs in a new account and opens the shared start", async () => {
  render(<RegisterForm />);
  await submit();
  await waitFor(() =>
    expect(env.login).toHaveBeenCalledWith(
      { email: "person@example.com", password: "ValidPassword123!" },
      "/onboarding?welcome=1&entry=account",
    ),
  );
  expect(env.push).not.toHaveBeenCalled();
  // The page is leaving; a live Register button would read as a failed attempt.
  expect(screen.getByRole("button", { name: /creating account/i })).toBeDisabled();
});
it("re-enables the form when registration is refused", async () => {
  env.register.mockRejectedValue(new Error("refused"));
  render(<RegisterForm />);
  await submit();
  expect(await screen.findByRole("button", { name: /^register$/i })).toBeEnabled();
});
it("keeps the invitation landing if the new account still needs to sign in", async () => {
  const returnTo = "/invitations/pending?flow=0123456789abcdef0123456789abcdef";
  env.search = new URLSearchParams({ returnTo });
  env.login.mockRejectedValue(new Error("session unavailable"));
  render(<RegisterForm />);
  await submit();
  await waitFor(() =>
    expect(env.push).toHaveBeenCalledWith(
      `/login?registered=true&returnTo=${encodeURIComponent(returnTo)}`,
    ),
  );
  expect(env.register).toHaveBeenCalledTimes(1);
});

it("announces invalid fields and clears their state after correction", async () => {
  render(<RegisterForm />);
  const email = screen.getByLabelText(/^email$/i);
  const password = screen.getByLabelText(/^password$/i);
  const confirmation = screen.getByLabelText(/confirm password/i);
  await userEvent.type(email, "invalid");
  await userEvent.tab();
  expect(email).toHaveAttribute("aria-invalid", "true");
  await userEvent.type(password, "short");
  expect(password).toHaveAttribute("aria-invalid", "true");
  await userEvent.type(confirmation, "different");
  expect(confirmation).toHaveAttribute("aria-invalid", "true");
  await userEvent.clear(email);
  await userEvent.type(email, "person@example.com");
  await userEvent.clear(password);
  await userEvent.type(password, "ValidPassword123!");
  await userEvent.clear(confirmation);
  await userEvent.type(confirmation, "ValidPassword123!");
  for (const field of [email, password, confirmation]) {
    expect(field).toHaveAttribute("aria-invalid", "false");
  }
});

it("sends an invited new account to join its organization", async () => {
  const flow = "0123456789abcdef0123456789abcdef";
  env.search = new URLSearchParams({ returnTo: `/invitations/pending?flow=${flow}` });
  render(<RegisterForm />);
  await submit();
  await waitFor(() =>
    expect(env.login).toHaveBeenCalledWith(
      { email: "person@example.com", password: "ValidPassword123!" },
      `/invitations/pending?flow=${flow}`,
    ),
  );
  expect(env.register).toHaveBeenCalledWith(
    { email: "person@example.com", password: "ValidPassword123!", full_name: undefined },
    flow,
  );
  expect(env.push).not.toHaveBeenCalled();
});

it("does not bypass onboarding for a new account with a chat return path", async () => {
  env.search = new URLSearchParams({ returnTo: "/chat?id=existing-chat" });
  render(<RegisterForm />);
  await submit();
  await waitFor(() =>
    expect(env.login).toHaveBeenCalledWith(
      { email: "person@example.com", password: "ValidPassword123!" },
      "/onboarding?welcome=1&entry=account",
    ),
  );
});

it("names the organization and takes the address the invitation was sent to", async () => {
  const flow = "0123456789abcdef0123456789abcdef";
  env.search = new URLSearchParams({ returnTo: `/invitations/pending?flow=${flow}` });
  env.preview.mockResolvedValue({
    organization_name: "Acme",
    role: "builder",
    email: "invitee@acme.com",
    account_exists: false,
  });
  render(<RegisterForm />);

  expect(await screen.findByText("Join Acme")).toBeInTheDocument();
  expect(screen.getByText(/invited as Builder/)).toBeInTheDocument();
  const email = screen.getByLabelText(/^email$/i);
  expect(email).toHaveValue("invitee@acme.com");
  expect(email).toHaveAttribute("readonly");
  expect(env.preview).toHaveBeenCalledWith(`/invitations/stage?flow=${flow}`);
});

describe("a deployment that has closed sign-up", () => {
  function renderClosed() {
    return render(
      <BrandingProvider branding={{ ...BUILT_IN_BRANDING, signupMode: "closed" }}>
        <RegisterForm />
      </BrandingProvider>,
    );
  }

  it("tells an invitee only an existing account can accept, and signs in toward the invitation", () => {
    // Closed refuses every registration, invitations included: telling the invitee to
    // ask for an invitation sent them for what they already held (#3730).
    const landing = "/invitations/pending?flow=0123456789abcdef0123456789abcdef";
    env.search = new URLSearchParams({ returnTo: landing });

    renderClosed();

    expect(
      screen.getByRole("heading", { name: "Sign in to accept this invitation" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/only an account that already exists can accept/)).toBeInTheDocument();
    expect(screen.queryByText(/Ask an administrator to invite you/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      `/login?returnTo=${encodeURIComponent(landing)}`,
    );
    expect(screen.queryByLabelText(/^email$/i)).not.toBeInTheDocument();
  });

  it("keeps the plain closed page for a visitor who holds no invitation", () => {
    renderClosed();

    expect(screen.getByRole("heading", { name: "Sign-up is closed" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
  });
});

it("tells a new account to open its sign-in link when its sign-in is refused for it", async () => {
  env.login.mockRejectedValue(
    new ApiError(403, "Confirm your email address to continue.", {
      error: { code: "EMAIL_CONFIRMATION_REQUIRED", message: "Confirm your email address." },
    }),
  );
  render(<RegisterForm />);
  await submit();
  expect(await screen.findByText(/Open it to confirm your address/)).toBeInTheDocument();
  expect(screen.getByText("person@example.com")).toBeInTheDocument();
  expect(env.push).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Back to sign in" }));
  expect(env.push).toHaveBeenCalledWith("/login");
});
