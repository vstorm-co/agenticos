import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense, useSyncExternalStore } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AgentBuilderPage from "./page";
import { SubagentsSection } from "@/components/agents/subagents-section";
import { ApiError } from "@/lib/api-error";
import type {
  AgentSpec,
  AgentDraftDiscard,
  AgentDraftUpdate,
  CapabilityBindingSpec,
} from "@/types/agents";
import type { ProfilesStatus } from "@/hooks/use-model-providers";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";

/**
 * Renaming an agent in the Builder.
 *
 * A duplicate arrives as "<name> (copy)", and the name is spec, so the field
 * edits the draft and the draft's autosave is what stores it. The refusal is a
 * blank name: the spec rejects it, so it must never reach the save.
 *
 * The harness is the first-publish spec's.
 */

const MODEL_PROFILE = {
  id: "p-1",
  label: "openai default",
  provider: "openai",
  model: "gpt-5",
  secret_id: "s-1",
};

const refetchAgent = vi.hoisted(() => vi.fn());
const refetchProfiles = vi.hoisted(() => vi.fn().mockResolvedValue(undefined));
const saveDraft = vi.hoisted(() =>
  vi.fn<(update: AgentDraftUpdate) => Promise<{ draft_spec: AgentSpec; draft_revision: string }>>(),
);
const discardDraft = vi.hoisted(() =>
  vi.fn<
    (request: AgentDraftDiscard) => Promise<{ draft_spec: AgentSpec; draft_revision: string }>
  >(),
);

/** The stored draft the page reads, replaced by what the server answers after each save. */
const store = vi.hoisted(() => {
  let draft: AgentSpec | null = null;
  const listeners = new Set<() => void>();
  return {
    get: () => draft,
    set: (next: AgentSpec) => {
      draft = next;
      for (const listener of listeners) listener();
    },
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
});

const state = {
  permissions: [] as Permission[],
  profiles: [MODEL_PROFILE] as (typeof MODEL_PROFILE)[],
  // Both queries settle successfully by default; a case that wants the failed
  // or still-pending read says so, because that is where an empty list stops
  // meaning "the organization has none".
  profilesStatus: "loaded" as ProfilesStatus,
  permissionsLoaded: true,
  saving: false,
  base: undefined as { id: string; version: number; spec: AgentSpec } | undefined,
  versions: [] as { version: number }[],
  nextPublished: 1,
  // This caller's access to this agent, which the page reads rather than the role.
  access: { can_edit: true, can_publish: false },
};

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
      agent: {
        id: "a-1",
        slug: "support",
        name: "Support (copy)",
        status: state.base || state.versions.length > 0 ? "published" : "draft",
        has_avatar: false,
        ...state.access,
        draft_revision: "base",
        draft_spec: useSyncExternalStore(store.subscribe, store.get),
      },
      isLoading: false,
      refetch: refetchAgent,
      saveDraft: { mutateAsync: saveDraft, isPending: state.saving },
      discardDraft: { mutateAsync: discardDraft, isPending: false },
      validate: async () => ({ problems: [], fields: [], fixes: [] }),
      publish: {
        mutateAsync: vi.fn().mockResolvedValue({ version: state.nextPublished }),
        isPending: false,
      },
      rollback: { mutateAsync: vi.fn() },
      setAvatar: { mutateAsync: vi.fn(), isPending: false },
      setColor: { mutate: vi.fn(), isPending: false },
      setMetadata: { mutate: vi.fn(), isPending: false },
    }),
    useAgentEnvironments: () => ({ environments: [], promote: { mutateAsync: vi.fn() } }),
    useExternalAgents: () => ({ agents: [], isLoading: false, error: null }),
    useAgents: () => ({
      agents: [],
      clone: { mutateAsync: vi.fn() },
      archive: { mutateAsync: vi.fn() },
      unarchive: { mutateAsync: vi.fn() },
      remove: { mutateAsync: vi.fn() },
    }),
    useAgentVersion: () => ({ version: undefined, isLoading: false }),
    useAgentVersions: () => ({ versions: state.versions }),
    useAllAgentVersions: () => ({ versions: [] }),
    useDraftBase: () => ({ base: state.base }),
    useCapabilityCatalog: () => ({ capabilities: [] }),
    usePromptVariables: () => ({ variables: [] }),
    useDelegationTree: () => ({ tree: null, isLoading: false, error: null }),
    useAgentCallers: () => ({ callers: { items: [], hidden: 0 }, failed: false }),
    useExposures: () => ({ exposures: [] }),
    useEmbeds: () => ({ embeds: [] }),
    useKnowledgeBases: () => ({ kbs: [] }),
    useMcpCatalog: () => ({ servers: [] }),
    useModelProviders: () => ({
      profiles: state.profiles,
      profilesStatus: state.profilesStatus,
      refetchProfiles,
      isLoading: false,
      deleteProfile: { mutate: vi.fn() },
      createProfile: { mutateAsync: vi.fn(), isPending: false },
      catalog: [],
    }),
    useMcpConnections: () => ({ connections: [] }),
    useOrgMcpConnections: () => ({ connections: [] }),
    usePermissions: () => ({
      can: (permission: Permission) => state.permissions.includes(permission),
      isLoaded: state.permissionsLoaded,
    }),
    useProviderModels: () => ({ models: [], refused: [], source: null, isLoading: false }),
    useRuns: () => ({ runs: [] }),
    useSecretPurposes: () => ({ purposes: [] }),
    useSecrets: () => ({
      secrets: [],
      create: { error: null, isPending: false, mutate: vi.fn(), reset: vi.fn() },
    }),
    useSkills: () => ({ skills: [], total: 0 }),
  };
});

