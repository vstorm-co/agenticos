import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "./api-client";
import { SessionChangedError } from "./api-error";
import { withAuthLock } from "./auth-lock";
import {
  resetSessionState,
  resetTenantState,
  useAuthStore,
  useOrgStore,
  useStepUpStore,
} from "@/stores";

/**
 * A sensitive action refused for want of a recent sign-in is asked again once
 * the person confirms it is them - every caller gets that without knowing.
 */
const STEP_UP = {
  error: { code: "STEP_UP_REQUIRED", message: "Confirm it's you", details: { method: "password" } },
};

const askForStepUp = useStepUpStore.getState().ask;
const PERSON_A = { id: "person-a", email: "a@example.test", is_active: true, created_at: "" };
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  localStorage.clear();
  useAuthStore.getState().logout();
  useStepUpStore.setState({ ask: askForStepUp });
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  useOrgStore.setState({ activeOrgId: "organization-a" });
  useAuthStore.setState({ sessionOwnerId: "person-a" });
  useAuthStore.getState().setUser(PERSON_A);
});

afterEach(() => {
  vi.restoreAllMocks();
  useStepUpStore.getState().settle(false);
  vi.unstubAllGlobals();
});

describe("a request refused until the person confirms it is them", () => {
  it("is sent once more after they confirm", async () => {
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: "k1" }), { status: 201 }));
    const ask = vi.spyOn(useStepUpStore.getState(), "ask").mockResolvedValue(true);

    const created = await apiClient.post<{ id: string }>("/api-keys", { name: "ci" });

    expect(created).toEqual({ id: "k1" });
    expect(ask).toHaveBeenCalledWith("password");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it.each(["account", "organization"] as const)(
    "does not ask the new %s context to confirm an old action's late refusal",
    async (change) => {
      let answer!: (response: Response) => void;
      fetchMock.mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            answer = resolve;
          }),
      );
      const ask = vi.spyOn(useStepUpStore.getState(), "ask").mockResolvedValue(true);
      const outcome = apiClient
        .post("/api-keys", { name: "old-context-key" })
        .catch((error: unknown) => error);

      if (change === "account") useAuthStore.setState({ sessionOwnerId: "person-b" });
      else useOrgStore.setState({ activeOrgId: "organization-b" });
      answer(new Response(JSON.stringify(STEP_UP), { status: 403 }));

      if (change === "account") await expect(outcome).resolves.toBeInstanceOf(SessionChangedError);
      else await expect(outcome).resolves.toMatchObject({ code: "STEP_UP_REQUIRED", status: 403 });
      expect(ask).not.toHaveBeenCalled();
      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each(["same-account-session", "organization-roundtrip"] as const)(
    "does not reopen an old action after a %s returns to the same identity and tenant",
    async (change) => {
      let answer!: (response: Response) => void;
      fetchMock
        .mockImplementationOnce(
          () =>
            new Promise<Response>((resolve) => {
              answer = resolve;
            }),
        )
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ id: "unexpected-key" }), { status: 201 }),
        );
      const ask = vi.spyOn(useStepUpStore.getState(), "ask").mockResolvedValue(true);
      const outcome = apiClient
        .post("/api-keys", { name: "old-context-key" })
        .catch((error: unknown) => error);

      if (change === "same-account-session") {
        useAuthStore.getState().logout();
        resetSessionState();
        useAuthStore.setState({ sessionOwnerId: "person-a" });
        useAuthStore.getState().setUser(PERSON_A);
        useOrgStore.setState({ activeOrgId: "organization-a" });
      } else {
        useOrgStore.setState({ activeOrgId: "organization-b" });
        resetTenantState();
        useOrgStore.setState({ activeOrgId: "organization-a" });
        resetTenantState();
      }
      answer(new Response(JSON.stringify(STEP_UP), { status: 403 }));

      if (change === "same-account-session")
        await expect(outcome).resolves.toBeInstanceOf(SessionChangedError);
      else await expect(outcome).resolves.toMatchObject({ code: "STEP_UP_REQUIRED", status: 403 });
      expect(ask).not.toHaveBeenCalled();
      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each(["account", "sign-out", "organization"] as const)(
    "does not replay a sensitive action after the %s context changes",
    async (change) => {
      fetchMock
        .mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }))
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ id: "unexpected-key" }), { status: 201 }),
        );
      vi.spyOn(useStepUpStore.getState(), "ask").mockImplementation(async () => {
        if (change === "account") useAuthStore.setState({ sessionOwnerId: "person-b" });
        else if (change === "sign-out") useAuthStore.getState().logout();
        else useOrgStore.setState({ activeOrgId: "organization-b" });
        return true;
      });

      const request = apiClient.post("/api-keys", { name: "person-a-key" });
      if (change === "organization")
        await expect(request).rejects.toMatchObject({ code: "STEP_UP_REQUIRED", status: 403 });
      else await expect(request).rejects.toBeInstanceOf(SessionChangedError);

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each(["session-reset", "logout"] as const)(
    "cancels the old action after %s even when the same account and organization return",
    async (change) => {
      fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }));
      const refused = apiClient.post("/api-keys", { name: "old-session-key" });
      const outcome = refused.catch((error: unknown) => error);
      await vi.waitFor(() => expect(useStepUpStore.getState().method).toBe("password"));

      if (change === "session-reset") resetSessionState();
      else useAuthStore.getState().logout();
      useAuthStore.setState({ sessionOwnerId: "person-a" });
      useAuthStore.getState().setUser(PERSON_A);
      useOrgStore.setState({ activeOrgId: "organization-a" });

      if (change === "logout") await expect(outcome).resolves.toBeInstanceOf(SessionChangedError);
      else await expect(outcome).resolves.toMatchObject({ code: "STEP_UP_REQUIRED" });
      expect(useStepUpStore.getState().method).toBeNull();
      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("keeps its refusal when they decline", async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }));
    vi.spyOn(useStepUpStore.getState(), "ask").mockResolvedValue(false);

    const refused = apiClient.post("/api-keys", { name: "ci" });

    await expect(refused).rejects.toBeInstanceOf(ApiError);
    await expect(refused).rejects.toMatchObject({ code: "STEP_UP_REQUIRED", status: 403 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("asks nothing for any other refusal", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { code: "AUTHORIZATION_ERROR", message: "No" } }), {
        status: 403,
      }),
    );
    const ask = vi.spyOn(useStepUpStore.getState(), "ask");

    await expect(apiClient.post("/api-keys", {})).rejects.toMatchObject({ status: 403 });

    expect(ask).not.toHaveBeenCalled();
  });

  it("does not ask the next account after reading a late step-up response body", async () => {
    let release!: (body: unknown) => void;
    const body = new Promise<unknown>((resolve) => {
      release = resolve;
    });
    const response = new Response(JSON.stringify(STEP_UP), { status: 403 });
    const clone = response.clone();
    const read = vi.spyOn(clone, "json").mockReturnValue(body);
    vi.spyOn(response, "clone").mockReturnValue(clone);
    fetchMock.mockResolvedValueOnce(response);
    const ask = vi.spyOn(useStepUpStore.getState(), "ask").mockResolvedValue(true);
    const outcome = apiClient.post("/api-keys", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(read).toHaveBeenCalled());

    useAuthStore.getState().setSessionOwnerId("person-b");
    useAuthStore.getState().setUser({ ...PERSON_A, id: "person-b" });
    release(STEP_UP);

    expect(await outcome).toBeInstanceOf(SessionChangedError);
    expect(ask).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("cancels an open prompt when an untrusted local session view is dropped", async () => {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }));
    const outcome = apiClient.post("/api-keys", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(useStepUpStore.getState().method).toBe("password"));

    useAuthStore.getState().dropLocalSessionView();
    expect(useStepUpStore.getState().method).toBeNull();
    useAuthStore.getState().setSessionOwnerId("person-b");
    useAuthStore.getState().setUser({ ...PERSON_A, id: "person-b" });

    expect(await outcome).toBeInstanceOf(SessionChangedError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().user?.id).toBe("person-b");
  });

  it("does not replay a confirmed action behind an admitted session writer", async () => {
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ user: { ...PERSON_A, id: "person-b" } })),
      );
    const outcome = apiClient.post("/api-keys", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(useStepUpStore.getState().method).toBe("password"));
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    let holding = false;
    const blocker = withAuthLock(async () => {
      holding = true;
      await gate;
    });
    await vi.waitFor(() => expect(holding).toBe(true));
    const login = apiClient.post("/auth/login", { email: "b@example.test", password: "synthetic" });
    useStepUpStore.getState().settle(true);
    try {
      release();
      await blocker;
      await login;

      expect(await outcome).toBeInstanceOf(SessionChangedError);
      expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
        "/api/api-keys",
        "/api/auth/login",
      ]);
      expect(useAuthStore.getState().user?.id).toBe("person-a");
    } finally {
      release();
      await Promise.allSettled([blocker, login, outcome]);
    }
  });

  it("closes the old prompt at login admission before the next account is adopted", async () => {
    let release!: () => void;
    const bodyGate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const loginResponse = new Response(JSON.stringify({ user: { ...PERSON_A, id: "person-b" } }));
    const loginBody = await loginResponse.text();
    const readingLogin = vi.spyOn(loginResponse, "text").mockImplementation(async () => {
      await bodyGate;
      return loginBody;
    });
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }))
      .mockResolvedValueOnce(loginResponse);
    const outcome = apiClient.post("/api-keys", {}).catch((error: unknown) => error);
    await vi.waitFor(() => expect(useStepUpStore.getState().method).toBe("password"));
    const login = apiClient.post("/auth/login", { email: "b@example.test", password: "synthetic" });
    try {
      await vi.waitFor(() => expect(readingLogin).toHaveBeenCalled());

      expect(useStepUpStore.getState().method).toBeNull();
      expect(await outcome).toBeInstanceOf(SessionChangedError);
      expect(useAuthStore.getState().user?.id).toBe("person-a");
      expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
        "/api/api-keys",
        "/api/auth/login",
      ]);
    } finally {
      release();
      await Promise.allSettled([login, outcome]);
    }
  });

  it.each(["owner", "session-id", "token-subject", "impersonation-ended"] as const)(
    "cancels the old prompt when its %s changes",
    async (change) => {
      const token = (sid: string, sub: string) =>
        `header.${btoa(JSON.stringify({ sid, sub }))}.signature`;
      useAuthStore.getState().setAccessToken(token("session-a", "person-a"));
      fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }));
      const outcome = apiClient.post("/api-keys", {}).catch((error: unknown) => error);
      await vi.waitFor(() => expect(useStepUpStore.getState().method).toBe("password"));

      if (change === "owner") useAuthStore.getState().setSessionOwnerId("person-b");
      else if (change === "session-id")
        useAuthStore.getState().setAccessToken(token("session-b", "person-a"));
      else if (change === "token-subject")
        useAuthStore.getState().setAccessToken(token("session-a", "person-b"));
      else useAuthStore.getState().setImpersonationRevoked(true);

      expect(useStepUpStore.getState().method).toBeNull();
      expect(await outcome).toBeInstanceOf(SessionChangedError);
      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("keeps an open prompt across same-session profile and token refreshes", async () => {
    const token = `header.${btoa(JSON.stringify({ sid: "session-a", sub: "person-a" }))}.signature`;
    useAuthStore.getState().setAccessToken(token);
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: "key" }), { status: 201 }));
    const outcome = apiClient.post("/api-keys", {});
    await vi.waitFor(() => expect(useStepUpStore.getState().method).toBe("password"));
    const cancellationGeneration = useStepUpStore.getState().cancellationGeneration;

    useAuthStore.getState().setUser({ ...PERSON_A, full_name: "Updated profile" });
    useAuthStore.getState().setSessionOwnerId("person-a");
    useAuthStore.getState().setAccessToken(token);
    useAuthStore.getState().setImpersonationRevoked(false);

    expect(useStepUpStore.getState().cancellationGeneration).toBe(cancellationGeneration);
    expect(useStepUpStore.getState().method).toBe("password");
    useStepUpStore.getState().settle(true);
    await expect(outcome).resolves.toEqual({ id: "key" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("keeps an ordinary empty session refusal idempotent for pending confirmations", () => {
    useAuthStore.getState().logout();
    const cancellationGeneration = useStepUpStore.getState().cancellationGeneration;
    const sessionGeneration = useAuthStore.getState().sessionGeneration;

    useAuthStore.getState().setUser(null);
    useAuthStore.getState().setUser(null);

    expect(useStepUpStore.getState().cancellationGeneration).toBe(cancellationGeneration);
    expect(useAuthStore.getState().sessionGeneration).toBe(sessionGeneration);
  });

  it("can confirm a new session-writing request after its own admission", async () => {
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify(STEP_UP), { status: 403 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true })));
    const ask = vi.spyOn(useStepUpStore.getState(), "ask").mockResolvedValue(true);

    await expect(apiClient.post("/auth/password/change", {})).resolves.toEqual({ ok: true });

    expect(ask).toHaveBeenCalledWith("password");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
