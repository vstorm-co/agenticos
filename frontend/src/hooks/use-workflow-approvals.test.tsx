import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { useRunWorkflowApprovals } from "./use-workflow-approvals";

const listRun = vi.hoisted(() => vi.fn());
vi.mock("@/lib/workflows/approvals-api", () => ({ listRunWorkflowApprovals: listRun }));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return createElement(QueryClientProvider, { client }, children);
}

beforeEach(() => {
  listRun.mockReset().mockResolvedValue({ items: [{ id: "a1" }], total: 1 });
});

it("lists what one run's steps wait on", async () => {
  const { result } = renderHook(() => useRunWorkflowApprovals("wr1"), { wrapper });

  await waitFor(() => expect(result.current.approvals).toEqual([{ id: "a1" }]));
  expect(listRun).toHaveBeenCalledWith("wr1");
});

it("reads nothing while no step waits on a person", () => {
  const { result } = renderHook(() => useRunWorkflowApprovals("wr1", { enabled: false }), {
    wrapper,
  });

  expect(result.current.approvals).toEqual([]);
  expect(listRun).not.toHaveBeenCalled();
});
