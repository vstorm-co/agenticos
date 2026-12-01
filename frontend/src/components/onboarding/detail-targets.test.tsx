import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useDetailTargets } from "./detail-targets";
import {
  AGENT_BUILDER,
  ARTIFACT_DETAIL,
  KB_DETAIL,
  ORG_DIRECTORY,
  ORG_GROUPS,
  ORG_MEMBERS,
  ORG_ROLES,
  SETTINGS_DETAIL,
  SKILL_DETAIL,
  TABLE_DETAIL,
  WORKFLOW_LOGS_DETAIL,
  WORKFLOW_RUNS_DETAIL,
  WORKFLOW_RUN_DETAIL,
  WORKSPACE_DETAIL,
} from "@/lib/onboarding/tour";
import { PAGE_SIZE } from "@/components/ui";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";

// A list left unseeded would fetch for real in jsdom; an empty answer keeps the
// resolver's arithmetic (active-org fallback, empty-list skip) the only variable.
vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(async () => ({ items: [] })) },
}));

// The route the resolver reads before anything else; a test moves it to place the
// reader on one organization's pages while another is the active one.
const nav = vi.hoisted(() => ({ pathname: "/dashboard" }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.pathname }));

// Each list is seeded in the exact shape its owning page hook stores under the
// same key — `useAgents` caches the whole `AgentList`, `useKnowledgeBases` and
// `useOrganizationList` cache the `.items` array. `staleTime: Infinity` keeps the
// seeded data from being refetched, so the test reads only how the resolver
// interprets that cache, which is the thing that broke.
function wrapperWith(seed: (client: QueryClient) => void) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    seed(client);
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  // The resolver prefers the active organization; nulling it exercises the list
  // fallback, which is the path that has a shape to get wrong.
  useOrgStore.setState({ activeOrgId: null });
  nav.pathname = "/dashboard";
});