// Exercise the page's draft canonicalization independently of the capability form.
vi.mock("@/components/agents/capability-workbench", () => ({
  CapabilityWorkbench: ({
    selected,
    onChange,
    onToggle,
  }: {
    selected: CapabilityBindingSpec[];
    onChange: (binding: CapabilityBindingSpec) => void;
    onToggle: (id: string) => void;
  }) => {
    const binding = selected.find((item) => item.id === "tool_search");
    if (binding)
      return (
        <>
          <button onClick={() => onChange({ ...binding, config: { strategy: "keywords" } })}>
            Use keywords
          </button>
          <button onClick={() => onChange({ ...binding, config: { strategy: "auto" } })}>
            Use auto
          </button>
        </>
      );
    const delegation = selected.find((item) => item.id === "subagents");
    const charts = selected.find((item) => item.id === "charts");
    return (
      <>
        {charts && (
          <>
            <button onClick={() => onToggle("charts")}>Remove charts binding</button>
            <button onClick={() => onChange({ ...charts, enabled: false })}>
              Disable charts binding
            </button>
          </>
        )}
        {delegation && (
          <SubagentsSection
            definition={{
              id: "subagents",
              name: "Delegation",
              description: "Delegate work.",
              category: "orchestration",
              recommended: null,
              side_effecting: false,
              voice: "live",
              scopes: [],
              tools: [],
              contracts: [],
              config_schema: null,
              requires_secret: null,
            }}
            binding={delegation}
            catalog={[]}
            parentCapabilities={selected}
            parentModelProfileId={null}
            subagents={[]}
            externalAgents={[]}
            onSubagentsChange={vi.fn()}
            onExternalAgentsChange={vi.fn()}
            onChange={onChange}
          />
        )}
      </>
    );
  },
}));

// The page's eval parts read their own queries; this test is not about them.
vi.mock("@/hooks/use-eval-runs", () => ({
  useDraftEvalRuns: () => ({ runs: [] }),
  useEvalArmSpec: () => ({ spec: undefined }),
  useRunsADataset: () => false,
}));
vi.mock("@/components/evals/draft-eval-note", () => ({ DraftEvalNote: () => null }));
vi.mock("@/components/evals/evals-panel", () => ({ EvalsPanel: () => null }));
vi.mock("@/components/authoring/assistant-strip", () => ({ AssistantStrip: () => null }));
vi.mock("@/components/evals/start-eval-dialog", () => ({ StartEvalDialog: () => null }));
vi.mock("@/hooks/use-context", () => ({
  useContextFiles: () => ({ files: [], total: 0 }),
}));

