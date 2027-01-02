import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AgentBuilderPage from "./page";
import type { AgentDetail } from "@/types/agents";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";

/**
 * The categories/tags editor on the agent detail page.
 *
 * It hangs off the same `canEdit` every editing control on the page does - the
 * avatar precedent it copies - which is this caller's access to this agent: a
 * grant widens what the role allows, and a role that may edit agents may still
 * not reach this one. Proven the way the frontend rule wants: a mocked API, an
 * assertion on what renders.
 */

const AGENT: AgentDetail = {
  id: "a1",
  slug: "support",
  name: "Support",
  description: null,
  status: "draft",
  visibility: "private",
  owner_user_id: "u1",
  current_version_id: null,
  can_run: false,
  has_avatar: false,
  categories: [],
  tags: [],
  draft_revision: "base",
  draft_spec: {
    name: "Support",
    description: null,
    instructions: "",
    model_profile_id: null,
    model_settings: {},
    capabilities: [],
    collection_ids: [],
    skill_ids: [],
    context_ids: [],
    mcp_servers: [],
    budget: null,
  },
};
const EDITABLE: AgentDetail = { ...AGENT, can_edit: true };

const mutation = () => ({
  mutate: vi.fn(),
  mutateAsync: vi.fn().mockResolvedValue({}),
  isPending: false,
  variables: undefined,
  data: undefined,
});

let allowed: Set<Permission>;
let shown: AgentDetail = EDITABLE;

vi.mock("@/components/agents/agent-access-page", () => ({
  AgentAccessPage: ({ children }: { children: import("react").ReactNode }) => children,
}));

