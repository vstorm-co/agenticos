import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiClient } from "./api-client";
import { useOrgStore, useStepUpStore } from "@/stores";

/**
 * A sensitive action refused for want of a recent sign-in is asked again once
 * the person confirms it is them - every caller gets that without knowing.
 */
const STEP_UP = {
  error: { code: "STEP_UP_REQUIRED", message: "Confirm it's you", details: { method: "password" } },
};

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  useOrgStore.setState({ activeOrgId: null });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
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
