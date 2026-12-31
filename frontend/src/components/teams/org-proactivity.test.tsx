import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { OrgProactivity } from "./org-proactivity";
vi.mock("@/hooks/use-system-agents", () => ({ useSystemAgents: () => ({ roles: [] }) }));
vi.mock("@/hooks/use-currencies", () => ({ useCurrencies: () => ({ data: undefined }) }));
import type { ModelProfile } from "@/types/providers";
import type { Organization } from "@/types";
import { Perm, type Permission } from "@/types/permissions";

/**
 * The organization's proactivity (#2301): on without a model waits for one
 * (#3959), never runs on a model nobody chose, its schedule its own - and the welcome message beside it, each
 * shown only to whoever may change it.
 */

const state = vi.hoisted(() => ({
  tenantId: "o1" as string | null,
  switchOrg: vi.fn(),
  held: [] as string[],
  profiles: [] as ModelProfile[],
  createModel: vi.fn(),
  setProactivity: vi.fn(),
  setWelcomeDm: vi.fn(),
}));
const toastSuccess = vi.hoisted(() => vi.fn());
const toastError = vi.hoisted(() => vi.fn());

vi.mock("@/hooks/use-subscription-accounts", () => ({
  useSubscriptionAccounts: () => ({ accounts: { data: { enabled: true, items: [] } } }),
}));

vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.held.includes(permission) }),
  useOrganizations: () => ({
    switchOrg: state.switchOrg,
    setProactivity: state.setProactivity,
    setWelcomeDm: state.setWelcomeDm,
  }),
  useModelProviders: () => ({
    profiles: state.profiles,
    profilesStatus: "loaded",
    refetchProfiles: vi.fn(),
    deleteProfile: { isPending: false },
    createProfile: { mutateAsync: state.createModel, isPending: false },
    updateProfile: { mutateAsync: vi.fn(), isPending: false },
    catalog: [
      {
        id: "anthropic",
        name: "Anthropic",
        supports_base_url: false,
        keyless: false,
        apis: [],
        native_api: null,
      },
    ],
  }),
  useSecretPurposes: () => ({
    purposes: [
      {
        id: "anthropic",
        label: "Anthropic",
        category: "model_provider",
        kind: "api_key",
        help_url: null,
        icon: "",
        description: "Anthropic keys",
      },
    ],
  }),
  useSecrets: () => ({
    refetch: vi.fn(),
    secrets: [
      { id: "key-1", name: "Anthropic", hint: "1234", purpose: "anthropic", kind: "api_key" },
      {
        id: "key-2",
        name: "Anthropic backup",
        hint: "5678",
        purpose: "anthropic",
        kind: "api_key",
      },
    ],
  }),
  useProviderModels: () => ({ models: [], refused: [], source: "unlisted", isLoading: false }),
  useMcpCatalog: () => ({
    servers: [
      { key: "github", name: "GitHub", icon: "github", url: null },
      { key: "linear", name: "Linear", icon: "linear", url: null },
    ],
  }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => state.tenantId }));
vi.mock("sonner", () => ({ toast: { success: toastSuccess, error: toastError } }));
const refusal = vi.hoisted(() => ({
  value: null as null | { fields: Record<string, string>; toast: string | null },
}));
vi.mock("@/lib/api-error", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api-error")>();
  return {
    ...actual,
    submitFailure: (...args: Parameters<typeof actual.submitFailure>) =>
      refusal.value ?? actual.submitFailure(...args),
  };
});

const org = (overrides: Partial<Organization> = {}) =>
  ({ id: "o1", name: "Acme", ...overrides }) as unknown as Organization;

const ON = {
  proactive_enabled: true,
  proactive_model_profile_id: "mp-1",
  proactive_limit_usd: "1.000000",
  proactive_days: [1, 2, 3, 4, 5],
  proactive_hour: 5,
  proactive_timing: "fixed" as const,
};

