import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { useAgenda } from "./use-agenda";

const { get, tenant } = vi.hoisted(() => ({
  get: vi.fn(),
  tenant: { id: "org-1" as string | null },
}));
vi.mock("@/lib/api-client", () => ({ apiClient: { get } }));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => tenant.id }));

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
);

beforeEach(() => {
  get.mockReset().mockResolvedValue({ tasks: { items: [] }, runs: { items: [] } });
  tenant.id = "org-1";
});

it("reads seven days from the start of the reader's own day", async () => {
  const now = new Date(2026, 11, 29, 15, 40);
  const { result } = renderHook(() => useAgenda(now, true), { wrapper });
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  const [path, options] = get.mock.calls[0]!;
  expect(path).toBe("/me/agenda");
  const from = new Date(2026, 11, 29);
  expect(options.params.from).toBe(from.toISOString());
  expect(new Date(options.params.to).getTime() - from.getTime()).toBe(7 * 86_400_000);
});

it("asks nothing before the clock, the organization and the permission are known", () => {
  renderHook(() => useAgenda(null, true), { wrapper });
  renderHook(() => useAgenda(new Date(), false), { wrapper });
  tenant.id = null;
  renderHook(() => useAgenda(new Date(), true), { wrapper });
  expect(get).not.toHaveBeenCalled();
});
