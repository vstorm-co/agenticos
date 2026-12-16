import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AgentBuilderPage from "./page";
import type { AgentSpec, AgentDraftUpdate } from "@/types/agents";
import type { ProfilesStatus } from "@/hooks/use-model-providers";
import { ApiError } from "@/lib/api-error";
import type { HousekeepingFinding, HousekeepingKeep } from "@/lib/housekeeping-api";
import { Perm } from "@/types/permissions";
import type { Permission } from "@/types/permissions";

/**
 * The Builder's Model panel, and who is allowed to see the half of it that writes.
 *
 * Choosing which model an agent runs on is `agents:edit`. Creating one is not:
 * the form posts `/providers/model-profiles`, and the bin beside a saved model
 * deletes something every agent in the organization may be pointed at - both
 * `connections:manage`. This page passed neither flag conditionally, so a member
 * who may build an agent and not manage its connections was offered the form and
 * told by a 403.
 *
 * Mounting the page rather than the picker on purpose: `ModelProfilePicker` has
 * always taken the two flags and `model-profile-picker.test.tsx` covers what it
 * does with them. What was wrong was the value this caller passed, which is not
 * visible from anywhere else.
 */

const MODEL_PROFILE = {
  id: "p-1",
  label: "openai default",
  provider: "openai",
  model: "gpt-5",
  secret_id: "s-1",
};

const refetchProfiles = vi.hoisted(() => vi.fn().mockResolvedValue(undefined));
const validate = vi.hoisted(() => vi.fn());
const refetchAgent = vi.hoisted(() => vi.fn());
const createProfile = vi.hoisted(() => vi.fn());
const saveDraft = vi.hoisted(() =>
  vi.fn(async ({ spec }: AgentDraftUpdate) => ({ draft_spec: spec, draft_revision: "saved" })),
);

const state = {
  canEdit: true,
  agentError: null as Error | null,
  permissions: [] as Permission[],
  profiles: [MODEL_PROFILE] as (typeof MODEL_PROFILE & { missing_key?: boolean })[],
  // Both queries settle successfully by default; a case that wants the failed
  // or still-pending read says so, because that is where an empty list stops
  // meaning "the organization has none".
  profilesStatus: "loaded" as ProfilesStatus,
  permissionsLoaded: true,
  canRun: false,
  runsADataset: false,
  servedProfileId: null as string | null,
  status: "draft" as "draft" | "archived",
  skillIds: [] as string[],
  archivedSkills: [] as { id: string; name: string; archived_at: string }[],
};

const nav = vi.hoisted(() => ({ params: "" }));
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => "/agents/a-1",
  useSearchParams: () => new URLSearchParams(nav.params),
}));

const housekeeping = vi.hoisted(() => ({
  findings: [] as HousekeepingFinding[],
  keep: null as HousekeepingKeep | null,
  cost: null as string | null,
}));
vi.mock("@/hooks/use-housekeeping-findings", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-housekeeping-findings")>()),
  useHousekeepingFindings: () => ({
    findings: housekeeping.findings,
    findingFor: (resourceType: string, resourceId: string) =>
      housekeeping.findings.find(
        (finding) => finding.resource_type === resourceType && finding.resource_id === resourceId,
      ),
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useResourceUsage: () => ({
    data: {
      resource_type: "agent",
      resource_id: "a-1",
      last_used_at: "2026-11-30T10:00:00Z",
      last_used_by_user_id: null,
      unused_since: null,
      as_of: null,
      keep: housekeeping.keep,
      cost_30d_usd: housekeeping.cost,
      fires_30d: null,
      read_days_60d: null,
      syncs_30d: null,
      dependants: [],
      hidden_dependants: 0,
    },
  }),
}));

vi.mock("@/components/agents/agent-access-page", () => ({
  AgentAccessPage: ({ children }: { children: import("react").ReactNode }) => children,
}));

vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({ accounts: { data: { enabled: true, items: [] } } }),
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
      agent: state.agentError
        ? undefined
        : {
            id: "a-1",
            name: "Support",
            status: state.status,
            has_avatar: false,
            can_edit: state.canEdit,
            can_run: state.canRun,
            can_publish: true,
            draft_revision: "base",
            draft_spec: {
              name: "Support",
              instructions: "Be helpful.",
              model_profile_id: null,
              model_settings: {},
              capabilities: [],
              collection_ids: [],
              skill_ids: state.skillIds,
              context_ids: [],
              mcp_servers: [],
              subagents: [],
            } satisfies AgentSpec,
          },
      isLoading: false,
      error: state.agentError,
      refetch: refetchAgent,
      saveDraft: { mutateAsync: saveDraft, isPending: false },
      validate,
      publish: { mutateAsync: vi.fn(), isPending: false },
      rollback: { mutateAsync: vi.fn() },
      setAvatar: { mutateAsync: vi.fn(), isPending: false },
      setColor: { mutate: vi.fn(), isPending: false },
      setMetadata: { mutate: vi.fn(), isPending: false },
    }),
    useAgentEnvironments: () => ({ environments: [], promote: { mutateAsync: vi.fn() } }),
    useAgents: () => ({
      agents: [],
      clone: { mutateAsync: vi.fn() },
      archive: { mutateAsync: vi.fn() },
      unarchive: { mutateAsync: vi.fn() },
      remove: { mutateAsync: vi.fn() },
    }),
    useAgentVersion: () => ({
      version:
        state.servedProfileId === null
          ? undefined
          : { spec: { model_profile_id: state.servedProfileId } },
      isLoading: false,
    }),
    useAgentVersions: () => ({ versions: [] }),
    useAllAgentVersions: () => ({ versions: [] }),
    useDraftBase: () => ({ base: undefined }),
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
      createProfile: { mutateAsync: createProfile, isPending: false },
      updateProfile: { mutateAsync: vi.fn(), isPending: false },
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
    useSecrets: () => ({ secrets: [] }),
    useSkills: (options?: { archived?: boolean }) =>
      options?.archived
        ? { skills: state.archivedSkills, total: state.archivedSkills.length }
        : { skills: [], total: 0 },
  };
});

