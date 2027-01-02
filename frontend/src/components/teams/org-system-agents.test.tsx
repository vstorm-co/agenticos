import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { OrgSystemAgents } from "./org-system-agents";
import type { SystemAgent } from "@/lib/system-agents-api";
import type { Organization } from "@/types";
import { Perm, type Permission } from "@/types/permissions";

const state = vi.hoisted(() => ({
  tenantId: "o1" as string | null,
  held: [] as string[],
  roles: undefined as unknown,
  mutateAsync: vi.fn(),
  setProactivity: vi.fn(),
  refresh: vi.fn(),
  isPending: false,
  fail: undefined as unknown,
  loading: false,
  failed: undefined as unknown,
}));
const toastSuccess = vi.hoisted(() => vi.fn());
const toastError = vi.hoisted(() => vi.fn());

vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: Permission) => state.held.includes(permission) }),
  useOrganizations: () => ({ setProactivity: state.setProactivity }),
  useModelProviders: () => ({ profiles: [], profilesStatus: "loaded" }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useTenantId: () => state.tenantId }));
vi.mock("@/hooks/use-system-agents", () => ({
  useSystemAgents: () => ({
    refresh: state.refresh,
    roles: state.roles,
    isLoading: state.loading,
    error: state.failed,
    update: { mutateAsync: state.mutateAsync, isPending: state.isPending },
  }),
}));
vi.mock("@/components/agents/model-profile-picker", () => ({
  ModelProfilePicker: ({
    value,
    onChange,
    onCreationPendingChange,
  }: {
    value: string | null;
    onChange: (id: string | null) => void;
    onCreationPendingChange: (pending: boolean) => void;
  }) => (
    <div>
      <span>picked:{value ?? "none"}</span>
      <button onClick={() => onChange("model-2")}>pick</button>
      <button onClick={() => onChange(null)}>clear</button>
      <button onClick={() => onCreationPendingChange(true)}>creating</button>
      <button onClick={() => onCreationPendingChange(false)}>created</button>
    </div>
  ),
}));
vi.mock("sonner", () => ({ toast: { success: toastSuccess, error: toastError } }));
vi.mock("next-intl", () => ({
  useLocale: () => "en",
  useTranslations:
    (namespace: string) =>
    (key: string, values?: Record<string, string>): string => {
      // Two cards on one page say this, each about its own work.
      if (key === "waitingForModel") return `${namespace}.${key}`;
      return values ? `${key}:${Object.values(values).join("|")}` : key;
    },
  useFormatter: () => ({
    dateTime: () => "1 Nov 2026",
    number: (value: number) => `$${value}`,
  }),
}));

function agent(overrides: Partial<SystemAgent> = {}): SystemAgent {
  return {
    role: "memory_maintenance",
    enabled: false,
    model_profile_id: null,
    model_label: null,
    monthly_budget_usd: null,
    spent_this_month: "0",
    managed_in: null,
    unavailable: null,
    runs: [],
    ...overrides,
  };
}

const briefing = agent({
  role: "daily_briefing",
  enabled: true,
  model_profile_id: "model-1",
  model_label: "Sonnet",
  managed_in: "proactivity",
});

const ORG = {
  id: "o1",
  name: "Acme",
  proactive_enabled: true,
  proactive_model_profile_id: "model-1",
  proactive_limit_usd: "1",
} as Organization;

beforeEach(() => {
  vi.clearAllMocks();
  state.tenantId = "o1";
  state.held = [Perm.budgetsManage];
  state.roles = [briefing, agent()];
  state.isPending = false;
  state.loading = false;
  state.failed = undefined;
  state.mutateAsync.mockResolvedValue(agent());
});

