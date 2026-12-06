import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BrandingProvider } from "@/components/branding/branding-provider";
import { BUILT_IN_BRANDING } from "@/lib/branding";
import { LoginForm } from "./login-form";
import { PublicConfigProvider } from "@/components/public-config/public-config-provider";
import { apiClient, ApiError } from "@/lib/api-client";
import { DEFAULT_PUBLIC_CONFIG } from "@/lib/public-config";

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// The query the page was opened with, which a test sets before mounting.
const query = vi.hoisted(() => ({ current: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => query.current,
  usePathname: () => "/login",
  useParams: () => ({}),
  redirect: vi.fn(),
  permanentRedirect: vi.fn(),
}));

const FLOW = "0123456789abcdef0123456789abcdef";

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PublicConfigProvider
        config={{
          ...DEFAULT_PUBLIC_CONFIG,
          oauthProviders: ["ldap", "google"],
          ldapDisplayName: "Active Directory",
        }}
      >
        <BrandingProvider branding={{ ...BUILT_IN_BRANDING, signInProviders: ["ldap", "google"] }}>
          <LoginForm />
        </BrandingProvider>
      </PublicConfigProvider>
    </QueryClientProvider>,
  );
}

async function openDirectoryForm() {
  await userEvent.click(screen.getByRole("button", { name: "Continue with Active Directory" }));
}

async function signIn(username: string, password: string) {
  await userEvent.type(screen.getByLabelText("Active Directory username"), username);
  await userEvent.type(screen.getByLabelText("Password"), password);
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/login");
  query.current = new URLSearchParams();
  // Signed out on load: the session check answers 401.
  vi.mocked(apiClient.get).mockRejectedValue(new ApiError(401, "Not authenticated"));
});

