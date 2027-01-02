import { webcrypto } from "node:crypto";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { IDBFactory } from "fake-indexeddb";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import messages from "../../messages/en.json";
import { useAgentPresence } from "@/hooks/use-agent-presence";
import { useConsoleExperience } from "@/hooks/use-console-experience";
import { useAiProcessing } from "@/hooks/use-moderation";
import { useConversationAccess, useSharedConversations } from "@/hooks/use-conversation-shares";
import { useNotificationInbox } from "@/hooks/use-notifications";
import { useOrganizationList } from "@/hooks/use-organizations";
import { usePendingApprovals } from "@/hooks/use-pending-approvals";
import { useProjectOfConversation, useProjects } from "@/hooks/use-projects";
import { useRooms } from "@/hooks/use-rooms";
import { useSuggestions } from "@/hooks/use-suggestions";
import { useWaitingChatQuestions } from "@/hooks/use-waiting-chat-questions";
import { useWaitingWorkflowQuestions } from "@/hooks/use-waiting-workflow-questions";
import { DEFAULT_CHAT_HOME } from "@/lib/console-experience-api";
import { wipeDeviceCache, type OfflineRecords } from "@/lib/offline/device-cache";
import { SealedStore } from "@/lib/offline/sealed-store";
import { useAuthStore, useOrgStore } from "@/stores";
import { permissionsOf } from "@/test-utils/role-catalog";
import type { User } from "@/types";

const row = { id: "kept", read_at: null };
const page = { items: [row], total: 1, next_cursor: null };
let server: ReturnType<typeof vi.fn<typeof fetch>>;

beforeEach(async () => {
  vi.stubGlobal("indexedDB", new IDBFactory());
  vi.stubGlobal("crypto", webcrypto);
  vi.stubGlobal("__AGENTICOS_SHELL__", {
    platform: "ios",
    version: "0.1.0",
    window: "main",
    vibrancy: false,
  });
  wipeDeviceCache();
  useAuthStore.setState({ user: { id: "reader" } as User, isAuthenticated: true });
  const store = await SealedStore.open<Record<keyof OfflineRecords, unknown>>("reader");
  await store.put("permissions", permissionsOf("owner"));
  await store.put("organizations", page);
  await store.put("inbox:suggestions", [row]);
  await store.put("access:kept", row as never);
  await store.put("experience", { reminders: {}, effective: DEFAULT_CHAT_HOME } as never);
  await store.put("ai-processing", { consented_at: "2026-12-01T00:00:00Z", providers: [] });
  for (const name of [
    "inbox:approvals",
    "inbox:steps",
    "inbox:questions",
    "inbox:workflow-questions",
    "inbox:notifications:waiting",
    "list:shared",
  ] as const) {
    await store.put(name, page);
  }
  await store.put("rooms", [row] as never);
  await store.put("projects:100", page);
  await store.put("presence", page);
  store.close();
  useOrgStore.setState({ activeOrgId: "org" });
  server = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", server);
});

afterEach(() => {
  wipeDeviceCache();
  useAuthStore.setState({ user: null, isAuthenticated: false });
  useOrgStore.setState({ activeOrgId: null });
  vi.unstubAllGlobals();
});

it.each([
  ["while the server has not answered", () => new Promise<Response>(() => {})],
  ["when the server is down behind its gateway", async () => new Response(null, { status: 502 })],
  ["without a network", () => Promise.reject(new TypeError("Failed to fetch"))],
])("draws the kept Inbox %s", async (_when, answer) => {
  server.mockImplementation(answer);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </NextIntlClientProvider>
  );
  const { result, unmount } = renderHook(
    () => ({
      organizations: useOrganizationList().data,
      pending: usePendingApprovals(),
      questions: useWaitingChatQuestions().items,
      workflowQuestions: useWaitingWorkflowQuestions().items,
      suggestions: useSuggestions().suggestions,
      waiting: useNotificationInbox(true, "waiting").notifications,
      shared: useSharedConversations(true).items,
      rooms: useRooms().rooms,
      projects: useProjects({ limit: 100 }).projects,
      agents: useAgentPresence().data?.items,
      // Asked for by two hooks, whichever comes first.
      project: useProjectOfConversation("kept").data,
      access: useConversationAccess("kept", true),
      shell: { experience: useConsoleExperience().data, agreed: useAiProcessing(true).data },
    }),
    { wrapper },
  );
  await waitFor(() => {
    const { pending, project, access, shell, ...rest } = result.current;
    for (const drawn of [pending.tools, pending.steps, ...Object.values(rest)]) {
      expect(drawn).toEqual([row]);
    }
    expect(project).toBeNull();
    expect(access).toMatchObject({ known: true, conversation: row });
    expect(shell.experience?.effective).toEqual(DEFAULT_CHAT_HOME);
    expect(shell.agreed?.consented_at).toBe("2026-12-01T00:00:00Z");
  });
  unmount();
  client.clear();
});

it("keeps an agent at work as one at rest, since a copy cannot know", async () => {
  const working = {
    agent_id: "a1",
    name: "Legal",
    slug: "legal",
    has_avatar: false,
    avatar_color: null,
    pinned: false,
    state: "working",
    runs: [],
  };
  server.mockImplementation(async () => Response.json({ items: [working], total: 1 }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { result, unmount } = renderHook(() => useAgentPresence(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  await waitFor(() => expect(result.current.data?.items[0]?.state).toBe("working"));

  server.mockImplementation(() => Promise.reject(new TypeError("Failed to fetch")));
  await waitFor(async () => {
    await result.current.refetch();
    expect(result.current.data?.items[0]).toMatchObject({ name: "Legal", state: "idle" });
  });
  unmount();
  client.clear();
});