vi.mock("@/stores", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/stores")>()),
  useAgentSelectionStore: (select: (state: { select: () => void }) => unknown) =>
    select({ select: vi.fn() }),
  useConversationStore: (select: (state: { reset: () => void }) => unknown) =>
    select({ reset: vi.fn() }),
  useAuthStore: (select: (state: { user: null }) => unknown) => select({ user: null }),
}));

// Composition the Model panel does not depend on. Each is covered where it
// lives; mounted here they only make the page slower and this spec's failures
// harder to read.
vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => null }));
vi.mock("@/components/agents/model-settings-form", () => ({ ModelSettingsForm: () => null }));
vi.mock("@/components/agents/voice-card", () => ({ VoiceCard: () => null }));
vi.mock("@/components/agents/thinking-setting", () => ({ ThinkingSetting: () => null }));
vi.mock("@/components/agents/alerts-panel", () => ({ AlertsPanel: () => null }));
vi.mock("@/components/ui/markdown-editor", () => ({
  MarkdownEditor: () => null,
  MarkdownModeToggle: () => null,
}));
// What the Availability tab holds is covered where each panel lives; here the
// only question is whether the hint opens the tab.
vi.mock("@/components/agents/exposures-panel", () => ({ ExposuresPanel: () => null }));
vi.mock("@/components/agents/embeds-panel", () => ({ EmbedsPanel: () => null }));
vi.mock("@/components/triggers/triggers-panel", () => ({ TriggersPanel: () => null }));
// Only what the page tells the test panel: whether the draft is still saving.
vi.mock("@/components/agents/test-panel/test-panel", () => ({
  TestPanel: ({ saving }: { saving: boolean }) => (
    <p data-testid="test-panel">saving={String(saving)}</p>
  ),
}));

/**
 * The page reads its route params with `use()`, so the first render suspends and
 * the tree only exists after that promise settles - awaited here rather than in
 * every assertion.
 */