vi.mock("@/hooks/use-eval-runs", () => ({
  useDraftEvalRuns: () => ({ runs: [] }),
  useEvalArmSpec: () => ({ spec: undefined }),
  useRunsADataset: () => state.runsADataset,
}));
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
vi.mock("@/components/authoring/assistant-strip", () => ({ AssistantStrip: () => null }));
vi.mock("@/components/agents/model-settings-form", () => ({ ModelSettingsForm: () => null }));
vi.mock("@/components/agents/thinking-setting", () => ({ ThinkingSetting: () => null }));
vi.mock("@/components/agents/voice-card", () => ({ VoiceCard: () => null }));
// The History tab is only somewhere other than Build to start from.
vi.mock("@/components/agents/version-history", () => ({ VersionHistory: () => null }));
vi.mock("@/components/evals/start-eval-dialog", () => ({
  StartEvalDialog: ({
    target,
    models,
  }: {
    target?: string;
    models?: { id: string; label: string }[];
  }) => (
    <p role="dialog">{`${target} on ${(models ?? []).map((model) => model.id).join(" then ")}`}</p>
  ),
}));
vi.mock("@/components/agents/exposures-panel", () => ({ ExposuresPanel: () => null }));
vi.mock("@/components/agents/embeds-panel", () => ({ EmbedsPanel: () => null }));
vi.mock("@/components/agents/a2a-panel", () => ({ A2aPanel: () => null }));
vi.mock("@/components/triggers/triggers-panel", () => ({ TriggersPanel: () => null }));
vi.mock("@/components/ui/markdown-editor", () => ({
  MarkdownEditor: () => null,
  MarkdownModeToggle: () => null,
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

beforeEach(() => {
  nav.params = "";
  housekeeping.findings = [];
  housekeeping.keep = null;
  housekeeping.cost = null;
  state.canEdit = true;
  state.agentError = null;
  refetchAgent.mockReset();
  validate.mockResolvedValue({ problems: [], fields: [], fixes: [] });
  state.permissions = [Perm.agentsEdit];
  state.profiles = [MODEL_PROFILE];
  state.profilesStatus = "loaded";
  state.permissionsLoaded = true;
  state.status = "draft";
  state.canRun = false;
  state.runsADataset = false;
  state.servedProfileId = null;
  state.skillIds = [];
  state.archivedSkills = [];
  saveDraft.mockClear();
});

describe("the Builder's model panel", () => {
  it("lets somebody who may manage connections create and delete a model", async () => {
    state.permissions = [Perm.agentsEdit, Perm.connectionsManage];
    await mount();

    expect(await screen.findByRole("combobox", { name: "Model" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Use a saved model/ }));
    expect(screen.getByRole("button", { name: "Remove openai default" })).toBeInTheDocument();
  });

  it("offers no add-model form to a builder without connections:manage", async () => {
    await mount();

    // The panel is still there and still chooses - what is gone is the write.
    // Choosing among the saved models, in the Provider and Model fields.
    expect(await screen.findByRole("combobox", { name: "Model" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Add model" })).toBeNull();
  });

  it("offers no way to delete a model to that builder either", async () => {
    // A separate claim from creating one: it takes a profile away from under
    // every agent in the organization that is pointed at it.
    await mount();

    // Choosing among the saved models, in the Provider and Model fields.
    expect(await screen.findByRole("combobox", { name: "Model" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /^Remove openai/ })).toBeNull();
  });

  it("says up front that the org has no model and adding one needs a permission it lacks", async () => {
    // The dead end #591 fixes: a builder with agents:edit but not
    // connections:manage, in an organization with no model, can create a draft
    // that publish alone will refuse. The panel says so where the control would
    // have been, not at publish.
    state.profiles = [];
    await mount();

    expect(await screen.findByText(/no model yet/)).toBeInTheDocument();
  });

  it("stays quiet when a builder who cannot add a model still has one to choose", async () => {
    // A model exists; there is no dead end, so the notice would only be noise.
    await mount();

    // Choosing among the saved models, in the Provider and Model fields.
    expect(await screen.findByRole("combobox", { name: "Model" })).toBeEnabled();
    expect(screen.queryByText(/no model yet/)).toBeNull();
  });

  it("stays quiet when the builder can add a model themselves", async () => {
    // No model, but connections:manage - the add control is theirs, so the
    // notice pointing them at an admin would be wrong.
    state.permissions = [Perm.agentsEdit, Perm.connectionsManage];
    state.profiles = [];
    await mount();

    expect(await screen.findByRole("combobox", { name: "Model" })).toBeInTheDocument();
    expect(screen.queryByText(/no model yet/)).toBeNull();
  });

  it("claims nothing about the organization when the model profiles could not be read", async () => {
    // The empty-page trap: a request that failed and an organization with no
    // model are the same empty list, and only one of them is a dead end. An
    // organization with a dozen models must not be told it has none, that its
    // agents cannot run, or that a permission is what stands in the way -
    // because `/providers/model-profiles` answered 502. The panel says what is
    // actually known, which is that the read did not land (#863).
    state.profiles = [];
    state.profilesStatus = "failed";
    await mount();

    expect(
      await screen.findByRole("heading", { name: "Models could not be listed" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/organization has no models/)).toBeNull();
    expect(screen.queryByText(/no model yet/)).toBeNull();
  });

  it("raises nothing at all while the model profiles are still being read", async () => {
    // The cold load of the Builder, which is the ordinary path rather than an
    // event: an empty list nobody has answered for yet is neither a dead end
    // nor a failure, and a destructive panel here would fire on every first
    // paint until it stopped being read.
    state.profiles = [];
    state.profilesStatus = "pending";
    await mount();

    expect(await screen.findByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText("Models could not be listed")).toBeNull();
    expect(screen.queryByText(/organization has no models/)).toBeNull();
    expect(screen.queryByText(/no model yet/)).toBeNull();
  });

  it("stays quiet until the caller's permissions are known", async () => {
    // `can()` answers false while the set is in flight and after it fails, so
    // claiming the caller cannot add a model before then is a claim about a
    // request rather than about them.
    state.profiles = [];
    state.permissionsLoaded = false;
    await mount();

    expect(await screen.findByText(/organization has no models/)).toBeInTheDocument();
    expect(screen.queryByText(/no model yet/)).toBeNull();
  });
});

describe("publish refused for having no model", () => {
  const NO_MODEL = "No model selected - pick one under Build > Model before publishing";

  it("takes its reader from another tab to the Model card", async () => {
    // Publish marks the missing model on `model_profile_id` (#2483); the card
    // that sets it is on Build, and the reader may be anywhere else.
    validate.mockResolvedValue({
      problems: ["Unknown capability: typo", NO_MODEL],
      fields: [{ field: "model_profile_id", message: NO_MODEL }],
      fixes: [],
    });
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
    state.permissions = [Perm.agentsEdit, Perm.agentsPublish];
    await mount();
    await act(async () => {
      fireEvent.mouseDown(screen.getByRole("tab", { name: /History/ }));
    });
    expect(screen.getByRole("tab", { name: /History/ })).toHaveAttribute("aria-selected", "true");

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    });
    const link = await screen.findByRole("button", { name: "Go to Model" });
    // One link, beside the line about the model rather than the other one.
    expect(screen.getAllByRole("button", { name: "Go to Model" })).toHaveLength(1);
    expect(link.closest("li")).toHaveTextContent(NO_MODEL);

    await act(async () => {
      fireEvent.click(link);
    });

    expect(screen.getByRole("tab", { name: /Build/ })).toHaveAttribute("aria-selected", "true");
    expect(scrolled).toHaveBeenCalled();
    expect(scrolled.mock.contexts.at(-1)).toHaveAttribute("data-tour", "agent-model");
    scrolled.mockRestore();
  });

  it("scrolls to the Model card when the reader is already on Build", async () => {
    validate.mockResolvedValue({
      problems: [NO_MODEL],
      fields: [{ field: "model_profile_id", message: NO_MODEL }],
      fixes: [],
    });
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
    state.permissions = [Perm.agentsEdit, Perm.agentsPublish];
    await mount();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    });
    await act(async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Go to Model" }));
    });

    expect(scrolled.mock.contexts.at(-1)).toHaveAttribute("data-tour", "agent-model");
    scrolled.mockRestore();
  });

  it("offers no link for a problem that is not the missing model", async () => {
    validate.mockResolvedValue({ problems: ["Unknown capability: typo"], fields: [], fixes: [] });
    state.permissions = [Perm.agentsEdit, Perm.agentsPublish];
    await mount();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Publish" }));
    });

    expect(await screen.findByText("Unknown capability: typo")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Go to Model" })).toBeNull();
  });
});

describe("agent read failures", () => {
  it.each([403, 404])(
    "shows an organization/access explanation for %s instead of a perpetual skeleton",
    async (status) => {
      state.agentError = new ApiError(status, "Agent not found");
      await mount();
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This is not in your organization, or you do not have access.",
      );
      expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      expect(refetchAgent).toHaveBeenCalledOnce();
    },
  );
  it("shows an actionable server failure without describing it as missing access", async () => {
    state.agentError = new ApiError(503, "Backend unavailable");
    await mount();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load the agent");
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });
});

