import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "./api-client";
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
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  useStepUpStore.setState({ ask: askForStepUp });
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  useOrgStore.setState({ activeOrgId: "organization-a" });
  useAuthStore.setState({ sessionOwnerId: "person-a" });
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

      await expect(outcome).resolves.toMatchObject({ code: "STEP_UP_REQUIRED", status: 403 });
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
        useOrgStore.setState({ activeOrgId: "organization-a" });
      } else {
        useOrgStore.setState({ activeOrgId: "organization-b" });
        resetTenantState();
        useOrgStore.setState({ activeOrgId: "organization-a" });
        resetTenantState();
      }
      answer(new Response(JSON.stringify(STEP_UP), { status: 403 }));

      await expect(outcome).resolves.toMatchObject({ code: "STEP_UP_REQUIRED", status: 403 });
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

      await expect(apiClient.post("/api-keys", { name: "person-a-key" })).rejects.toMatchObject({
        code: "STEP_UP_REQUIRED",
        status: 403,
      });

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
      useOrgStore.setState({ activeOrgId: "organization-a" });

      await expect(outcome).resolves.toMatchObject({ code: "STEP_UP_REQUIRED" });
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
});