async function mount() {
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Suspense fallback={null}>
          <AgentBuilderPage params={Promise.resolve({ id: "a-1" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

/** Postgres JSONB's key order, which is what a stored draft comes back in: shorter keys first, then by bytes. */
function jsonbOrder(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(jsonbOrder);
  if (value === null || typeof value !== "object") return value;
  const size = (key: string) => new TextEncoder().encode(key).length;
  return Object.fromEntries(
    Object.entries(value)
      .sort(([a], [b]) => size(a) - size(b) || (a < b ? -1 : a > b ? 1 : 0))
      .map(([key, inner]) => [key, jsonbOrder(inner)]),
  );
}

const INITIAL: AgentSpec = {
  name: "Support (copy)",
  description: null,
  instructions: "Be helpful.",
  model_profile_id: null,
  model_settings: {},
  capabilities: [],
  collection_ids: [],
  skill_ids: [],
  context_ids: [],
  mcp_servers: [],
  subagents: [],
  output_schema: null,
};

async function chooseStructuredAnswers() {
  await userEvent.click(await screen.findByRole("button", { name: "Model settings" }));
  await userEvent.click(await screen.findByRole("combobox", { name: "It answers" }));
  await userEvent.click(await screen.findByRole("option", { name: "With structured data" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  refetchAgent.mockReset();
  discardDraft.mockReset();
  state.permissions = [Perm.agentsEdit];
  state.access = { can_edit: true, can_publish: false };
  state.saving = false;
  state.base = undefined;
  state.versions = [];
  state.profiles = [MODEL_PROFILE];
  state.profilesStatus = "loaded";
  state.permissionsLoaded = true;
  store.set(structuredClone(INITIAL));
  // The test panel open, so the page renders what it tells it.
  window.localStorage.setItem(
    "agenticos:test-panel:a-1",
    JSON.stringify({ open: true, mode: "draft" }),
  );
});

function serverDraft(spec: AgentSpec): AgentSpec {
  const schema = jsonbOrder(spec.output_schema);
  if (schema !== null && (typeof schema !== "object" || Array.isArray(schema)))
    throw new Error("Expected an answer schema");
  return {
    ...structuredClone(spec),
    output_schema: schema === null ? null : Object.fromEntries(Object.entries(schema)),
  };
}

describe("discarding an agent draft", () => {
  it("asks for confirmation and adopts the reset without republishing", async () => {
    const draft = { ...INITIAL, description: "Unpublished edits" };
    state.base = { id: "latest", version: 7, spec: INITIAL };
    store.set(draft);
    discardDraft.mockImplementation(async () => {
      store.set(INITIAL);
      return { draft_spec: INITIAL, draft_revision: "restored" };
    });
    const user = userEvent.setup();
    await mount();
    expect(screen.getByText("Draft differs from agent v7")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Limits" }));
    await user.click(screen.getByRole("button", { name: "Set a limit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Monthly (USD)" }), {
      target: { value: "42" },
    });
    await user.click(screen.getByRole("button", { name: "Done" }));

    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.click(screen.getByRole("menuitem", { name: /Discard draft/ }));
    const confirm = await screen.findByRole("dialog", { name: "Discard unpublished changes?" });
    expect(confirm).toHaveTextContent("version 7");
    expect(discardDraft).not.toHaveBeenCalled();
    await act(async () => new Promise((resolve) => setTimeout(resolve, 1300)));
    expect(saveDraft).not.toHaveBeenCalled();
    await user.click(within(confirm).getByRole("button", { name: "Discard draft" }));

    expect(discardDraft).toHaveBeenCalledWith({
      expected_revision: "base",
      expected_version_id: "latest",
    });
    expect(await screen.findByText("Up to date with agent v7")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set a limit" })).toBeVisible();
    expect(screen.queryByRole("dialog", { name: "Discard unpublished changes?" })).toBeNull();
    expect(saveDraft).not.toHaveBeenCalled();
  });

  it("resets the opening budget representation after discard when the base becomes unavailable", async () => {
    state.base = { id: "latest", version: 7, spec: INITIAL };
    store.set({ ...INITIAL, budget: { monthly_usd: null } });
    discardDraft.mockImplementation(async () => {
      store.set(INITIAL);
      return { draft_spec: INITIAL, draft_revision: "restored" };
    });
    saveDraft.mockImplementation(async ({ spec }) => {
      store.set(spec);
      return { draft_spec: spec, draft_revision: "saved" };
    });
    const user = userEvent.setup();
    await mount();
    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.click(screen.getByRole("menuitem", { name: /Discard draft/ }));
    const dialog = await screen.findByRole("dialog", { name: "Discard unpublished changes?" });
    await user.click(within(dialog).getByRole("button", { name: "Discard draft" }));
    await screen.findByText("Up to date with agent v7");
    await act(async () => {
      state.base = undefined;
      store.set({ ...INITIAL });
    });
    await user.click(screen.getByRole("tab", { name: "Limits" }));
    await user.click(screen.getByRole("button", { name: "Set a limit" }));
    const monthly = screen.getByRole("textbox", { name: "Monthly (USD)" });
    fireEvent.change(monthly, { target: { value: "25" } });
    await waitFor(() =>
      expect(store.get()?.budget).toEqual({
        monthly_usd: 25,
        monetary_inputs: { monthly_usd: { amount: "25", currency: "USD" } },
      }),
    );
    fireEvent.change(monthly, { target: { value: "" } });
    await waitFor(() => expect(store.get()?.budget).toBeNull());
  });

  it("does not offer discard to a viewer without edit access", async () => {
    state.base = { id: "latest", version: 7, spec: INITIAL };
    store.set({ ...INITIAL, description: "Unpublished edits" });
    state.access.can_edit = false;
    const user = userEvent.setup();
    await mount();
    await user.click(screen.getByRole("button", { name: "More actions" }));
    expect(screen.queryByRole("menuitem", { name: /Discard draft/ })).toBeNull();
  });

  it("keeps edits visible when the draft changed elsewhere before confirmation", async () => {
    state.base = { id: "latest", version: 7, spec: INITIAL };
    store.set({ ...INITIAL, description: "Unpublished edits", budget: { monthly_usd: 25 } });
    discardDraft.mockRejectedValue(
      new ApiError(409, "Stale draft", {
        error: { code: "CONFLICT", message: "Stale draft", details: { reason: "draft_changed" } },
      }),
    );
    const user = userEvent.setup();
    await mount();
    await user.click(screen.getByRole("tab", { name: "Limits" }));
    await user.click(screen.getByRole("button", { name: "More actions" }));
    await user.click(screen.getByRole("menuitem", { name: /Discard draft/ }));
    const confirm = await screen.findByRole("dialog", { name: "Discard unpublished changes?" });
    await user.click(within(confirm).getByRole("button", { name: "Discard draft" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("saving is paused");
    expect(screen.getByText("$25.00")).toBeInTheDocument();
    expect(store.get()?.description).toBe("Unpublished edits");
    expect(screen.queryByRole("dialog", { name: "Discard unpublished changes?" })).toBeNull();
    expect(saveDraft).not.toHaveBeenCalled();
  });
});

describe("canonical draft acknowledgements", () => {
  it.each([false, true])(
    "keeps implicit Tool search Auto through an unavailable base (arrives later: %s)",
    async (arrives) => {
      const published: AgentSpec = {
        ...INITIAL,
        capabilities: [
          {
            id: "tool_search",
            config: {},
            approval: "default",
            tool_approval: {},
            tool_overrides: {},
            secret_id: null,
            enabled: true,
          },
        ],
      };
      const base = { id: "v1", version: 1, spec: published };
      state.versions = [base];
      store.set(published);
      saveDraft.mockImplementation(async ({ spec }) => {
        store.set(spec);
        return { draft_spec: spec, draft_revision: "saved" };
      });
      await mount();
      await userEvent.click(screen.getByRole("tab", { name: "Toolbox" }));
      await userEvent.click(screen.getByRole("button", { name: "Use keywords" }));
      await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1));
      await userEvent.click(screen.getByRole("button", { name: "Use auto" }));
      await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(2));
      expect(store.get()?.capabilities[0]?.config).toEqual({});
      if (arrives)
        await act(async () => {
          state.base = base;
          store.set({ ...published });
        });
      expect(store.get()?.capabilities).toEqual(published.capabilities);
      expect(screen.queryByText("Unsaved")).toBeNull();
    },
  );

  it.each([
    { budget: null, delayed: false },
    { budget: { monthly_usd: null }, delayed: false },
    { budget: { monthly_usd: null }, delayed: true },
  ])(
    "restores the published budget representation ($budget) with a delayed version read: $delayed",
    async ({ budget, delayed }) => {
      const published = { ...INITIAL, budget };
      const base = { id: "v1", version: 1, spec: published };
      state.versions = [base];
      if (!delayed) state.base = base;
      store.set(published);
      saveDraft.mockImplementation(async ({ spec }) => {
        store.set(spec);
        return { draft_spec: spec, draft_revision: "saved" };
      });
      await mount();
      await userEvent.click(screen.getByRole("tab", { name: "Limits" }));
      await userEvent.click(screen.getByRole("button", { name: "Set a limit" }));
      const monthly = screen.getByRole("textbox", { name: "Monthly (USD)" });

      fireEvent.change(monthly, { target: { value: "25" } });
      await waitFor(() =>
        expect(store.get()?.budget).toEqual({
          monthly_usd: 25,
          monetary_inputs: { monthly_usd: { amount: "25", currency: "USD" } },
        }),
      );
      fireEvent.change(monthly, { target: { value: "" } });

      await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(2));
      const stored = store.get();
      expect(stored?.budget).toEqual(budget);
      if (delayed && stored) {
        await act(async () => {
          state.base = base;
          store.set({ ...stored });
        });
      }
      await screen.findByText("Up to date with agent v1");
      expect(screen.queryByText("Unsaved")).toBeNull();
      expect(store.get()?.budget).toEqual(budget);
    },
  );

  it("saves a reordered schema once and releases the draft test panel", async () => {
    saveDraft.mockImplementation(async ({ spec }) => {
      const stored = serverDraft(spec);
      store.set(stored);
      return { draft_spec: stored, draft_revision: "saved" };
    });
    await mount();
    await chooseStructuredAnswers();
    await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1), { timeout: 6000 });
    await waitFor(() => expect(screen.queryByText("Unsaved")).toBeNull());
    expect(screen.getByTestId("test-panel")).toHaveTextContent("saving=false");
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 1500));
    });
    expect(saveDraft).toHaveBeenCalledTimes(1);
  }, 15000);

  it("adopts server defaults and normalized values after its own save", async () => {
    saveDraft.mockImplementation(async ({ spec }) => {
      const stored = {
        ...serverDraft(spec),
        variables:
          spec.variables?.map((variable) => ({
            ...variable,
            description: variable.description ?? null,
          })) ?? [],
      };
      store.set(stored);
      return { draft_spec: stored, draft_revision: "saved" };
    });
    await mount();
    await chooseStructuredAnswers();
    await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1), { timeout: 6000 });
    await waitFor(() => expect(screen.queryByText("Unsaved")).toBeNull());
    expect(screen.getByTestId("test-panel")).toHaveTextContent("saving=false");
  }, 15000);

  it("keeps edits typed while an earlier save is awaiting its acknowledgement", async () => {
    let acknowledge:
      ((saved: { draft_spec: AgentSpec; draft_revision: string }) => void) | undefined;
    saveDraft.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          acknowledge = resolve;
        }),
    );
    saveDraft.mockImplementation(async ({ spec }) => {
      const saved = serverDraft(spec);
      store.set(saved);
      return { draft_spec: saved, draft_revision: "saved" };
    });
    await mount();
    await chooseStructuredAnswers();
    await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1), { timeout: 6000 });
    const sent = saveDraft.mock.calls[0]?.[0];
    if (!sent || !acknowledge) throw new Error("No pending save");
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Details" }));
    const section = screen.getByRole("dialog", { name: "Details" });
    const input = within(section).getByRole("textbox", { name: "Name" });
    await userEvent.clear(input);
    await userEvent.type(input, "Newer name");
    const saved = serverDraft(sent.spec);
    await act(async () => {
      store.set(saved);
      acknowledge?.({ draft_spec: saved, draft_revision: "saved" });
    });
    expect(input).toHaveValue("Newer name");
    await waitFor(
      () =>
        expect(saveDraft).toHaveBeenLastCalledWith(
          expect.objectContaining({
            spec: expect.objectContaining({ name: "Newer name" }),
            expected_revision: "saved",
          }),
        ),
      { timeout: 6000 },
    );
    await waitFor(() => expect(screen.queryByText("Unsaved")).toBeNull());
  }, 15000);
});