it("keeps sharing and export available to a reader through More actions", async () => {
  state.canEdit = false;
  state.permissions = [Perm.agentsView];
  await mount();
  expect(screen.queryByRole("button", { name: "Share" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  expect(screen.getByRole("menuitem", { name: "Share" })).toBeVisible();
  expect(screen.getByRole("menuitem", { name: /^Export agent/ })).toBeVisible();
  expect(screen.queryByRole("menuitem", { name: /Upload avatar/ })).toBeNull();
});

it("defaults to the organization key and explains the restrictions when personal access is selected", async () => {
  await mount();
  await userEvent.click(screen.getByText(/^Model access ·/));
  expect(await screen.findByRole("radio", { name: "Use the organization’s key" })).toBeChecked();
  await userEvent.click(screen.getByRole("radio", { name: "Each user connects their own key" }));
  expect(screen.getByRole("radio", { name: "Each user connects their own key" })).toBeChecked();
  expect(screen.getByText(/Disable active channels, widgets, hosted pages/)).toBeInTheDocument();
});
it("does not let a viewer change the model credential mode", async () => {
  state.canEdit = false;
  await mount();
  await userEvent.click(screen.getByText(/^Model access ·/));
  expect(
    await screen.findByRole("radio", { name: "Each user connects their own key" }),
  ).toBeDisabled();
});

it("does not ask a personal-key agent builder to connect an organization model key", async () => {
  state.permissions = [Perm.agentsEdit];
  state.profiles = [{ ...MODEL_PROFILE, missing_key: true }];
  await mount();
  await userEvent.click(screen.getByText(/^Model access ·/));
  expect(await screen.findByText(/no model yet/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("radio", { name: /Each user connects their own key/ }));
  expect(screen.queryByText(/no model yet/)).toBeNull();
  await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
  expect(screen.getByRole("option", { name: /openai default/ })).not.toHaveAttribute(
    "aria-disabled",
    "true",
  );
});

describe("a rarely used agent on a costly model", () => {
  beforeEach(() => localStorage.setItem("housekeeping-strip:a-1", "open"));
  afterEach(() => localStorage.clear());

  function costly(params: Record<string, unknown> = {}): HousekeepingFinding {
    return {
      id: "f-a-1",
      resource_type: "agent",
      resource_id: "a-1",
      resource_name: "Support",
      rule: "agent_expensive_model",
      reason_key: "expensive_model",
      params: {
        runs: 12,
        days: 30,
        profile: "Opus",
        cheaper_profile: "Haiku",
        cheaper_profile_id: "p-haiku",
        same_provider: true,
        ...params,
      },
      estimated_monthly_usd: null,
      personal: false,
      evidence_as_of: "2026-12-01T00:00:00Z",
      first_seen_at: "2026-11-01T00:00:00Z",
      snoozed_until: null,
    };
  }

  async function figures() {
    const notice = await screen.findByRole("note");
    await userEvent.click(within(notice).getByRole("button", { name: "About these figures" }));
    return screen.findByRole("dialog");
  }

  it("says what it spends and could save above the agent's tabs, the rest behind ?", async () => {
    housekeeping.findings = [
      {
        ...costly({
          spent_usd: "5.54",
          cheaper_spent_usd: "1.98",
          recorded_usd: "10.08",
          rest: "test",
        }),
        estimated_monthly_usd: "3.56",
      },
    ];
    await mount();

    const notice = await screen.findByRole("note");
    expect(notice).toHaveTextContent("Spending: $5.54 · Opus");
    expect(notice).toHaveTextContent("Could save: $3.56 a month · Haiku");
    expect(notice).not.toHaveTextContent(/runs in 30 days|Saves about/);
    expect(notice.closest("[data-tour='agent-model']")).toBeNull();
    const details = await figures();
    expect(details).toHaveTextContent("Opus: 12 runs in 30 days, costing about $5.54.");
    expect(details).toHaveTextContent(
      "Haiku, from the same provider, would cost about $1.98 for the same tokens.",
    );
    expect(details).toHaveTextContent(
      "The $10.08 spent in these days also counts test runs, which these figures leave out.",
    );
    expect(details).toHaveTextContent("Nothing changes until you switch the model.");
  });

  it("stays at the top whichever tab is open", async () => {
    nav.params = "tab=toolbox";
    housekeeping.findings = [costly()];
    await mount();

    expect(await screen.findByRole("note")).toHaveTextContent("Model: Opus");
  });

  it("leaves the amounts out for a reader who may not see spending", async () => {
    housekeeping.findings = [costly({ same_provider: false })];
    await mount();

    const notice = await screen.findByRole("note");
    expect(notice).toHaveTextContent("Model: Opus");
    expect(notice).toHaveTextContent("Cheaper option: Haiku");
    const details = await figures();
    expect(details).toHaveTextContent("Opus: 12 runs in 30 days.");
    expect(details).toHaveTextContent(
      "Haiku, from another provider your organization has a key for, costs less for the same tokens.",
    );
    expect(details).not.toHaveTextContent("$");
  });

  it("says when the cheaper model is one of the provider's not added yet", async () => {
    housekeeping.findings = [
      costly({
        cheaper_profile_id: null,
        cheaper_model: "claude-haiku",
        cheaper_provider: "anthropic",
      }),
    ];
    await mount();

    expect(await figures()).toHaveTextContent(
      "Haiku, from the same provider and not added yet, costs less",
    );
  });

  const OPUS = {
    ...MODEL_PROFILE,
    id: "p-opus",
    label: "Opus",
    model: "opus",
    secret_id: "s-opus",
  };
  const HAIKU = { ...MODEL_PROFILE, id: "p-haiku", label: "Haiku", model: "haiku" };
  const TO_ADD = {
    cheaper_profile_id: null,
    cheaper_model: "claude-haiku",
    cheaper_provider: "anthropic",
  };

  async function review() {
    await userEvent.click(
      await within(await screen.findByRole("note")).findByRole("button", { name: "Review" }),
    );
  }

  it("switches the draft to the cheaper model and leaves publishing to the person", async () => {
    state.profiles = [MODEL_PROFILE, OPUS, HAIKU];
    housekeeping.findings = [costly()];
    await mount();

    await review();
    await userEvent.click(await screen.findByRole("menuitem", { name: "Switch to Haiku" }));

    expect(await screen.findByRole("combobox", { name: "Model" })).toHaveTextContent("Haiku");
    expect(screen.getByRole("note")).toHaveTextContent(
      "Haiku is set in the draft. Publish to make it live.",
    );
    await review();
    expect(screen.queryByRole("menuitem", { name: "Switch to Haiku" })).toBeNull();
  });

  it("never suggests the model the served version already runs on", async () => {
    state.profiles = [MODEL_PROFILE, OPUS, HAIKU];
    state.servedProfileId = HAIKU.id;
    housekeeping.findings = [costly()];
    await mount();

    await screen.findByRole("combobox", { name: "Model" });
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("offers no switch to a model the organization no longer has", async () => {
    state.profiles = [MODEL_PROFILE, OPUS];
    housekeeping.findings = [costly()];
    await mount();

    await review();

    expect(await screen.findByRole("menuitem", { name: /Keep it/ })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Switch to Haiku" })).toBeNull();
  });

  it("adds a model of the provider on the served model's key, then switches to it", async () => {
    state.permissions = [Perm.agentsEdit, Perm.connectionsManage];
    state.profiles = [MODEL_PROFILE, { ...OPUS, provider: "anthropic" }];
    housekeeping.findings = [costly(TO_ADD)];
    const added = {
      ...MODEL_PROFILE,
      id: "p-new",
      label: "Haiku",
      provider: "anthropic",
      model: "claude-haiku",
    };
    createProfile.mockImplementationOnce(async () => {
      state.profiles = [...state.profiles, added];
      return added;
    });
    await mount();

    await review();
    await userEvent.click(
      await screen.findByRole("menuitem", { name: "Add Haiku and switch to it" }),
    );

    expect(createProfile).toHaveBeenCalledWith({
      label: "Haiku",
      provider: "anthropic",
      model: "claude-haiku",
      secret_id: "s-opus",
      base_url: null,
      api: null,
      region: null,
    });
    await userEvent.click(await screen.findByRole("button", { name: /Use a saved model/ }));
    expect(await screen.findByRole("radio", { name: "Haiku" })).toBeChecked();
  });

  it("switches nothing when adding the model is refused", async () => {
    state.permissions = [Perm.agentsEdit, Perm.connectionsManage];
    state.profiles = [MODEL_PROFILE, { ...OPUS, provider: "anthropic" }];
    housekeeping.findings = [costly(TO_ADD)];
    createProfile.mockRejectedValueOnce(new ApiError(409, "Taken"));
    await mount();

    await review();
    await userEvent.click(
      await screen.findByRole("menuitem", { name: "Add Haiku and switch to it" }),
    );

    expect(createProfile).toHaveBeenCalled();
    expect(screen.getByRole("note")).not.toHaveTextContent("is set in the draft");
  });

  it("asks a reader who may not add models to have it added", async () => {
    state.profiles = [MODEL_PROFILE, { ...OPUS, provider: "anthropic" }];
    housekeeping.findings = [costly(TO_ADD)];
    await mount();

    expect(await screen.findByRole("note")).toHaveTextContent(
      "Haiku is not added to your organization yet. Ask someone who manages models to add it",
    );
    await review();
    expect(screen.queryByRole("menuitem", { name: /Add Haiku/ })).toBeNull();
  });

  it("compares the served model with the cheaper one on an eval of the version", async () => {
    state.permissions = [Perm.agentsEdit, Perm.runsView];
    state.canRun = true;
    state.runsADataset = true;
    state.profiles = [MODEL_PROFILE, OPUS, HAIKU];
    housekeeping.findings = [costly()];
    await mount();

    await review();
    await userEvent.click(await screen.findByRole("menuitem", { name: "Compare on an eval" }));

    expect(await screen.findByRole("dialog")).toHaveTextContent("version on p-opus then p-haiku");
  });

  it("says a dataset is needed to compare, and where to create one", async () => {
    state.permissions = [Perm.agentsEdit, Perm.runsView];
    state.canRun = true;
    state.profiles = [MODEL_PROFILE, OPUS, HAIKU];
    housekeeping.findings = [costly()];
    await mount();

    const notice = await screen.findByRole("note");
    expect(notice).toHaveTextContent("this agent needs a dataset first");
    expect(within(notice).getByRole("link", { name: "Create a dataset" })).toHaveAttribute(
      "href",
      "/datasets",
    );
    await review();
    expect(screen.queryByRole("menuitem", { name: "Compare on an eval" })).toBeNull();
  });

  it("is not shown to somebody who cannot change the agent", async () => {
    housekeeping.findings = [costly()];
    state.canEdit = false;
    await mount();

    await screen.findByRole("combobox", { name: "Model" });
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("reviews the agent's other suggestion in the Usage card above every tab", async () => {
    nav.params = "tab=toolbox";
    housekeeping.findings = [{ ...costly(), rule: "agent_unused", reason_key: "no_real_run" }];
    await mount();

    expect(screen.queryByRole("note")).toBeNull();
    const usage = await screen.findByRole("region", { name: "Usage" });
    expect(usage).toHaveAttribute("data-tone", "warning");
    await userEvent.click(within(usage).getByRole("button", { name: "Review" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Archive" }));

    expect(await screen.findByRole("dialog")).toHaveTextContent("Archive Support");
  });

  it("takes an archived skill out of the draft from the agent's suggestion", async () => {
    state.skillIds = ["s-1"];
    housekeeping.findings = [
      {
        ...costly(),
        rule: "agent_archived_bindings",
        reason_key: "archived_bindings",
        params: { bindings: [{ type: "skill", id: "s-1", name: "Refunds" }] },
      },
    ];
    await mount();

    const usage = await screen.findByRole("region", { name: "Usage" });
    await userEvent.click(within(usage).getByRole("button", { name: "Review" }));
    expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
    await userEvent.click(
      await screen.findByRole("menuitem", { name: "Remove Refunds from the agent" }),
    );

    await waitFor(() => expect(saveDraft).toHaveBeenCalled(), { timeout: 4000 });
    expect(saveDraft.mock.lastCall?.[0].spec.skill_ids).toEqual([]);
  });

  it("reports the usage once on Availability while the suggestion is open", async () => {
    nav.params = "tab=availability";
    housekeeping.findings = [{ ...costly(), rule: "agent_unused", reason_key: "no_real_run" }];
    await mount();

    await screen.findByRole("region", { name: "Usage" });
    expect(screen.getAllByRole("region", { name: "Usage" })).toHaveLength(1);
  });

  it("offers to delete an agent archived past the threshold", async () => {
    state.status = "archived";
    housekeeping.findings = [
      { ...costly(), rule: "archived_long", reason_key: "archived_long", params: { days: 200 } },
    ];
    await mount();

    const usage = await screen.findByRole("region", { name: "Usage" });
    await userEvent.click(within(usage).getByRole("button", { name: "Review" }));

    expect(await screen.findByRole("menuitem", { name: "Delete…" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
  });

  it("is shown when another suggestion about the agent comes first", async () => {
    housekeeping.findings = [
      { ...costly(), id: "f-a-0", rule: "agent_unused", reason_key: "no_real_run" },
      costly(),
    ];
    await mount();

    expect(await screen.findByRole("note")).toHaveTextContent("Model: Opus");
  });

  it("leaves the agent's suggestions to the Model card, not the Usage card", async () => {
    nav.params = "tab=availability";
    housekeeping.findings = [costly()];
    await mount();

    const usage = await screen.findByRole("region", { name: "Usage" });
    expect(within(usage).queryByRole("button", { name: "Review" })).toBeNull();
    expect(usage).toHaveAttribute("data-tone", "neutral");
  });

  it("says on Availability who keeps the agent and until when", async () => {
    nav.params = "tab=availability";
    housekeeping.keep = {
      id: "k-1",
      resource_type: "agent",
      resource_id: "a-1",
      reason: "seasonal",
      note: "Runs again before the yearly price review",
      expires_at: "2026-12-15T10:00:00Z",
      created_at: "2026-09-16T10:00:00Z",
      decided_by_user_id: "u-adam",
      decided_by_name: "Adam Admin",
    };
    await mount();

    const usage = await screen.findByRole("region", { name: "Usage" });
    expect(usage).toHaveAttribute("data-tone", "warning");
    expect(usage).toHaveTextContent("Kept until");
    expect(usage).toHaveTextContent("Adam Admin");
    expect(usage).toHaveTextContent("Runs again before the yearly price review");
    expect(within(usage).getByRole("button", { name: "Stop keeping" })).toBeEnabled();
  });

  it("scrolls to the Model card when its link asks for it", async () => {
    nav.params = "focus=model";
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
    await mount();

    expect(scrolled.mock.contexts.at(-1)).toHaveAttribute("data-tour", "agent-model");
    scrolled.mockRestore();
  });
});

describe("the housekeeping row above the tabs", () => {
  afterEach(() => localStorage.clear());

  function suggestion(overrides: Partial<HousekeepingFinding>): HousekeepingFinding {
    return {
      id: "f-a-1",
      resource_type: "agent",
      resource_id: "a-1",
      resource_name: "Support",
      rule: "agent_expensive_model",
      reason_key: "expensive_model",
      params: {
        runs: 12,
        days: 30,
        profile: "Opus",
        cheaper_profile: "Haiku",
        cheaper_profile_id: "p-haiku",
        same_provider: true,
        spent_usd: "5.54",
        cheaper_spent_usd: "1.98",
      },
      estimated_monthly_usd: "3.56",
      personal: false,
      evidence_as_of: "2026-12-01T00:00:00Z",
      first_seen_at: "2026-11-01T00:00:00Z",
      snoozed_until: null,
      ...overrides,
    };
  }

  const ARCHIVED_BINDINGS = suggestion({
    id: "f-a-2",
    rule: "agent_archived_bindings",
    reason_key: "archived_bindings",
    params: { bindings: [{ type: "skill", id: "s-1", name: "Refunds" }] },
    estimated_monthly_usd: null,
  });

  function all() {
    state.skillIds = ["s-1"];
    state.archivedSkills = [{ id: "s-1", name: "Refunds", archived_at: "2026-11-01T00:00:00Z" }];
    housekeeping.cost = "5.54";
    housekeeping.findings = [suggestion({}), ARCHIVED_BINDINGS];
  }

  const strip = () => screen.getByTestId("housekeeping-strip");
  const details = () => screen.getByRole("button", { name: /Details$/ });

  it("folds the agent's banners into one line each, the actions behind Details", async () => {
    all();
    await mount();

    await screen.findByRole("note", { name: "Costly model" });
    expect(strip()).toHaveAttribute("data-columns", "3");
    expect(screen.getByRole("note", { name: "Archived items" })).toHaveTextContent(
      "1 archived item still linked · Refunds",
    );
    expect(screen.getByRole("note", { name: "Costly model" })).toHaveTextContent(
      "Spending $5.54 · Could save $3.56/mo",
    );
    expect(screen.getByRole("note", { name: "Usage" })).toHaveTextContent(
      /^Last run .+ · \$5\.54 \/ 30 days/,
    );
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Unbind" })).toBeNull();
    expect(details()).toHaveAttribute("aria-expanded", "false");
    expect(details()).toHaveAttribute("aria-controls", strip().id);
  });

  it("opens the full cards with every action, and remembers that for the agent", async () => {
    all();
    await mount();

    await userEvent.click(await screen.findByRole("button", { name: "Details" }));
    const hide = screen.getByRole("button", { name: "Hide details" });
    expect(hide).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Unbind" })).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Review" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "About these figures" })).toBeVisible();
    expect(strip()).toHaveAttribute("data-columns", "3");
    expect(strip().className).not.toMatch(/grid-cols/);
    expect(localStorage.getItem("housekeeping-strip:a-1")).toBe("open");

    cleanup();
    await mount();
    expect(await screen.findByRole("button", { name: "Hide details" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Hide details" }));
    expect(await screen.findByRole("button", { name: "Details" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(localStorage.getItem("housekeeping-strip:a-1")).toBeNull();
  });

  it("takes as many columns as banners apply, stacked below the container's width", async () => {
    all();
    await mount();
    await screen.findByRole("note", { name: "Costly model" });
    expect(strip().className).toContain("@3xl/strip:grid-cols-3");
    expect(strip().className).not.toMatch(/(^|\s)grid-cols-/);

    cleanup();
    housekeeping.findings = [suggestion({}), ARCHIVED_BINDINGS];
    state.skillIds = [];
    state.archivedSkills = [];
    await mount();
    await screen.findByRole("note", { name: "Costly model" });
    expect(strip()).toHaveAttribute("data-columns", "2");
    expect(strip().className).toContain("@3xl/strip:grid-cols-2");
    expect(screen.queryByRole("note", { name: "Archived items" })).toBeNull();

    cleanup();
    housekeeping.findings = [suggestion({})];
    await mount();
    await screen.findByRole("note", { name: "Costly model" });
    expect(strip()).toHaveAttribute("data-columns", "1");
    expect(strip().className).not.toMatch(/grid-cols/);
  });

  it("renders no row and no Details button when nothing applies", async () => {
    await mount();
    await screen.findByRole("tab", { name: /Build/ });
    expect(strip()).toHaveAttribute("data-columns", "0");
    expect(screen.queryByRole("button", { name: "Details" })).toBeNull();
  });

  it("names the models without amounts for a reader who may not see spending", async () => {
    housekeeping.findings = [
      suggestion({
        params: { runs: 12, days: 30, profile: "Opus", cheaper_profile: "Haiku" },
        estimated_monthly_usd: null,
      }),
    ];
    await mount();

    const line = await screen.findByRole("note", { name: "Costly model" });
    expect(line).toHaveTextContent("Opus · Haiku costs less");
    expect(line).not.toHaveTextContent("$");
  });
});
