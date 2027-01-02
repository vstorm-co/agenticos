import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthGuard } from "./auth-guard";
import { SessionChangedError } from "@/lib/api-error";
import { apiClient, ApiError } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import type { User } from "@/types";
import { useAuthStore } from "@/stores";

/**
 * What the guard hands to the login page when it turns a visitor away.
 *
 * The adoption side of the guard is covered by
 * `session-adoption.integration.test.tsx`; this file covers the refusal. The
 * `returnTo` it builds is the only copy of where the visitor was headed, so
 * anything it drops - the fragment is the easy one to drop, `pathname + search`
 * reads complete - is silently swallowed by the login round trip.
 */
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiClient: { get: vi.fn(), post: vi.fn() } };
});
// Stable across renders, as the real hook's `useCallback` is - the verify effect
// depends on it, and a fresh function per render would re-run the effect on every
// state change and stage the same token twice.
const adoptSession = vi.hoisted(() => vi.fn());
// Whether a failed check leaves the apps signed in offline - `use-auth`'s rule,
// tested there; here, what the guard does with its answer.
const offline = vi.hoisted(() => ({ stays: false }));
vi.mock("@/hooks/use-auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-auth")>()),
  useAdoptSession: () => adoptSession,
  readSession: () => apiClient.get("/auth/me"),
  stayOffline: () => offline.stays,
}));

// One router object across renders, as `next/navigation` hands out: a fresh one per
// render would re-run the verify effect on every state change and stage twice.
const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
const replace = router.replace;
vi.mock("next/navigation", () => ({ useRouter: () => router }));

vi.mock("@/components/layout/mfa-policy-gate", () => ({
  MfaSetupGate: ({ userId }: { userId: string }) => <p>Set up MFA for {userId}</p>,
}));

const FLOW = "0123456789abcdef0123456789abcdef";
const PENDING_FOR_FLOW = `${ROUTES.INVITATION_PENDING}?flow=${FLOW}`;

beforeEach(() => {
  vi.clearAllMocks();
  offline.stays = false;
  adoptSession.mockImplementation((user: User, token: string | null) => {
    useAuthStore.getState().setSessionOwnerId(user.id);
    useAuthStore.getState().setUser(user);
    useAuthStore.getState().setAccessToken(token);
  });
  useAuthStore.getState().logout();
});

function renderGuard() {
  return render(
    <AuthGuard>
      <p>the dashboard</p>
    </AuthGuard>,
  );
}

