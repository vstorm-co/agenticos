import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, expect, it, vi } from "vitest";

import type { Agent } from "@/types/agents";
import en from "../../../messages/en.json";
import { useReloadConversation } from "./use-reload-conversation";

const get = vi.hoisted(() => vi.fn());
const push = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get },
}));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("sonner", () => ({ toast }));

const agent = { id: "a1", name: "SEO", can_edit: true, can_view_configuration: true } as Agent;
const published = { instructions: "Hi", mcp_servers: ["search"] };

function reload(target: Agent | undefined) {
  const onReload = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en}>
        {children}
      </NextIntlClientProvider>
    </QueryClientProvider>
  );
  const { result } = renderHook(() => useReloadConversation(target, onReload), { wrapper });
  return { onReload, done: result.current() };
}
const serve = (draft: unknown, current: string | null = "v1") =>
  get.mockImplementation(async (path: string) =>
    path.endsWith("/versions/v1")
      ? { spec: published }
      : { current_version_id: current, draft_spec: draft },
  );

beforeEach(() => vi.resetAllMocks());

it("tells an editor the new server waits for a publish, and opens the agent", async () => {
  serve({ ...published, mcp_servers: ["search", "odoo"] });
  const { onReload, done } = reload(agent);
  await done;
  expect(onReload).toHaveBeenCalledTimes(1);
  expect(toast.success).not.toHaveBeenCalled();
  const [title, options] = toast.warning.mock.calls[0]!;
  expect(title).toBe(en.chat.reload.unpublished);
  options.action.onClick();
  expect(push).toHaveBeenCalledWith("/agents/a1");
});

it("confirms when what is published is all there is, whatever its key order", async () => {
  serve({ mcp_servers: ["search"], instructions: "Hi" });
  await reload(agent).done;
  expect(toast.success).toHaveBeenCalledTimes(1);
  expect(toast.warning).not.toHaveBeenCalled();
});

it("compares nothing for an agent that was never published", async () => {
  serve(published, null);
  await reload(agent).done;
  expect(toast.success).toHaveBeenCalledTimes(1);
});

it("does not read the configuration of an agent the person may only use", async () => {
  await reload({ ...agent, can_edit: false }).done;
  expect(get).not.toHaveBeenCalled();
  expect(toast.success).toHaveBeenCalledTimes(1);
});

it("still reloads when the check fails, and says it failed", async () => {
  get.mockRejectedValue(new Error("offline"));
  const { onReload, done } = reload(agent);
  await done;
  expect(onReload).toHaveBeenCalledTimes(1);
  expect(toast.error).toHaveBeenCalledTimes(1);
});