describe("signing in with a directory account", () => {
  it("swaps the email form for a username form named after the directory", async () => {
    mount();
    await openDirectoryForm();

    expect(screen.getByText("Sign in with Active Directory")).toBeInTheDocument();
    // A username, not an address: `jdoe` is what the directory binds with.
    expect(screen.getByLabelText("Active Directory username")).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("Active Directory username")).toHaveAttribute(
      "autocomplete",
      "username",
    );
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Continue with Google" })).not.toBeInTheDocument();
  });

  it("posts the username and password to the directory sign-in", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      user: { id: "u-1", email: "jdoe@acme.test", is_active: true, created_at: "" },
      access_token: "t",
    });
    mount();
    await openDirectoryForm();

    await signIn("jdoe", "s3cret");

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/auth/ldap/login",
        { username: "jdoe", password: "s3cret" },
        { signal: expect.any(AbortSignal) },
      ),
    );
  });

  it("names a staged invitation's flow, so the account it creates is admitted", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      user: { id: "u-1", email: "jdoe@acme.test", is_active: true, created_at: "" },
      access_token: "t",
    });
    window.history.replaceState(
      null,
      "",
      `/login?returnTo=${encodeURIComponent(`/invitations/pending?flow=${FLOW}`)}`,
    );
    mount();
    await openDirectoryForm();

    await signIn("jdoe", "s3cret");

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        `/auth/ldap/login?flow=${FLOW}`,
        { username: "jdoe", password: "s3cret" },
        { signal: expect.any(AbortSignal) },
      ),
    );
  });

  it("shows the directory's refusal in the form, and lets the person try again", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(401, "Invalid username or password", {
        error: { code: "DIRECTORY_CREDENTIALS_REJECTED", message: "Invalid username or password" },
      }),
    );
    mount();
    await openDirectoryForm();

    await signIn("jdoe", "wrong");

    expect(await screen.findByText("Invalid username or password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("says sign-in failed for a failure that is not a refusal", async () => {
    vi.mocked(apiClient.post).mockRejectedValue("offline");
    mount();
    await openDirectoryForm();

    await signIn("jdoe", "pw");

    expect(await screen.findByText("Sign-in failed. Please try again.")).toBeInTheDocument();
  });

  it("says the server did not answer when a sign-in times out", async () => {
    // A request a dead connection swallowed spun the button until a reload.
    vi.mocked(apiClient.post).mockRejectedValue(new DOMException("timed out", "TimeoutError"));
    mount();
    await openDirectoryForm();

    await signIn("jdoe", "pw");

    expect(
      await screen.findByText(
        "The server did not answer in time. Check your connection and try again.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("says the same for the password form", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new DOMException("timed out", "TimeoutError"));
    mount();

    await userEvent.type(screen.getByLabelText("Email"), "a@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "pw");
    await userEvent.click(screen.getByRole("button", { name: /Sign in|Login/ }));

    expect(
      await screen.findByText(
        "The server did not answer in time. Check your connection and try again.",
      ),
    ).toBeInTheDocument();
  });

  it("says why a sign-in that left the page sent the person back", () => {
    // A Kerberos challenge the browser could not answer ends at /login?error=...
    query.current = new URLSearchParams({ error: "No Kerberos ticket was offered." });
    mount();

    expect(screen.getByText("No Kerberos ticket was offered.")).toBeInTheDocument();
  });

  it("posts the form, so a submit before hydration never puts the password in the URL", () => {
    mount();

    expect(screen.getByLabelText("Password").closest("form")).toHaveAttribute("method", "post");
  });

  it("turns a bare error code from the OAuth callback into a sentence", () => {
    query.current = new URLSearchParams({ error: "missing_code" });
    mount();

    expect(screen.getByRole("alert")).toHaveTextContent("Sign-in failed. Please try again.");
    expect(screen.queryByText("missing_code")).not.toBeInTheDocument();
  });

  it("goes back to email and password", async () => {
    mount();
    await openDirectoryForm();

    await userEvent.click(screen.getByRole("button", { name: "Use email and password instead" }));

    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue with Active Directory" })).toBeVisible();
  });
});

describe("credential refusal feedback", () => {
  it.each([false, true])(
    "marks only rejected credentials, including directory=%s",
    async (directory) => {
      vi.mocked(apiClient.post).mockRejectedValue(
        new ApiError(401, "Invalid credentials", {
          error: {
            code: directory ? "DIRECTORY_CREDENTIALS_REJECTED" : "AUTHENTICATION_ERROR",
            message: "Invalid credentials",
            details: directory ? null : { reason: "invalid_credentials" },
          },
        }),
      );
      mount();
      if (directory) await openDirectoryForm();
      await userEvent.type(
        screen.getByLabelText(directory ? "Active Directory username" : "Email"),
        directory ? "jdoe" : "ada@example.com",
      );
      const password = screen.getByLabelText("Password");
      await userEvent.type(password, "retained-password");
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
      await waitFor(() => expect(password).toHaveAttribute("aria-invalid", "true"));
      expect(password).toHaveValue("retained-password");
      expect(password).toHaveAccessibleDescription();
      await userEvent.type(password, "1");
      expect(password).toHaveAttribute("aria-invalid", "false");
      vi.mocked(apiClient.post).mockRejectedValue(new ApiError(503, "Unavailable"));
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
      await screen.findByRole("alert");
      expect(password).toHaveAttribute("aria-invalid", "false");
    },
  );
  it.each([false, true])(
    "keeps a disabled-account 401 separate from the password, directory=%s",
    async (directory) => {
      vi.mocked(apiClient.post).mockRejectedValue(
        new ApiError(401, "User account is disabled", {
          error: {
            code: "AUTHENTICATION_ERROR",
            message: "User account is disabled",
            details: null,
          },
        }),
      );
      mount();
      if (directory) await openDirectoryForm();
      await userEvent.type(
        screen.getByLabelText(directory ? "Active Directory username" : "Email"),
        directory ? "jdoe" : "ada@example.com",
      );
      const password = screen.getByLabelText("Password");
      await userEvent.type(password, "correct-password");
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
      await expect(screen.findByRole("alert")).resolves.toHaveTextContent(
        "User account is disabled",
      );
      expect(password).toHaveAttribute("aria-invalid", "false");
      expect(password).toHaveValue("correct-password");
    },
  );
});

it("keeps where the visitor was headed on the forgot-password link", () => {
  // An invitee who forgot their password used to lose the invitation at this link
  // (#3730): the reset knew nothing of the pending landing they were signing in for.
  const landing = `/invitations/pending?flow=${FLOW}`;
  query.current = new URLSearchParams({ returnTo: landing });

  mount();

  expect(screen.getByRole("link", { name: "Forgot?" })).toHaveAttribute(
    "href",
    `/forgot-password?returnTo=${encodeURIComponent(landing)}`,
  );
});

it("describes a malformed email with its field error", async () => {
  mount();
  const email = screen.getByRole("textbox", { name: "Email" });
  await userEvent.type(email, "not-an-address");
  await userEvent.tab();
  expect(email).toHaveAttribute("aria-invalid", "true");
  expect(email).toHaveAccessibleDescription("Please enter a valid email address");
});

it("keeps the user signed out until the authenticator or recovery code is accepted", async () => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ mfa_required: true, challenge: "pending-proof" })
    .mockRejectedValueOnce(
      new ApiError(401, "Incorrect code", {
        error: {
          code: "AUTHENTICATION_ERROR",
          message: "Incorrect code",
          details: { reason: "mfa_invalid_code" },
        },
      }),
    )
    .mockResolvedValueOnce({
      user: { id: "u-1", email: "member@example.com", is_active: true, created_at: "" },
      access_token: "verified-token",
    });
  mount();
  await userEvent.type(screen.getByLabelText("Email"), "member@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "local-password");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

  const code = await screen.findByRole("textbox", { name: "Authenticator code or recovery code" });
  expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
  expect(code).toHaveFocus();
  await userEvent.type(code, "123456");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "This code is invalid or has already been used.",
  );

  await userEvent.clear(code);
  await userEvent.type(code, "a".repeat(32));
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(apiClient.post).toHaveBeenLastCalledWith(
    "/auth/mfa/verify",
    {
      challenge: "pending-proof",
      code: "a".repeat(32),
    },
    { signal: expect.any(AbortSignal) },
  );
});