describe("the dashboard guard, offline in the apps (#2097)", () => {
  it("leaves the kept account on its page rather than sending it to sign in", async () => {
    offline.stays = true;
    useAuthStore.setState({
      user: { id: "kept", email: "kept@example.test", is_active: true, created_at: "" },
      isAuthenticated: false,
    });
    vi.mocked(apiClient.get).mockRejectedValue(new TypeError("Failed to fetch"));

    renderGuard();

    expect(await screen.findByText("the dashboard")).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("a session check while the server is unavailable", () => {
  it.each([
    ...[429, 500, 503].map((status) => new ApiError(status, "Unavailable")),
    new DOMException(undefined, "TimeoutError"),
  ])("keeps the login cookie after %s and offers a retry", async (failure) => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(failure);
    renderGuard();
    expect(await screen.findByText("Your session could not be checked")).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      id: "u-1",
      email: "person@example.com",
      access_token: "fresh",
    });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() =>
      expect(adoptSession).toHaveBeenCalledWith(
        { id: "u-1", email: "person@example.com" },
        "fresh",
      ),
    );
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("a session check that never got an answer", () => {
  it("is not called an outage at once, since leaving the page looks the same", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new TypeError("Failed to fetch"));
    renderGuard();
    await act(async () => {});
    expect(screen.queryByText("Your session could not be checked")).not.toBeInTheDocument();
    expect(await screen.findByText("Your session could not be checked")).toBeInTheDocument();
  });

  it("says nothing once a newer check has answered", async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(new TypeError("Failed to fetch"));
    renderGuard();
    await act(async () => {});
    act(() => useAuthStore.setState({ isAuthenticated: true }));
    vi.mocked(apiClient.get).mockReturnValue(new Promise(() => {}));
    act(() => useAuthStore.setState({ isAuthenticated: false }));
    await act(() => new Promise((resolve) => setTimeout(resolve, 1_200)));
    expect(screen.queryByText("Your session could not be checked")).not.toBeInTheDocument();
  });
});

describe("the dashboard guard, refusing", () => {
  it("redirects an already open agent page when the session is revoked", async () => {
    window.history.replaceState(null, "", "/agents/a-1?tab=spec");
    useAuthStore.setState({ isAuthenticated: true });
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));
    renderGuard();
    expect(screen.getByText("the dashboard")).toBeInTheDocument();
    await act(async () => useAuthStore.getState().logout());
    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(
        `${ROUTES.LOGIN}?returnTo=${encodeURIComponent("/agents/a-1?tab=spec")}`,
      ),
    );
  });

  it("sends a sign-out that already reached the login page there without a returnTo", async () => {
    // Signing out moves to the login page before this guard's check comes back;
    // a returnTo of /login sent the next sign-in back to the form.
    window.history.replaceState(null, "", "/login");
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));

    renderGuard();

    await waitFor(() => expect(replace).toHaveBeenCalledWith(ROUTES.LOGIN));
  });

  it("carries the whole address to login - path, query and fragment", async () => {
    window.history.replaceState(null, "", "/agents/a-1?tab=spec#monthly");
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));

    renderGuard();

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(
        `${ROUTES.LOGIN}?returnTo=${encodeURIComponent("/agents/a-1?tab=spec#monthly")}`,
      ),
    );
  });

  it("exchanges an invitation token before login and returns a landing bound to its flow (#1414)", async () => {
    // A signed-out invitee's token must not ride the round trip. The guard stages it
    // - into an httpOnly cookie the exchange sets - and sends them to the pending
    // landing naming the flow, so `returnTo` carries no credential into history or
    // session storage, and the landing can find this staging's cookie among others.
    window.history.replaceState(null, "", "/invitations/a-live-token");
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));
    vi.mocked(apiClient.post).mockResolvedValue({ staged: true, flow: FLOW });

    renderGuard();

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/invitations/stage", { token: "a-live-token" }),
    );
    expect(replace).toHaveBeenCalledWith(
      `${ROUTES.LOGIN}?returnTo=${encodeURIComponent(PENDING_FOR_FLOW)}`,
    );
  });

  it("stays on the invitation when staging fails, and offers to try again", async () => {
    // The token in the URL is the only credential the invitee holds. Leaving for the
    // credential-free landing with nothing staged - on a transient failure or a rate
    // limit - would lose it: they would sign in and find no invitation to accept.
    window.history.replaceState(null, "", "/invitations/a-live-token");
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(429, "Too many requests"));

    renderGuard();

    await screen.findByText(/could not be prepared/i);
    expect(replace).not.toHaveBeenCalled();
    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
    expect(window.location.pathname).toBe("/invitations/a-live-token");
  });

  it("says a refused link is dead and offers sign-in, never a retry that cannot work", async () => {
    // An expired, withdrawn or used link used to land on "try again" for ever: the
    // staging could not tell it from a server that was briefly away (#3730).
    window.history.replaceState(null, "", "/invitations/a-dead-token");
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));
    vi.mocked(apiClient.post).mockRejectedValue(new ApiError(404, "Not found"));

    renderGuard();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This invitation link can no longer be used");
    expect(alert).toHaveTextContent("Ask whoever invited you for a new link.");
    expect(screen.queryByRole("button", { name: /try again/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(replace).toHaveBeenCalledWith(ROUTES.LOGIN);
  });

  it("retries the exchange from the error state and leaves once it succeeds", async () => {
    window.history.replaceState(null, "", "/invitations/a-live-token");
    vi.mocked(apiClient.get).mockRejectedValue(new Error("401"));
    vi.mocked(apiClient.post)
      .mockRejectedValueOnce(new ApiError(503, "Unavailable"))
      .mockResolvedValueOnce({ staged: true, flow: FLOW });

    renderGuard();
    await userEvent.click(await screen.findByRole("button", { name: /try again/i }));

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(
        `${ROUTES.LOGIN}?returnTo=${encodeURIComponent(PENDING_FOR_FLOW)}`,
      ),
    );
    expect(apiClient.post).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/could not be prepared/i)).not.toBeInTheDocument();
  });
});