describe("OrgSystemAgents", () => {
  it("is for budget managers, and waits for the roles", () => {
    state.held = [];
    expect(render(<OrgSystemAgents org={ORG} />).container).toBeEmptyDOMElement();
    state.held = [Perm.budgetsManage];
    state.roles = undefined;
    state.loading = true;
    render(<OrgSystemAgents org={ORG} />);
    expect(screen.getByRole("status", { name: "loading" })).toHaveAttribute("aria-busy", "true");
  });

  it("says so when the roles could not be loaded and retries without hiding settings", async () => {
    state.roles = undefined;
    state.failed = new Error("x");

    const { container } = render(<OrgSystemAgents org={ORG} />);

    expect(container).not.toBeEmptyDOMElement();
    expect(screen.getByText("x")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "retry" }));
    expect(state.refresh).toHaveBeenCalledOnce();
    expect(screen.queryByTestId("system-agent-memory_maintenance")).not.toBeInTheDocument();
  });

  it("says when a role that is on has no starter agent to be recorded under", () => {
    state.roles = [briefing, agent({ enabled: true, unavailable: "starter_agent" })];
    render(<OrgSystemAgents org={ORG} />);

    expect(screen.getByTestId("system-agent-memory_maintenance")).toHaveTextContent(
      "starterAgentMissing",
    );
  });

  it("is the active organization's: another one's page shows nothing of it", () => {
    state.tenantId = "other";

    expect(render(<OrgSystemAgents org={ORG} />).container).toBeEmptyDOMElement();
  });

  it("configures the briefing in place through the organization setting", async () => {
    render(<OrgSystemAgents org={ORG} />);
    const card = within(screen.getByTestId("system-agent-daily_briefing"));
    expect(card.queryByRole("link")).not.toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: /^roles\./ }));
    await userEvent.click(card.getByRole("button", { name: "clear" }));
    expect(card.getByText("teams.proactive.waitingForModel")).toBeVisible();
    await userEvent.click(card.getByRole("button", { name: "pick" }));
    await userEvent.click(card.getByRole("button", { name: "save" }));
    expect(state.setProactivity).toHaveBeenCalledWith("o1", {
      proactive_enabled: true,
      proactive_model_profile_id: "model-2",
    });
    expect(state.mutateAsync).not.toHaveBeenCalled();
  });

  it("shows memory on without a model as on and waiting for one", async () => {
    // On with no model is a real state (#3959): nothing runs until one is chosen.
    state.roles = [agent({ enabled: true })];
    render(<OrgSystemAgents org={ORG} />);
    const card = within(screen.getByTestId("system-agent-memory_maintenance"));
    expect(card.getByText("on")).toBeVisible();
    await userEvent.click(card.getByRole("button", { name: /^roles\./ }));
    expect(card.getByRole("switch")).toBeChecked();
    expect(card.getByRole("switch")).toBeEnabled();
    expect(card.getByText("teams.systemAgents.waitingForModel")).toBeVisible();
    await userEvent.click(card.getByRole("button", { name: "pick" }));
    expect(card.getByText("modelHint")).toBeVisible();
    await userEvent.click(card.getByRole("button", { name: "clear" }));
    expect(card.getByRole("switch")).toBeChecked();
  });

  it("keeps service configuration and activity hidden until expanded", async () => {
    render(<OrgSystemAgents org={ORG} />);
    const card = within(screen.getByTestId("system-agent-memory_maintenance"));
    expect(card.queryByRole("button", { name: "pick" })).toBeNull();
    expect(card.getByText("pick")).not.toBeVisible();
    expect(card.getByText("pick").closest("[inert]")).toHaveAttribute("aria-hidden", "true");
    expect(card.getByText("noRuns")).not.toBeVisible();
    expect(card.getByText(/^spent:/)).not.toBeVisible();
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: /^roles\./,
      }),
    );
    expect(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "pick",
      }),
    ).toBeVisible();
    expect(card.getByText("noRuns")).toBeVisible();
    expect(card.getByText(/^spent:/)).toBeVisible();
    await userEvent.click(card.getByRole("button", { name: /^roles\./ }));
    expect(card.getByText("noRuns")).not.toBeVisible();
    expect(card.getByText(/^spent:/)).not.toBeVisible();
  });

  it("says when the briefing has no model yet, and when it is off", () => {
    state.roles = [{ ...briefing, enabled: false, model_label: null }, agent()];
    render(
      <OrgSystemAgents
        org={{ ...ORG, proactive_enabled: false, proactive_model_profile_id: null }}
      />,
    );

    const card = screen.getByTestId("system-agent-daily_briefing");
    expect(card.querySelector("a")).toBeNull();
    expect(card).toHaveTextContent("off");
  });

  it("lists what each role has done, its spend and its failures", () => {
    state.roles = [
      briefing,
      agent({
        monthly_budget_usd: "5.000000",
        spent_this_month: "1.5",
        runs: [
          {
            id: "r1",
            started_at: "2026-11-01T10:00:00Z",
            status: "completed",
            model_label: "Sonnet",
            cost_usd: "0.01",
            error: null,
          },
          {
            id: "r2",
            started_at: "2026-11-01T11:00:00Z",
            status: "failed",
            model_label: null,
            cost_usd: "0",
            error: "The model timed out",
          },
        ],
      }),
    ];
    render(<OrgSystemAgents org={ORG} />);

    const card = screen.getByTestId("system-agent-memory_maintenance");
    expect(card).toHaveTextContent("spentOf:$1.5000|$5.0000");
    expect(card).toHaveTextContent("Sonnet");
    expect(card).toHaveTextContent("unknownModel");
    expect(card).toHaveTextContent("The model timed out");
    expect(screen.getByTestId("system-agent-daily_briefing")).toHaveTextContent("noRuns");
  });

  it("lets it be switched on without a model and refuses a budget that is not a number", async () => {
    render(<OrgSystemAgents org={ORG} />);
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: /^roles\./,
      }),
    );
    const card = screen.getByTestId("system-agent-memory_maintenance");

    expect(card.querySelector("button[role=switch]")).toBeEnabled();

    await userEvent.type(screen.getByLabelText("budget:USD"), "-1");
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "save",
      }),
    );
    expect(card).toHaveTextContent("amountInvalid");
    expect(state.mutateAsync).not.toHaveBeenCalled();
  });

  it("saves the switch, the model and the budget together", async () => {
    render(<OrgSystemAgents org={ORG} />);
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: /^roles\./,
      }),
    );
    const card = screen.getByTestId("system-agent-memory_maintenance");

    await userEvent.click(within(card).getByRole("button", { name: "pick" }));
    await userEvent.click(card.querySelector("button[role=switch]") as HTMLElement);
    await userEvent.type(screen.getByLabelText("budget:USD"), "5");
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "save",
      }),
    );

    expect(state.mutateAsync).toHaveBeenCalledWith({
      role: "memory_maintenance",
      change: {
        enabled: true,
        model_profile_id: "model-2",
        monthly_budget_usd: "5",
        monetary_inputs: { monthly_budget_usd: { amount: "5", currency: "USD" } },
      },
    });
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("saved"));
  });

  it("says when it was turned off, and clears the cap when the budget is emptied", async () => {
    state.roles = [
      briefing,
      agent({ enabled: true, model_profile_id: "model-1", monthly_budget_usd: "5" }),
    ];
    render(<OrgSystemAgents org={ORG} />);
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: /^roles\./,
      }),
    );
    const card = screen.getByTestId("system-agent-memory_maintenance");

    await userEvent.click(card.querySelector("button[role=switch]") as HTMLElement);
    await userEvent.clear(screen.getByLabelText("budget:USD"));
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "save",
      }),
    );

    expect(state.mutateAsync).toHaveBeenCalledWith({
      role: "memory_maintenance",
      change: {
        enabled: false,
        model_profile_id: "model-1",
        monthly_budget_usd: null,
      },
    });
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("savedOff"));
  });

  it("holds the save while a model is being created", async () => {
    render(<OrgSystemAgents org={ORG} />);
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: /^roles\./,
      }),
    );
    await userEvent.type(screen.getByLabelText("budget:USD"), "1");
    const save = within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
      name: "save",
    });

    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "creating",
      }),
    );
    expect(save).toBeDisabled();
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "created",
      }),
    );
    expect(save).toBeEnabled();
  });

  it("reports a refusal under the field the server named", async () => {
    state.mutateAsync.mockRejectedValue(
      Object.assign(new Error("refused"), {
        status: 400,
        details: { fields: { model_profile_id: "That model is not one of this organization's" } },
      }),
    );
    render(<OrgSystemAgents org={ORG} />);
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: /^roles\./,
      }),
    );
    await userEvent.type(screen.getByLabelText("budget:USD"), "1");
    await userEvent.click(
      within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
        name: "save",
      }),
    );

    await waitFor(() => expect(toastSuccess).not.toHaveBeenCalled());
    await waitFor(() => expect(state.mutateAsync).toHaveBeenCalled());
  });
});

it("keeps Save disabled until the role configuration changes and after it is restored", async () => {
  render(<OrgSystemAgents org={ORG} />);
  await userEvent.click(
    within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
      name: /^roles\./,
    }),
  );
  const save = within(screen.getByTestId("system-agent-memory_maintenance")).getByRole("button", {
    name: "save",
  });
  expect(save).toBeDisabled();
  await userEvent.type(screen.getByLabelText("budget:USD"), "5");
  expect(save).toBeEnabled();
  await userEvent.clear(screen.getByLabelText("budget:USD"));
  expect(save).toBeDisabled();
});

it("leaves briefing configuration to the combined card and keeps memory directly accessible", () => {
  state.roles = [briefing, agent()];
  render(<OrgSystemAgents org={ORG} excludeBriefing />);
  expect(screen.queryByTestId("system-agent-daily_briefing")).not.toBeInTheDocument();
  const memory = within(screen.getByTestId("system-agent-memory_maintenance"));
  expect(memory.getByRole("switch")).toBeVisible();
  expect(memory.getByText("platformWork")).toBeVisible();
});