it.each([
  [
    "totp",
    "Authenticator code attempts for this account are locked. Use a recovery code or ask your deployment operator to unlock attempts.",
  ],
  [
    "recovery",
    "Recovery code attempts for this account are locked. Use your authenticator app or ask your deployment operator to unlock attempts.",
  ],
])("keeps the challenge usable after %s attempts are locked", async (factor, message) => {
  vi.mocked(apiClient.post)
    .mockResolvedValueOnce({ mfa_required: true, challenge: "pending-proof" })
    .mockRejectedValueOnce(
      new ApiError(401, "Factor locked", {
        error: {
          code: "AUTHENTICATION_ERROR",
          message: "Factor locked",
          details: { reason: "mfa_factor_locked", factor },
        },
      }),
    )
    .mockResolvedValueOnce({
      user: { id: "u-1", email: "member@example.com", is_active: true, created_at: "" },
      access_token: "verified-token",
    });
  mount();
  await userEvent.type(screen.getByLabelText("Email"), "member@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "local-password");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  const code = await screen.findByRole("textbox", { name: "Authenticator code or recovery code" });
  const rejected = factor === "totp" ? "123456" : "a".repeat(32);
  await userEvent.type(code, rejected);
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(code).toHaveValue(rejected);
  expect(code).toHaveAccessibleDescription(message);
  expect(screen.getByRole("button", { name: "Verify" })).toBeEnabled();
  await userEvent.clear(code);
  const alternative = factor === "totp" ? "b".repeat(32) : "654321";
  await userEvent.type(code, alternative);
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(apiClient.post).toHaveBeenLastCalledWith(
    "/auth/mfa/verify",
    { challenge: "pending-proof", code: alternative },
    { signal: expect.any(AbortSignal) },
  );
});

describe("signing in with an unconfirmed address", () => {
  it("explains why a session ended before the person signs in again", () => {
    query.current = new URLSearchParams({ reason: "email-confirmation" });
    mount();
    expect(screen.getByRole("status")).toHaveTextContent(/not confirmed yet/);
  });

  it("says nothing about confirmation on an ordinary visit", () => {
    mount();
    expect(screen.queryByText(/not confirmed yet/)).not.toBeInTheDocument();
  });

  it("says a sign-in link is on its way instead of reporting an error", async () => {
    const { toast } = await import("sonner");
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(403, "Confirm your email address to continue.", {
        error: {
          code: "EMAIL_CONFIRMATION_REQUIRED",
          message: "Confirm your email address to continue.",
        },
      }),
    );
    mount();
    await userEvent.type(screen.getByLabelText("Email"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "s3cret-pass");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText(/Open it to confirm your address/)).toBeInTheDocument();
    expect(screen.getByText("ada@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Back to sign in" }));
    expect(screen.getByLabelText("Email")).toHaveValue("ada@example.com");
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });
});