it("offers a deliberate sign-in path after a temporary session failure and preserves the destination", async () => {
  window.history.replaceState(null, "", "/chat?id=conversation#answer");
  vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(503, "Unavailable"));
  renderGuard();
  await userEvent.click(await screen.findByRole("button", { name: "Sign in again" }));
  expect(replace).toHaveBeenCalledWith(
    `${ROUTES.LOGIN}?returnTo=${encodeURIComponent("/chat?id=conversation#answer")}`,
  );
  expect(apiClient.post).not.toHaveBeenCalled();
});

it("gives a globally restricted session access to MFA setup before opening the console", () => {
  useAuthStore.setState({
    isAuthenticated: true,
    user: {
      id: "a-1",
      email: "alice@example.com",
      is_active: true,
      created_at: "",
      mfa_required: true,
      mfa_verified: false,
    },
  });
  renderGuard();

  expect(screen.getByText("Set up MFA for a-1")).toBeInTheDocument();
  expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
});

function proof(id: string): User & { access_token: string } {
  return {
    id,
    email: `${id}@example.test`,
    is_active: true,
    created_at: "",
    access_token: `confirmed-${id}`,
  };
}

it.each(["retry", "reproof-B"])(
  "keeps persisted auth closed while the authoritative recheck is pending, then recovers through %s",
  async (recovery) => {
    let reject: (error: unknown) => void = () => {};
    let resolveProof: (value: ReturnType<typeof proof>) => void = () => {};
    let rejectProof: (error: unknown) => void = () => {};
    vi.mocked(apiClient.get)
      .mockReset()
      .mockReturnValueOnce(
        new Promise<never>((_resolve, refuse) => {
          reject = refuse;
        }),
      )
      .mockReturnValueOnce(
        new Promise<ReturnType<typeof proof>>((resolve, refuse) => {
          resolveProof = resolve;
          rejectProof = refuse;
        }),
      );
    renderGuard();
    await act(async () => {
      useAuthStore.setState({ user: proof("A"), isAuthenticated: true });
      reject(new SessionChangedError());
    });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
    if (recovery === "retry") {
      await act(async () => {
        rejectProof(new SessionChangedError());
      });
      expect(await screen.findByText("Your session could not be checked")).toBeInTheDocument();
      await act(async () => {
        await Promise.resolve();
      });
      expect(apiClient.get).toHaveBeenCalledTimes(2);
      expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
      vi.mocked(apiClient.get).mockResolvedValueOnce(proof("A"));
      await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    } else {
      await act(async () => {
        resolveProof(proof("B"));
      });
    }
    expect(await screen.findByText("the dashboard")).toBeInTheDocument();
    expect(apiClient.get).toHaveBeenCalledTimes(recovery === "retry" ? 3 : 2);
    expect(replace).not.toHaveBeenCalled();
  },
);

