import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { User } from "@/types";

/**
 * Two tabs of one browser: they share the cookies and `localStorage`, and each has its
 * own modules. A tab hears of a value another one stored only when the value changed.
 */

const server = vi.hoisted(() => ({ cookie: null as string | null, reads: 0 }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiClient: {
      get: async () => {
        server.reads += 1;
        const account = server.cookie;
        await new Promise((answer) => setTimeout(answer, 20));
        if (account === null) throw new actual.ApiError(401, "Not authenticated");
        return { ...user(account), mfa_verified: true, access_token: `token-${account}` };
      },
      post: async (path: string) => {
        if (path !== "/auth/login") {
          server.cookie = null;
          return {};
        }
        server.cookie = "u-1";
        return { user: user("u-1"), access_token: "token-u-1" };
      },
    },
  };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function user(id: string) {
  return { id, email: `${id}@example.com`, is_active: true } as User;
}

const stored = new Map<string, string>();
const tabs: { hears: (event: StorageEvent) => void }[] = [];

async function openTab() {
  const listeners: ((event: StorageEvent) => void)[] = [];
  const tab = { hears: (event: StorageEvent) => listeners.forEach((listen) => listen(event)) };
  tabs.push(tab);
  vi.stubGlobal("localStorage", {
    getItem: (name: string) => stored.get(name) ?? null,
    setItem: (name: string, newValue: string) => {
      const oldValue = stored.get(name) ?? null;
      if (oldValue === newValue) return;
      stored.set(name, newValue);
      for (const other of tabs)
        if (other !== tab)
          setTimeout(() =>
            other.hears(new StorageEvent("storage", { key: name, oldValue, newValue })),
          );
    },
    removeItem: (name: string) => stored.delete(name),
  });
  vi.resetModules();
  const { useAuth } = await import("./use-auth");
  const { useAuthStore } = await import("@/stores");

  const listen = window.addEventListener.bind(window);
  const added = vi
    .spyOn(window, "addEventListener")
    .mockImplementation(
      (type: string, listener: EventListenerOrEventListenerObject, options?: unknown) => {
        if (type === "storage") listeners.push(listener as (event: StorageEvent) => void);
        else listen(type, listener, options as AddEventListenerOptions);
      },
    );
  const client = new QueryClient();
  const { result } = renderHook(() => useAuth(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  added.mockRestore();
  return { auth: result, signedInAs: () => useAuthStore.getState().user?.id ?? null };
}

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  stored.clear();
  tabs.length = 0;
  server.cookie = null;
  server.reads = 0;
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("signs a tab left on the sign-in page in with the other one, and then both are quiet", async () => {
  const left = await openTab();
  const other = await openTab();
  await pass(100);
  expect(left.signedInAs()).toBeNull();

  await act(() => other.auth.current.login({ email: "u-1@example.com", password: "test" }));
  await pass(200);
  expect(left.signedInAs()).toBe("u-1");
  expect(other.signedInAs()).toBe("u-1");

  const settled = server.reads;
  await pass(5_000);
  expect(server.reads).toBe(settled);
});

it("signs in a tab opened with a session beside one that had none", async () => {
  const left = await openTab();
  await pass(100);
  server.cookie = "u-1";
  const opened = await openTab();
  await pass(200);

  expect(opened.signedInAs()).toBe("u-1");
  expect(left.signedInAs()).toBe("u-1");
  const settled = server.reads;
  await pass(5_000);
  expect(server.reads).toBe(settled);
});

it("signs the other tab out with the one that leaves", async () => {
  server.cookie = "u-1";
  const leaving = await openTab();
  const other = await openTab();
  await pass(200);
  expect(other.signedInAs()).toBe("u-1");

  await act(() => leaving.auth.current.logout());
  await pass(200);
  expect(other.signedInAs()).toBeNull();
  const settled = server.reads;
  await pass(5_000);
  expect(server.reads).toBe(settled);
});

it("hands both tabs over when one of them signs in as somebody else", async () => {
  server.cookie = "u-2";
  const other = await openTab();
  const signingIn = await openTab();
  await pass(200);
  expect(other.signedInAs()).toBe("u-2");

  await act(() => signingIn.auth.current.login({ email: "u-1@example.com", password: "test" }));
  await pass(200);
  expect([other.signedInAs(), signingIn.signedInAs()]).toEqual(["u-1", "u-1"]);
  const settled = server.reads;
  await pass(5_000);
  expect(server.reads).toBe(settled);
});