it("keeps its base revision after an unannounced refetch and holds edits until reload", async () => {
  state.access.can_publish = true;
  const newer = { ...INITIAL, description: "Changed in another tab" };
  saveDraft.mockRejectedValue(
    new ApiError(409, "Stale draft", {
      error: { code: "CONFLICT", message: "Stale draft", details: { reason: "draft_changed" } },
    }),
  );
  refetchAgent.mockResolvedValueOnce({
    data: { draft_spec: INITIAL, draft_revision: "base" },
    error: new Error("Offline"),
  });
  refetchAgent.mockResolvedValue({
    data: { draft_spec: newer, draft_revision: "newer" },
  });
  await mount();
  await act(async () => store.set(newer));
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Details" }));
  const section = screen.getByRole("dialog", { name: "Details" });
  const name = within(section).getByRole("textbox", { name: "Name" });
  await userEvent.clear(name);
  await userEvent.type(name, "My local edit");
  await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1), { timeout: 6000 });
  expect(saveDraft).toHaveBeenCalledWith({
    spec: expect.objectContaining({ name: "My local edit", description: null }),
    expected_revision: "base",
  });
  expect(await screen.findByRole("alert", {}, { timeout: 6000 })).toHaveTextContent(
    "saving is paused",
  );
  expect(name).toHaveValue("My local edit");
  await userEvent.type(name, " still here");
  await act(async () => new Promise((resolve) => setTimeout(resolve, 1500)));
  expect(saveDraft).toHaveBeenCalledTimes(1);
  expect(name).toHaveValue("My local edit still here");
  expect(screen.getByText("Publish").closest("button")).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Reload latest draft" }));
  await waitFor(() => expect(refetchAgent).toHaveBeenCalledTimes(1));
  expect(name).toHaveValue("My local edit still here");
  expect(screen.getByRole("alert")).toHaveTextContent("saving is paused");
  await userEvent.click(screen.getByRole("button", { name: "Reload latest draft" }));
  await waitFor(() => expect(name).toHaveValue(INITIAL.name));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(within(section).getByRole("textbox", { name: "Description" })).toHaveValue(
    "Changed in another tab",
  );
  expect(saveDraft).toHaveBeenCalledTimes(1);
  saveDraft.mockImplementation(async ({ spec }) => {
    store.set(spec);
    return { draft_spec: spec, draft_revision: "saved-after-reload" };
  });
  await userEvent.type(name, " revised");
  await waitFor(
    () =>
      expect(saveDraft).toHaveBeenLastCalledWith({
        spec: expect.objectContaining({
          name: `${INITIAL.name} revised`,
          description: newer.description,
        }),
        expected_revision: "newer",
      }),
    { timeout: 6000 },
  );
}, 15000);