it("hides a previously verified view immediately when local proof is isolated, then adopts the authoritative owner", async () => {
  vi.mocked(apiClient.get).mockResolvedValueOnce({
    id: "A",
    email: "A@example.test",
    is_active: true,
    created_at: "",
    access_token: "token-A",
  });
  renderGuard();
  expect(await screen.findByText("the dashboard")).toBeInTheDocument();
  let confirm: (value: User & { access_token: string }) => void = () => {};
  vi.mocked(apiClient.get).mockReturnValueOnce(
    new Promise<User & { access_token: string }>((resolve) => {
      confirm = resolve;
    }),
  );
  act(() => {
    useAuthStore.getState().dropLocalSessionView();
  });
  expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  await act(async () => {
    confirm({
      id: "B",
      email: "B@example.test",
      is_active: true,
      created_at: "",
      access_token: "token-B",
    });
  });
  expect(await screen.findByText("the dashboard")).toBeInTheDocument();
  expect(useAuthStore.getState().user?.id).toBe("B");
  expect(replace).not.toHaveBeenCalled();
});

it("rechecks B authoritatively when B was adopted before the older cancellation handler", async () => {
  let reject: (error: unknown) => void = () => {};
  let resolveProof: (value: ReturnType<typeof proof>) => void = () => {};
  vi.mocked(apiClient.get)
    .mockReset()
    .mockReturnValueOnce(
      new Promise<never>((_resolve, refuse) => {
        reject = refuse;
      }),
    )
    .mockReturnValueOnce(
      new Promise<ReturnType<typeof proof>>((resolve) => {
        resolveProof = resolve;
      }),
    );
  renderGuard();
  act(() => {
    adoptSession(proof("B"), "confirmed-B-token");
  });
  expect(screen.getByText("the dashboard")).toBeInTheDocument();
  await act(async () => {
    reject(new SessionChangedError());
  });
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
  await act(async () => {
    resolveProof(proof("B"));
  });
  expect(await screen.findByText("the dashboard")).toBeInTheDocument();
  expect(useAuthStore.getState().user?.id).toBe("B");
  expect(replace).not.toHaveBeenCalled();
});

it("does not adopt a late recheck after the guard unmounts", async () => {
  let resolveProof: (value: ReturnType<typeof proof>) => void = () => {};
  const pending = new Promise<ReturnType<typeof proof>>((resolve) => {
    resolveProof = resolve;
  });
  vi.mocked(apiClient.get)
    .mockReset()
    .mockRejectedValueOnce(new SessionChangedError())
    .mockReturnValueOnce(pending);
  const view = renderGuard();
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  view.unmount();
  await act(async () => {
    resolveProof(proof("B"));
    await pending;
  });
  expect(adoptSession).not.toHaveBeenCalled();
  expect(replace).not.toHaveBeenCalled();
});

it.each([false, true])(
  "keeps an actual 401 on the sign-in flow, including after cancellation recheck=%s",
  async (recheck) => {
    vi.mocked(apiClient.get).mockReset();
    if (recheck) vi.mocked(apiClient.get).mockRejectedValueOnce(new SessionChangedError());
    vi.mocked(apiClient.get).mockRejectedValueOnce(new ApiError(401, "Expired"));
    renderGuard();
    await waitFor(() => expect(replace).toHaveBeenCalled());
    expect(apiClient.get).toHaveBeenCalledTimes(recheck ? 2 : 1);
    expect(adoptSession).not.toHaveBeenCalled();
    expect(screen.queryByText("the dashboard")).not.toBeInTheDocument();
  },
);

describe("the dashboard guard, for an address that must be confirmed", () => {
  const refusal = () =>
    new ApiError(403, "Confirm your email address", { code: "EMAIL_CONFIRMATION_REQUIRED" });

  it("sends the person to sign in with the reason and where they were", async () => {
    window.history.replaceState(null, "", "/agents/a-1");
    vi.mocked(apiClient.get).mockRejectedValue(refusal());

    renderGuard();

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(
        `${ROUTES.LOGIN}?returnTo=${encodeURIComponent("/agents/a-1")}&reason=email-confirmation`,
      ),
    );
  });

  it("gives only the reason when the person is already on the sign-in page", async () => {
    window.history.replaceState(null, "", "/login");
    vi.mocked(apiClient.get).mockRejectedValue(refusal());

    renderGuard();

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(`${ROUTES.LOGIN}?reason=email-confirmation`),
    );
  });
});