vi.mock("@/hooks", async () => {
  // The real one: the Builder keeps its tab in `?tab=`, as local state here.
  const { useUrlState } =
    await vi.importActual<typeof import("@/hooks/use-url-state")>("@/hooks/use-url-state");
  return {
    // The attachment reader section lists the document parser connections.
    useServiceConnections: () => ({ connections: [] }),
    useUrlState,
    useAgent: () => ({
      agent: shown,
      isLoading: false,
      saveDraft: mutation(),
      validate: vi.fn().mockResolvedValue({ problems: [], fields: [], fixes: [] }),
      publish: mutation(),
      rollback: mutation(),
      setAvatar: mutation(),
      setColor: mutation(),
      setMetadata: mutation(),
    }),
    useAgentEnvironments: () => ({ environments: [], promote: mutation() }),
    useAgents: () => ({
      agents: [],
      clone: mutation(),
      archive: mutation(),
      unarchive: mutation(),
      remove: mutation(),
    }),
    useAgentVersions: () => ({ versions: [], total: 0, isLoading: false }),
    useDraftBase: () => ({ base: undefined }),
    useCapabilityCatalog: () => ({ capabilities: [] }),
    usePromptVariables: () => ({ variables: [] }),
    useDelegationTree: () => ({ tree: null, isLoading: false, error: null }),
    useAgentCallers: () => ({ callers: { items: [], hidden: 0 }, failed: false }),
    useEmbeds: () => ({ embeds: [] }),
    useExposures: () => ({ exposures: [] }),
    useKnowledgeBases: () => ({ kbs: [], isLoading: false, listError: null }),
    useMcpCatalog: () => ({ servers: [], isLoading: false, error: null }),
    usePlatformMcpTools: () => ({ tools: [], isLoading: false, error: null }),
    useModelProviders: () => ({ profiles: [], profilesStatus: "loaded" }),
    useMcpConnections: () => ({ connections: [] }),
    useOrgMcpConnections: () => ({
      connections: [],
      test: vi.fn(),
      isLoading: false,
      error: null,
    }),
    usePermissions: () => ({
      can: (permission: Permission) => allowed.has(permission),
      isLoaded: true,
    }),
    useRuns: () => ({ runs: [] }),
    useSkills: () => ({ skills: [], total: 0, isLoading: false, error: null }),
  };
});
vi.mock("@/hooks/use-context", () => ({
  useContextFiles: () => ({ files: [], total: 0, isLoading: false, error: null }),
}));
let searchParams = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useSearchParams: () => searchParams,
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/agents/a1",
}));
vi.mock("@/hooks/use-ask-agenticos", () => ({ useAskAgenticOS: () => vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

// The heavy children the build view mounts, each reaching for its own data.
// Stubbed to nothing: this test is about the page's gate, not their internals.
vi.mock("@/components/agents/publish-state", () => ({ PublishState: () => null }));
vi.mock("@/components/authoring/assistant-strip", () => ({ AssistantStrip: () => null }));
vi.mock("@/components/agents/stale-references", () => ({ StaleReferences: () => null }));
vi.mock("@/components/agents/model-profile-picker", () => ({ ModelProfilePicker: () => null }));
vi.mock("@/components/agents/model-settings-form", () => ({ ModelSettingsForm: () => null }));
vi.mock("@/components/agents/thinking-setting", () => ({ ThinkingSetting: () => null }));
vi.mock("@/components/agents/voice-card", () => ({ VoiceCard: () => null }));
// The test panel brings the whole chat with it, and is not what this test is about.
vi.mock("@/components/agents/test-panel/test-panel", () => ({ TestPanel: () => null }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}

// A stable promise: `use()` re-suspends forever if handed a fresh one per render.
const PARAMS = Promise.resolve({ id: "a1", locale: "en" });

async function mount() {
  await act(async () => {
    render(<AgentBuilderPage params={PARAMS} />, { wrapper });
    await PARAMS;
  });
}

/** Categories and tags live in the agent's Details dialog, behind "More actions". */
async function openDetails() {
  await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: "Details" }));
}

describe("the detail page's metadata editor gate", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    shown = EDITABLE;
  });

  it("sends a workflow step's own agent to its workflow and edits nothing here", async () => {
    // Its spec is the step's, versioned with the workflow; an edit here would be
    // overwritten by the step's next run, so the page offers none.
    allowed = new Set([Perm.agentsEdit, Perm.agentsPublish]);
    shown = { ...AGENT, workflow_id: "wf1" };
    await mount();

    expect(await screen.findByText(/configured in a workflow step/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the workflow" })).toHaveAttribute(
      "href",
      "/workflows/wf1",
    );
    expect(screen.queryByRole("textbox", { name: "Add a category" })).toBeNull();
  });

  it.each([true, false])(
    "requires creation authority to duplicate a readable configuration, create=%s",
    async (create) => {
      allowed = new Set([create ? Perm.agentsCreate : Perm.agentsEdit]);
      shown = { ...AGENT, can_edit: !create, can_view_configuration: true };
      await mount();
      await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
      expect(Boolean(screen.queryByText(/^Duplicate/))).toBe(create);
    },
  );

  it("shows the editor to a caller who may edit the agent, by a grant alone", async () => {
    allowed = new Set();
    await mount();
    await openDetails();
    expect(await screen.findByRole("textbox", { name: "Add a category" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Add a tag" })).toBeInTheDocument();
  });

  it("opens on the tab its address names, so a reload lands where it was", async () => {
    allowed = new Set([Perm.agentsEdit]);
    searchParams = new URLSearchParams("tab=mcp");
    await mount();

    expect(await screen.findByRole("tab", { name: /MCP servers/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    searchParams = new URLSearchParams("tab=nonsense");
  });

  it("opens on Build for a tab it does not have", async () => {
    allowed = new Set([Perm.agentsEdit]);
    searchParams = new URLSearchParams("tab=nonsense");
    await mount();

    expect(await screen.findByRole("tab", { name: "Build" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    searchParams = new URLSearchParams();
  });

  it("hides the editor from a caller who may not edit this agent, whatever the role says", async () => {
    allowed = new Set([Perm.agentsEdit]);
    shown = AGENT;
    await mount();

    // Details remain readable; resource access controls the editor inside them.
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Details" }));
    expect(screen.getByRole("textbox", { name: "Name" })).toBeDisabled();
    expect(screen.queryByRole("textbox", { name: "Add a category" })).toBeNull();
  });
});