it("disables Publish while an autosave is pending", async () => {
  state.access.can_publish = true;
  state.saving = true;
  await mount();
  expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
  expect(saveDraft).not.toHaveBeenCalled();
});

it("keeps credential details folded while showing the effective access choice", async () => {
  await mount();
  const access = screen.getByRole("button", { name: /Model access.*Use the organization/ });
  expect(access).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("radio", { name: "Each user connects their own key" })).toBeNull();
  await userEvent.click(access);
  expect(screen.getByRole("radio", { name: "Use the organization’s key" })).toBeChecked();
  expect(screen.getByRole("radio", { name: "Each user connects their own key" })).toBeEnabled();
  await userEvent.click(access);
  expect(access).toHaveAttribute("aria-expanded", "false");
  expect(saveDraft).not.toHaveBeenCalled();
});

describe("saving delegation sharing alongside capability edits", () => {
  const capability = (id: string, config: Record<string, unknown> = {}): CapabilityBindingSpec => ({
    id,
    config,
    enabled: true,
    approval: "required",
    tool_approval: {},
    tool_overrides: {},
    secret_id: null,
  });
  it.each(["Remove", "Disable"])(
    "saves %s and its sharing withdrawal as one draft update",
    async (action) => {
      store.set({
        ...INITIAL,
        capabilities: [
          capability("charts"),
          capability("clock"),
          capability("subagents", { share_with_delegates: ["charts", "clock"], max_depth: 2 }),
        ],
      });
      saveDraft.mockImplementation(async ({ spec }) => {
        store.set(spec);
        return { draft_spec: spec, draft_revision: "saved" };
      });
      await mount();
      await userEvent.click(screen.getByRole("tab", { name: "Toolbox" }));
      await userEvent.click(screen.getByRole("button", { name: action + " charts binding" }));
      await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1));
      expect(store.get()?.capabilities.find((item) => item.id === "subagents")?.config).toEqual({
        share_with_delegates: ["clock"],
        max_depth: 2,
      });
      const chart = store.get()?.capabilities.find((item) => item.id === "charts");
      if (action === "Remove") expect(chart).toBeUndefined();
      else expect(chart?.enabled).toBe(false);
    },
  );

  it("shows a legacy orphan in the real delegation section and autosaves its explicit removal", async () => {
    store.set({
      ...INITIAL,
      capabilities: [capability("subagents", { share_with_delegates: ["retired"], max_depth: 2 })],
    });
    saveDraft.mockImplementation(async ({ spec }) => {
      store.set(spec);
      return { draft_spec: spec, draft_revision: "saved" };
    });
    await mount();
    await userEvent.click(screen.getByRole("tab", { name: "Toolbox" }));
    const orphan = screen.getByRole("switch", { name: "Share retired with delegates" });
    expect(orphan).toHaveAccessibleDescription(
      "Not enabled on this agent. Stop sharing it to publish.",
    );
    await userEvent.click(orphan);
    await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1));
    expect(store.get()?.capabilities[0]?.config).toEqual({
      share_with_delegates: [],
      max_depth: 2,
    });
  });
});