beforeEach(() => {
  state.tenantId = "o1";
  state.switchOrg.mockReset().mockImplementation((id: string) => {
    state.tenantId = id;
  });
  state.held = [Perm.budgetsManage, Perm.orgSettings];
  state.profiles = [
    {
      id: "mp-1",
      label: "Haiku",
      provider: "anthropic",
      model: "claude-haiku",
      secret_id: "key-1",
      params: {},
      fallback_profile_ids: [],
    },
  ];
  state.createModel
    .mockReset()
    .mockImplementation(
      async (data: Pick<ModelProfile, "label" | "provider" | "model" | "secret_id">) => {
        const created = {
          ...data,
          id: "mp-new",
          params: {},
          fallback_profile_ids: [],
        };
        state.profiles.push(created);
        return created;
      },
    );
  state.setProactivity.mockReset().mockResolvedValue(undefined);
  state.setWelcomeDm.mockReset().mockResolvedValue(undefined);
  refusal.value = null;
  toastSuccess.mockReset();
  toastError.mockReset();
});

describe("OrgProactivity", () => {
  it.each(["another-organization", null])(
    "requires the target tenant before exposing profiles (%s)",
    async (tenantId) => {
      state.tenantId = tenantId;
      state.held = [Perm.budgetsManage, Perm.modelsManage];
      const { rerender } = render(<OrgProactivity org={org(ON)} />);
      expect(screen.queryByRole("radio", { name: /Haiku/ })).toBeNull();
      expect(screen.queryByRole("combobox", { name: "Model" })).toBeNull();
      expect(state.createModel).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole("button", { name: "Switch to Acme" }));
      expect(state.switchOrg).toHaveBeenCalledWith("o1");
      rerender(<OrgProactivity org={org(ON)} />);
      expect(screen.getByRole("combobox", { name: "Model" })).toBeVisible();
      await userEvent.click(screen.getByText(/^Use a saved model/));
      expect(screen.getByRole("radio", { name: /Haiku/ })).toHaveAttribute("aria-checked", "true");
    },
  );

  it("allows switching tenants even when the active tenant grants no settings permissions", async () => {
    state.tenantId = "other";
    state.held = [];
    const { rerender, container } = render(<OrgProactivity org={org(ON)} />);
    await userEvent.click(screen.getByRole("button", { name: "Switch to Acme" }));
    expect(state.switchOrg).toHaveBeenCalledWith("o1");
    rerender(<OrgProactivity org={org(ON)} />);
    expect(container).toBeEmptyDOMElement();
    state.held = [Perm.budgetsManage];
    rerender(<OrgProactivity org={org(ON)} />);
    expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent("claude-haiku");
  });

  it("is not shown to somebody who may change neither setting", () => {
    state.held = [];
    const { container } = render(<OrgProactivity org={org()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows each setting only to whoever may change it", () => {
    state.held = [Perm.orgSettings];
    render(<OrgProactivity org={org()} />);

    expect(screen.queryByRole("switch", { name: "Daily briefing & suggestions" })).toBeNull();
    expect(
      screen.getByRole("switch", { name: "Welcome message in chat apps" }),
    ).toBeInTheDocument();
  });

  it("marks as platform work the suggestions, and no routine somebody sets up", () => {
    render(<OrgProactivity org={org()} />);
    const card = (name: string) => within(screen.getByRole("region", { name }));
    expect(card("Daily briefing & suggestions").getByText("Platform work")).toBeVisible();
    expect(card("Allow read-only monitoring routines").queryByText("Platform work")).toBeNull();
  });

  it("explains fixed attribution and the separate proactivity model", () => {
    render(<OrgProactivity org={org()} />);
    expect(screen.getByText(/Suggestions use a dedicated model/)).toBeVisible();
    expect(screen.getByText(/monitoring uses its selected agent/)).toBeVisible();
  });

  it("discards a welcome-message draft without saving it", async () => {
    state.held = [Perm.orgSettings];
    render(<OrgProactivity org={org()} />);
    const toggle = screen.getByRole("switch", { name: "Welcome message in chat apps" });
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(toggle).not.toBeChecked();
    expect(screen.queryByText("You have unsaved changes")).toBeNull();
    expect(state.setWelcomeDm).not.toHaveBeenCalled();
  });

  it("discards local settings without updating the organization", async () => {
    render(<OrgProactivity org={org(ON)} />);
    const limit = screen.getByLabelText("Limit per person (USD a month)");
    await userEvent.clear(limit);
    await userEvent.type(limit, "25");
    expect(screen.getByRole("status")).toHaveTextContent("You have unsaved changes");
    await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(limit).toHaveValue("1");
    expect(screen.queryByText("You have unsaved changes")).toBeNull();
    expect(state.setProactivity).not.toHaveBeenCalled();
  });

  it("turns on without a model and says the suggestions wait for one", async () => {
    render(<OrgProactivity org={org()} />);
    const nightly = screen.getByRole("switch", { name: "Daily briefing & suggestions" });
    expect(nightly).not.toBeChecked();
    expect(screen.getByRole("group", { name: "Model" })).toBeVisible();

    await userEvent.click(nightly);
    expect(nightly).toBeChecked();
    expect(screen.getByText(/they wait for a model/)).toBeVisible();
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({ proactive_enabled: true, proactive_model_profile_id: null }),
    );
  });

  it("does not offer known non-chat profiles for proactive text work", async () => {
    state.profiles.push({
      id: "voice",
      label: "Voice",
      provider: "openai",
      model: "gpt-4o-mini-tts",
      chat_capable: false,
      secret_id: "key-1",
      params: {},
      fallback_profile_ids: [],
    });
    render(<OrgProactivity org={org(ON)} />);
    expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent("claude-haiku");
    // The voice model's provider has nothing else to offer, so it is not a choice.
    await userEvent.click(screen.getByRole("combobox", { name: "Provider" }));
    expect(screen.getByRole("option", { name: "Anthropic" })).toBeVisible();
    expect(screen.queryByRole("option", { name: /openai/i })).toBeNull();
  });

  it("marks an already selected non-chat profile and explains why it cannot run", async () => {
    state.profiles.push({
      id: "voice",
      label: "Voice",
      provider: "openai",
      model: "gpt-4o-mini-tts",
      chat_capable: false,
      secret_id: "key-1",
      params: {},
      fallback_profile_ids: [],
    });
    render(<OrgProactivity org={org({ ...ON, proactive_model_profile_id: "voice" })} />);
    expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent("gpt-4o-mini-tts");
    expect(screen.getByRole("alert")).toHaveTextContent("gpt-4o-mini-tts");
  });

  it("lets a budget manager choose saved models without model-management controls", () => {
    state.held = [Perm.budgetsManage];
    render(<OrgProactivity org={org(ON)} />);
    // Provider and Model choose among the saved models; no key, no adding.
    expect(screen.getByRole("combobox", { name: "Model" })).toHaveTextContent("claude-haiku");
    expect(screen.queryByRole("combobox", { name: "Key" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add model" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove Haiku/ })).toBeNull();
  });

  it("creates and selects a model through the Builder picker before saving proactivity", async () => {
    state.held = [Perm.budgetsManage, Perm.modelsManage];
    render(<OrgProactivity org={org(ON)} />);
    expect(screen.getByRole("combobox", { name: "Provider" })).toHaveTextContent("Anthropic");
    await userEvent.click(
      screen.getByRole("button", { name: "Connection settings · Anthropic · Default API" }),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "Key" }));
    await userEvent.click(screen.getByRole("option", { name: /Anthropic backup/ }));
    // Picking the model is the choice: it saves without an "Add model" to press.
    await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "claude-next");
    await userEvent.click(screen.getByRole("option", { name: /^Use claude-next/ }));
    expect(screen.queryByRole("button", { name: "Add model" })).toBeNull();
    await waitFor(() =>
      expect(state.createModel).toHaveBeenCalledWith(
        expect.objectContaining({
          provider: "anthropic",
          model: "claude-next",
          secret_id: "key-2",
        }),
      ),
    );
    expect(state.setProactivity).not.toHaveBeenCalled();
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({ proactive_model_profile_id: "mp-new" }),
    );
  });

  it.each(["success", "failure"])(
    "waits for profile creation before saving settings (%s)",
    async (outcome) => {
      state.held = [Perm.budgetsManage, Perm.modelsManage];
      const creation = Promise.withResolvers<ModelProfile>();
      state.createModel.mockReturnValueOnce(creation.promise);
      const first = state.profiles[0]!;
      render(<OrgProactivity org={org(ON)} />);
      await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "0");
      await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
      await userEvent.type(screen.getByPlaceholderText("Search models…"), "claude-next");
      await userEvent.click(screen.getByRole("option", { name: /^Use claude-next/ }));
      expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
      expect(state.setProactivity).not.toHaveBeenCalled();
      await act(async () => {
        if (outcome === "success") creation.resolve({ ...first, id: "created-profile" });
        else creation.reject(new Error("Creation failed"));
        await creation.promise.catch(() => undefined);
      });
      expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
      await userEvent.click(screen.getByRole("button", { name: "Save" }));
      expect(state.setProactivity).toHaveBeenCalledWith(
        "o1",
        expect.objectContaining({
          proactive_model_profile_id: outcome === "success" ? "created-profile" : "mp-1",
        }),
      );
    },
  );

  it.each(["o1", "o2"])(
    "keeps a newer stored model in organization %s after late creation",
    async (targetOrg) => {
      state.held = [Perm.budgetsManage, Perm.modelsManage];
      const creation = Promise.withResolvers<ModelProfile>();
      state.createModel.mockReturnValueOnce(creation.promise);
      const first = state.profiles[0]!;
      const { rerender } = render(<OrgProactivity org={org(ON)} />);
      await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
      await userEvent.type(screen.getByPlaceholderText("Search models…"), "claude-next");
      await userEvent.click(screen.getByRole("option", { name: /^Use claude-next/ }));
      expect(state.createModel).toHaveBeenCalled();

      state.profiles = [{ ...first, id: "mp-2", label: "Second organization model" }];
      state.tenantId = targetOrg;
      rerender(
        <OrgProactivity org={org({ ...ON, id: targetOrg, proactive_model_profile_id: "mp-2" })} />,
      );
      await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "0");
      await act(async () => {
        creation.resolve({ ...first, id: "late-first-organization" });
        await creation.promise;
      });
      await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
      expect(state.setProactivity).toHaveBeenCalledWith(
        targetOrg,
        expect.objectContaining({ proactive_model_profile_id: "mp-2" }),
      );
    },
  );

  it.each([
    { choices: ["Second"], expected: "mp-2" },
    { choices: ["Haiku"], expected: "mp-1" },
    { choices: ["Second", "Haiku"], expected: "mp-1" },
  ])(
    "keeps the newer saved choice $choices when creation finishes",
    async ({ choices, expected }) => {
      state.held = [Perm.budgetsManage, Perm.modelsManage];
      const first = state.profiles[0]!;
      state.profiles.push({ ...first, id: "mp-2", label: "Second" });
      const creation = Promise.withResolvers<ModelProfile>();
      state.createModel.mockReturnValueOnce(creation.promise);
      render(<OrgProactivity org={org(ON)} />);
      await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
      await userEvent.type(screen.getByPlaceholderText("Search models…"), "claude-next");
      await userEvent.click(screen.getByRole("option", { name: /^Use claude-next/ }));
      await userEvent.click(screen.getByText(/^Use a saved model/));
      for (const choice of choices)
        await userEvent.click(screen.getByRole("radio", { name: choice }));
      await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "0");
      await act(async () => {
        creation.resolve({ ...first, id: "late-created" });
        await creation.promise;
      });
      await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
      expect(state.setProactivity).toHaveBeenCalledWith(
        "o1",
        expect.objectContaining({ proactive_model_profile_id: expected }),
      );
    },
  );

  it("keeps a valid creation when saved-profile metadata arrives without a newer choice", async () => {
    state.held = [Perm.budgetsManage, Perm.modelsManage];
    const first = state.profiles[0]!;
    state.profiles = [];
    const creation = Promise.withResolvers<ModelProfile>();
    state.createModel.mockReturnValueOnce(creation.promise);
    const { rerender } = render(<OrgProactivity org={org(ON)} />);
    await userEvent.click(screen.getByRole("combobox", { name: "Key" }));
    await userEvent.click(screen.getByRole("option", { name: /1234/ }));
    await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
    await userEvent.type(screen.getByPlaceholderText("Search models…"), "claude-next");
    await userEvent.click(screen.getByRole("option", { name: /^Use claude-next/ }));
    state.profiles = [first];
    rerender(<OrgProactivity org={org(ON)} />);
    await act(async () => {
      creation.resolve({ ...first, id: "new-profile" });
      await creation.promise;
    });
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({ proactive_model_profile_id: "new-profile" }),
    );
  });

  it("resets local edits when another organization has identical saved settings", async () => {
    const { rerender } = render(<OrgProactivity org={org()} />);
    await userEvent.click(screen.getByRole("switch", { name: "Daily briefing & suggestions" }));
    state.tenantId = "o2";
    rerender(<OrgProactivity org={org({ id: "o2" })} />);
    expect(screen.getByRole("switch", { name: "Daily briefing & suggestions" })).not.toBeChecked();
  });

  it("saves the whole schedule: model, limit, days, when and the hour", async () => {
    render(<OrgProactivity org={org(ON)} />);
    const days = screen.getByRole("group", { name: "Days" });
    // Friday off, Saturday on.
    await userEvent.click(within(days).getAllByRole("button")[4]!);
    await userEvent.click(within(days).getAllByRole("button")[5]!);
    await userEvent.clear(screen.getByLabelText("Limit per person (USD a month)"));
    await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "2");
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    expect(state.setProactivity).toHaveBeenCalledWith("o1", {
      proactive_enabled: true,
      proactive_model_profile_id: "mp-1",
      proactive_limit_usd: "2",
      monetary_inputs: { proactive_limit_usd: { amount: "2", currency: "USD" } },
      proactive_days: [1, 2, 3, 4, 6],
      proactive_hour: 5,
      proactive_timing: "fixed",
      proactive_watches_enabled: false,
      proactive_watch_min_minutes: 60,
    });
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Background settings saved"));
  });

  it("keeps suggestions on without a model when saving something else", async () => {
    render(<OrgProactivity org={org({ ...ON, proactive_model_profile_id: null })} />);
    expect(screen.getByRole("switch", { name: "Daily briefing & suggestions" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Daily briefing & suggestions" })).toBeEnabled();
    await userEvent.click(
      screen.getByRole("switch", { name: "Allow read-only monitoring routines" }),
    );
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({
        proactive_enabled: true,
        proactive_model_profile_id: null,
      }),
    );
  });

  it("enables monitoring without a conversation-suggestions model", async () => {
    render(<OrgProactivity org={org()} />);
    await userEvent.click(
      screen.getByRole("switch", { name: "Allow read-only monitoring routines" }),
    );
    // Monitoring uses its own agent; the shared budget and digest timing remain editable.
    expect(screen.getByRole("combobox", { name: "Model" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Days" })).toBeVisible();
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({
        proactive_enabled: false,
        proactive_watches_enabled: true,
        proactive_model_profile_id: null,
      }),
    );
  });

  it("turns watches on with how often at most", async () => {
    render(<OrgProactivity org={org({ proactive_model_profile_id: "mp-1" })} />);
    await userEvent.click(
      screen.getByRole("switch", { name: "Allow read-only monitoring routines" }),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "Minimum check interval" }));
    await userEvent.click(await screen.findByRole("option", { name: "Every 3 hours" }));
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({
        proactive_enabled: false,
        proactive_watches_enabled: true,
        proactive_watch_min_minutes: 180,
      }),
    );
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Background settings saved"));
  });

  it("shows the floor already saved", () => {
    render(
      <OrgProactivity
        org={org({
          proactive_model_profile_id: "mp-1",
          proactive_watches_enabled: true,
          proactive_watch_min_minutes: 1440,
        })}
      />,
    );
    expect(screen.getByRole("combobox", { name: "Minimum check interval" })).toHaveTextContent(
      "Daily",
    );
  });

  it("is turned on with a model from the organization's, before work, at seven", async () => {
    render(<OrgProactivity org={org()} />);
    await userEvent.click(screen.getByRole("combobox", { name: "Model" }));
    await userEvent.click(await screen.findByRole("option", { name: /claude-haiku/ }));
    await userEvent.click(screen.getByRole("switch", { name: "Daily briefing & suggestions" }));
    await userEvent.click(screen.getByRole("combobox", { name: "When" }));
    await userEvent.click(
      await screen.findByRole("option", { name: "An hour before their working hours" }),
    );
    await userEvent.click(screen.getByRole("combobox", { name: "Hour" }));
    await userEvent.click(await screen.findByRole("option", { name: "07:00" }));
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    expect(state.setProactivity).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({
        proactive_enabled: true,
        proactive_model_profile_id: "mp-1",
        proactive_timing: "before_work",
        proactive_hour: 7,
      }),
    );
  });

  it("keeps at least one day: the last one cannot be turned off", () => {
    render(<OrgProactivity org={org({ ...ON, proactive_days: [3] })} />);
    const days = within(screen.getByRole("group", { name: "Days" })).getAllByRole("button");

    expect(days[2]).toBeDisabled();
    expect(days[0]).toBeEnabled();
  });

  it("says when the hour is only for people without working hours", async () => {
    render(<OrgProactivity org={org({ ...ON, proactive_timing: "before_work" })} />);
    expect(screen.getByText(/whose profile states no working hours/)).toBeInTheDocument();
  });

  it("refuses a limit that is not an amount, and turning it off says so", async () => {
    render(<OrgProactivity org={org(ON)} />);
    await userEvent.clear(screen.getByLabelText("Limit per person (USD a month)"));
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    expect(screen.getByText("Enter a non-negative amount.")).toBeVisible();

    await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "1");
    await userEvent.click(screen.getByRole("switch", { name: "Daily briefing & suggestions" }));
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Background features are off"));
  });

  it("puts the server's refusal under the field it names", async () => {
    refusal.value = { fields: { proactive_model_profile_id: "Not one of yours" }, toast: null };
    state.setProactivity.mockRejectedValue(new Error("400"));
    render(<OrgProactivity org={org({ ...ON, proactive_hour: 6 })} />);
    await userEvent.click(screen.getByRole("switch", { name: "Daily briefing & suggestions" }));
    await userEvent.click(screen.getByRole("switch", { name: "Daily briefing & suggestions" }));
    await userEvent.clear(screen.getByLabelText("Limit per person (USD a month)"));
    await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "3");
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    expect(await screen.findByText("Not one of yours")).toBeVisible();
  });

  it("toasts a refusal that names no field", async () => {
    refusal.value = { fields: {}, toast: "Server down" };
    state.setProactivity.mockRejectedValue(new Error("500"));
    render(<OrgProactivity org={org(ON)} />);
    await userEvent.type(screen.getByLabelText("Limit per person (USD a month)"), "0");
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]!);

    await waitFor(() => expect(toastError).toHaveBeenCalledWith("Server down"));
  });

  it("greets in the organization's words, and an empty message is the built-in one", async () => {
    render(<OrgProactivity org={org()} />);
    await userEvent.click(screen.getByRole("switch", { name: "Welcome message in chat apps" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(state.setWelcomeDm).toHaveBeenLastCalledWith("o1", {
      welcome_dm_enabled: true,
      welcome_dm_text: null,
    });

    await userEvent.type(screen.getByLabelText("Message"), "  Hi from the team  ");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(state.setWelcomeDm).toHaveBeenLastCalledWith("o1", {
      welcome_dm_enabled: true,
      welcome_dm_text: "Hi from the team",
    });
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Welcome message saved"));
  });

  it("puts a refused greeting under its field, and toasts anything else", async () => {
    refusal.value = { fields: { welcome_dm_text: "Too long" }, toast: "Also this" };
    state.setWelcomeDm.mockRejectedValue(new Error("400"));
    render(<OrgProactivity org={org({ welcome_dm_enabled: true, welcome_dm_text: "Hi" })} />);
    await userEvent.type(screen.getByLabelText("Message"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Too long")).toBeVisible();
    expect(toastError).toHaveBeenCalledWith("Also this");
  });

  it("says nothing more than the field when that is all the refusal named", async () => {
    refusal.value = { fields: { welcome_dm_text: "Too long" }, toast: null };
    state.setWelcomeDm.mockRejectedValue(new Error("400"));
    render(<OrgProactivity org={org({ welcome_dm_enabled: true, welcome_dm_text: "Hi" })} />);
    await userEvent.type(screen.getByLabelText("Message"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Too long")).toBeVisible();
    expect(toastError).not.toHaveBeenCalled();
  });
});

it("shows individual feature switches without a parent group and expands their settings", async () => {
  const { rerender } = render(<OrgProactivity org={org(ON)} collapsible />);
  const briefing = screen.getByRole("button", { name: "Daily briefing & suggestions" });
  expect(briefing).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByRole("switch", { name: "Daily briefing & suggestions" })).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Assistant suggestions and monitoring" }),
  ).not.toBeInTheDocument();
  await userEvent.click(briefing);
  expect(briefing).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByLabelText("Limit per person (USD a month)")).toBeVisible();
  await userEvent.click(briefing);
  expect(briefing).toHaveAttribute("aria-expanded", "false");
  rerender(<OrgProactivity org={org(ON)} collapsible defaultOpen />);
  expect(briefing).toHaveAttribute("aria-expanded", "true");
});
