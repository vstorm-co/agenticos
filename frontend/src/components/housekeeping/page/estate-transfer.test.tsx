import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { EstateItem, WindDownItem } from "@/lib/housekeeping-api";
import type { PermissionScope } from "@/types/permissions";
import { ownerTarget, useHandBack } from "./estate-transfer";

vi.mock("@/lib/api-client", () => ({ apiClient: { put: vi.fn() } }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const permissions = vi.hoisted(() => ({ scope: "all" as PermissionScope }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ scopeOf: () => permissions.scope }),
}));

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
}

const AGENT: EstateItem = {
  resource_type: "agent",
  resource_id: "a1",
  name: "Support",
  others_use: false,
  actions: ["archive", "transfer"],
};
const ROUTINE: EstateItem = { ...AGENT, resource_type: "routine", resource_id: "r1" };
const done = (item: EstateItem): WindDownItem => ({
  resource_type: item.resource_type,
  resource_id: item.resource_id,
  action: "transfer",
});

beforeEach(() => {
  vi.clearAllMocks();
  permissions.scope = "all";
});

describe("ownerTarget", () => {
  it("addresses each kind a review hands over by its own owner route", () => {
    expect(ownerTarget({ resource_type: "agent", resource_id: "a1" })).toEqual({
      kind: "agent",
      id: "a1",
    });
    expect(ownerTarget({ resource_type: "knowledge_base", resource_id: "b1" })).toEqual({
      kind: "collection",
      id: "b1",
    });
    expect(ownerTarget({ resource_type: "routine", resource_id: "r1", agent_id: "a1" })).toEqual({
      kind: "routine",
      agentId: "a1",
      id: "r1",
    });
  });

  it("has none for a routine without its agent, or a kind that never changes hands", () => {
    expect(ownerTarget({ resource_type: "routine", resource_id: "r1" })).toBeNull();
    expect(ownerTarget({ resource_type: "api_key", resource_id: "k1" })).toBeNull();
  });
});

describe("useHandBack", () => {
  it("offers back only what was handed over and what the reviewer may hand over", () => {
    const { result } = renderHook(() => useHandBack({ user_id: "u1" }), { wrapper });
    expect(result.current.targets([done(AGENT), done(ROUTINE)], [AGENT, ROUTINE])).toEqual([
      { kind: "agent", id: "a1" },
    ]);
    expect(result.current.targets([], [AGENT])).toEqual([]);

    permissions.scope = "own";
    const { result: limited } = renderHook(() => useHandBack({ user_id: "u1" }), { wrapper });
    expect(limited.current.targets([done(AGENT)], [AGENT])).toEqual([]);
  });

  it("hands an agent back before the routine that runs it", () => {
    const routine = { ...ROUTINE, agent_id: "a1" };
    const { result } = renderHook(() => useHandBack({ user_id: "u1" }), { wrapper });

    expect(result.current.targets([done(routine), done(AGENT)], [routine, AGENT])).toEqual([
      { kind: "agent", id: "a1" },
      { kind: "routine", agentId: "a1", id: "r1" },
    ]);
  });

  it("says why handing back failed, and claims nothing it did not hand back", async () => {
    vi.mocked(apiClient.put).mockRejectedValue(new Error("The member left."));
    const { result } = renderHook(() => useHandBack({ user_id: "u1" }), { wrapper });

    await act(() => result.current.run([{ kind: "agent", id: "a1" }]));

    expect(toast.error).toHaveBeenCalledWith("The member left.");
    expect(toast.success).not.toHaveBeenCalled();
  });
});
