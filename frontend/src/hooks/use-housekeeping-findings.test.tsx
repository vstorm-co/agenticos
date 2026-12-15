import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { useHousekeepingItem, usePrefetchHousekeepingItems } from "./use-housekeeping-findings";
import * as api from "@/lib/housekeeping-api";
import type { HousekeepingItem } from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

const scope = vi.hoisted(() => ({ tenant: "org" as string | null }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => scope.tenant }));
vi.mock("@/lib/housekeeping-api", async (original) => ({
  ...(await original<typeof import("@/lib/housekeeping-api")>()),
  getHousekeepingItem: vi.fn(),
}));

const fetched = (resourceType: string, resourceId: string) =>
  ({ resource_type: resourceType, resource_id: resourceId }) as HousekeepingItem;

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function wrap(queries: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queries}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  scope.tenant = "org";
  vi.mocked(api.getHousekeepingItem).mockImplementation(async (resourceType, resourceId) =>
    fetched(resourceType, resourceId),
  );
});

it("reads one resource for the panel", async () => {
  const { result } = renderHook(() => useHousekeepingItem("agent", "a1"), {
    wrapper: wrap(client()),
  });

  await waitFor(() => expect(result.current.data).toEqual(fetched("agent", "a1")));
  expect(api.getHousekeepingItem).toHaveBeenCalledWith("agent", "a1");
});

it.each([
  ["no resource is open", "org", null, null],
  ["no organization is active", null, "agent", "a1"],
] as const)("reads nothing when %s", async (_, tenant, resourceType, resourceId) => {
  scope.tenant = tenant;
  const { result } = renderHook(() => useHousekeepingItem(resourceType, resourceId), {
    wrapper: wrap(client()),
  });

  expect(result.current.fetchStatus).toBe("idle");
  expect(api.getHousekeepingItem).not.toHaveBeenCalled();
});

it("holds the resource on screen while the next one loads", async () => {
  let finish: (item: HousekeepingItem) => void = () => undefined;
  const { result, rerender } = renderHook(
    ({ id }: { id: string }) => useHousekeepingItem("agent", id),
    { wrapper: wrap(client()), initialProps: { id: "a1" } },
  );
  await waitFor(() => expect(result.current.data?.resource_id).toBe("a1"));
  vi.mocked(api.getHousekeepingItem).mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );

  rerender({ id: "a2" });

  expect(result.current.data?.resource_id).toBe("a1");
  expect(result.current.isPlaceholderData).toBe(true);
  finish(fetched("agent", "a2"));
  await waitFor(() => expect(result.current.data?.resource_id).toBe("a2"));
});

it("warms each neighbour under the key the panel reads", async () => {
  const queries = client();
  renderHook(() => usePrefetchHousekeepingItems(["routine:r1", null, "agent:a2"]), {
    wrapper: wrap(queries),
  });

  await waitFor(() =>
    expect(queries.getQueryData(qk.housekeeping.item("org", "agent", "a2"))).toEqual(
      fetched("agent", "a2"),
    ),
  );
  expect(queries.getQueryData(qk.housekeeping.item("org", "routine", "r1"))).toEqual(
    fetched("routine", "r1"),
  );
  expect(api.getHousekeepingItem).toHaveBeenCalledTimes(2);
});

it.each([
  ["there is no neighbour", "org", [null, null]],
  ["no organization is active", null, ["agent:a2"]],
] as const)("warms nothing when %s", (_, tenant, refs) => {
  scope.tenant = tenant;
  renderHook(() => usePrefetchHousekeepingItems(refs), { wrapper: wrap(client()) });

  expect(api.getHousekeepingItem).not.toHaveBeenCalled();
});

it("does not warm the neighbours again for the same list", async () => {
  const queries = client();
  const { rerender } = renderHook(
    ({ refs }: { refs: readonly (string | null)[] }) => usePrefetchHousekeepingItems(refs),
    { wrapper: wrap(queries), initialProps: { refs: ["agent:a2"] } },
  );
  await waitFor(() => expect(api.getHousekeepingItem).toHaveBeenCalledTimes(1));

  rerender({ refs: ["agent:a2"] });

  expect(api.getHousekeepingItem).toHaveBeenCalledTimes(1);
});