describe("useDetailTargets", () => {
  it("resolves each detail route from the cache shape its owning hook stores", () => {
    const wrapper = wrapperWith((client) => {
      // `AgentList` object — what `useAgents` caches.
      client.setQueryData(qk.agents.list(false), {
        items: [{ id: "agent-1", slug: "agenticos", can_view_configuration: true }],
        total: 1,
      });
      // Bare arrays — what `useKnowledgeBases` and `useOrganizationList` cache.
      // Reading these as `{ items }` (the bug) throws on `.items.find`.
      client.setQueryData(qk.kb.list(), [{ id: "kb-1", is_default: true }]);
      client.setQueryData(qk.organizations.list(), [{ id: "org-1", is_personal: true }]);
      // `SkillList` object, under the key the Skills list's first page reads.
      client.setQueryData(
        qk.skills.list({
          search: "",
          categories: [],
          sort: "name",
          skip: 0,
          limit: PAGE_SIZE,
          groupId: "",
        }),
        { items: [{ id: "skill-1" }], total: 1 },
      );
    });

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[AGENT_BUILDER]?.href).toBe("/agents/agent-1");
    expect(result.current[KB_DETAIL]?.href).toBe("/rag/kb-1");
    expect(result.current[SKILL_DETAIL]?.href).toBe("/skills/skill-1");
    expect(result.current[ORG_MEMBERS]?.href).toBe("/orgs/org-1/members");
    expect(result.current[ORG_ROLES]?.href).toBe("/orgs/org-1/roles");
    expect(result.current[ORG_GROUPS]?.href).toBe("/orgs/org-1/groups");
    expect(result.current[ORG_DIRECTORY]?.href).toBe("/orgs/org-1/directory");
    // The "?"-only sections need no fetch: settings resolves to its first page, a
    // workspace, a table, a workflow's runs and log and an artifact to nothing to
    // open, and none is ever pending.
    expect(result.current[SETTINGS_DETAIL]).toEqual({ pending: false, href: "/settings/profile" });
    expect(result.current[WORKSPACE_DETAIL]).toEqual({ pending: false, href: null });
    expect(result.current[TABLE_DETAIL]).toEqual({ pending: false, href: null });
    expect(result.current[WORKFLOW_RUN_DETAIL]).toEqual({ pending: false, href: null });
    expect(result.current[WORKFLOW_RUNS_DETAIL]).toEqual({ pending: false, href: null });
    expect(result.current[WORKFLOW_LOGS_DETAIL]).toEqual({ pending: false, href: null });
    expect(result.current[ARTIFACT_DETAIL]).toEqual({ pending: false, href: null });
  });

  it("prefers the seeded agenticos agent and default collection over the first row", () => {
    const wrapper = wrapperWith((client) => {
      client.setQueryData(qk.agents.list(false), {
        items: [
          { id: "agent-other", slug: "something-else", can_view_configuration: true },
          { id: "agent-gs", slug: "agenticos", can_view_configuration: true },
        ],
        total: 2,
      });
      client.setQueryData(qk.kb.list(), [
        { id: "kb-other", is_default: false },
        { id: "kb-default", is_default: true },
      ]);
    });

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[AGENT_BUILDER]?.href).toBe("/agents/agent-gs");
    expect(result.current[KB_DETAIL]?.href).toBe("/rag/kb-default");
  });

  it("does not launch a builder walkthrough for a chat-only agent", () => {
    const wrapper = wrapperWith((client) => {
      client.setQueryData(qk.agents.list(false), {
        items: [{ id: "public", slug: "agenticos", can_view_configuration: false }],
        total: 1,
      });
    });
    const { result } = renderHook(() => useDetailTargets(true), { wrapper });
    expect(result.current[AGENT_BUILDER]?.href).toBeNull();
  });

  it("selects a configurable example over a chat-only system agent", () => {
    const wrapper = wrapperWith((client) => {
      client.setQueryData(qk.agents.list(false), {
        items: [
          { id: "public", slug: "agenticos", can_view_configuration: false },
          { id: "builder", slug: "example", can_view_configuration: true },
        ],
        total: 2,
      });
    });
    const { result } = renderHook(() => useDetailTargets(true), { wrapper });
    expect(result.current[AGENT_BUILDER]?.href).toBe("/agents/builder");
  });

  it("gives a null href for an empty list, so the engine describes the section in place", () => {
    const wrapper = wrapperWith((client) => {
      client.setQueryData(qk.agents.list(false), { items: [], total: 0 });
      client.setQueryData(qk.kb.list(), []);
      client.setQueryData(qk.organizations.list(), []);
    });

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[AGENT_BUILDER]?.href).toBeNull();
    expect(result.current[KB_DETAIL]?.href).toBeNull();
    expect(result.current[ORG_MEMBERS]?.href).toBeNull();
    expect(result.current[ORG_ROLES]?.href).toBeNull();
    expect(result.current[ORG_GROUPS]?.href).toBeNull();
    expect(result.current[ORG_DIRECTORY]?.href).toBeNull();
  });

  it("resolves both organization routes from the active org, list untouched", () => {
    useOrgStore.setState({ activeOrgId: "active-org" });
    const wrapper = wrapperWith(() => {
      // No org list seeded: the active org alone must answer both routes.
    });

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[ORG_MEMBERS]?.href).toBe("/orgs/active-org/members");
    expect(result.current[ORG_ROLES]?.href).toBe("/orgs/active-org/roles");
  });

  it("keeps the walk on the organization being read, not the active one", () => {
    // Every card on `/orgs` links straight to that organization's members without
    // switching to it, so the two disagree routinely. Resolved from the active org,
    // a "?" pressed there explained one organization and then pushed the other's
    // roles page — the help changing its subject mid-walk.
    useOrgStore.setState({ activeOrgId: "active-org" });
    nav.pathname = "/orgs/other-org/members";
    const wrapper = wrapperWith(() => {});

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[ORG_MEMBERS]?.href).toBe("/orgs/other-org/members");
    expect(result.current[ORG_ROLES]?.href).toBe("/orgs/other-org/roles");
  });

  it("reads no organization from the list route itself, which names none", () => {
    useOrgStore.setState({ activeOrgId: "active-org" });
    nav.pathname = "/orgs";
    const wrapper = wrapperWith(() => {});

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[ORG_MEMBERS]?.href).toBe("/orgs/active-org/members");
  });

  it("reads the organization from a locale-prefixed route too", () => {
    nav.pathname = "/pl/orgs/other-org/roles";
    const wrapper = wrapperWith(() => {});

    const { result } = renderHook(() => useDetailTargets(true), { wrapper });

    expect(result.current[ORG_ROLES]?.href).toBe("/orgs/other-org/roles");
  });
});
