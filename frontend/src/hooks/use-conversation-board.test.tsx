import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { Conversation } from "@/types";
import { useSetWorkStatus, type BoardColumnData } from "./use-conversation-board";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), patch: vi.fn() } }));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));

const chat = (id: string) => ({ id, work_status: null }) as Conversation;

it("moves a chat between the columns that were read, and back to none, past one that was not", async () => {
  const client = new QueryClient();
  const key = (column: "none" | "todo" | "done") => qk.conversations.boardColumn(column, "org-1");
  const read = (column: "none" | "todo") => client.getQueryData<BoardColumnData>(key(column))!;
  client.setQueryData(key("none"), { items: [chat("a"), chat("b")], total: 2 });
  client.setQueryData(key("todo"), { items: [], total: 0 });
  // A column still on its way: in the cache with nothing in it.
  void client.prefetchQuery({ queryKey: key("done"), queryFn: () => new Promise(() => {}) });
  vi.mocked(apiClient.patch).mockResolvedValue(chat("a"));
  const { result } = renderHook(() => useSetWorkStatus(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });

  await act(() => result.current.mutateAsync({ id: "a", status: "todo" }));
  expect(read("none")).toMatchObject({ items: [{ id: "b" }], total: 1 });
  expect(read("todo")).toMatchObject({ items: [{ id: "a", work_status: "todo" }], total: 1 });
  expect(client.getQueryData(key("done"))).toBeUndefined();

  await act(() => result.current.mutateAsync({ id: "a", status: null }));
  expect(read("none").items.map((item) => item.id)).toEqual(["a", "b"]);
  expect(read("todo")).toEqual({ items: [], total: 0 });
});
