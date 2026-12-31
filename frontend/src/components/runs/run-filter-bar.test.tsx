import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { DEFAULT_RUN_FILTERS, RunFilterBar } from "./run-filter-bar";

/**
 * Who is offered which filter.
 *
 * The agent and version selects fill their options from `/agents`, which takes
 * `agents:view` - rendered for a caller without it, they would be menus whose
 * request 403s. The person select's options are the member list, which any
 * member may read, so its gate is only having an organization to ask about.
 * The narrowing behaviour itself is proven through the tab's tests, where the
 * values reach `useRuns`.
 */

const perm = vi.hoisted(() => ({ agentsView: true, configuration: true }));
const versionsQuery = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-agent-card", () => ({
  useAgentCard: () => ({ data: { can_view_configuration: perm.configuration } }),
}));
beforeEach(() => {
  perm.configuration = true;
  versionsQuery.mockClear();
});
const org = vi.hoisted(() => ({ activeOrgId: "org-1" as string | null }));
const groups = vi.hoisted(() => ({ value: [] as { id: string; name: string; icon: null }[] }));
const usageQuery = vi.hoisted(() => vi.fn());

vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (p: string) => p !== "agents:view" || perm.agentsView }),
  useAgents: () => ({
    agents: [{ id: "agent-1", slug: "support-agent", name: "Support agent" }],
    isLoading: false,
  }),
  useAgentVersions: () => ({ versions: [{ id: "ver-1", version: 1 }], isLoading: false }),
  useAllAgentVersions: (agentId: string | null) => {
    versionsQuery(agentId);
    return { versions: [{ id: "ver-1", version: 1 }], isLoading: false };
  },
  useMembers: () => ({ members: [] }),
  useGroups: () => ({ groups: groups.value, isLoading: false }),
  // The model facet's vocabulary is the window's own labels; an empty window
  // renders no select at all, which is what these gate specs expect.
  useUsageStats: (...args: unknown[]) => {
    usageQuery(...args);
    return { usage: usage.value, isLoading: false, isStale: false, error: null };
  },
}));

const PERIOD = { preset: "30d", from: "2026-07-16", to: "2026-08-14" } as const;

/** What the window recorded, which is where the model facet's options come from. */
const usage: { value: { by_model: { model_label: string | null; runs: number }[] } | null } = {
  value: null,
};
vi.mock("@/stores", () => ({
  useOrgStore: (selector: (state: { activeOrgId: string | null }) => unknown) => selector(org),
}));

function renderBar(
  agentId: string | null = "agent-1",
  filters = DEFAULT_RUN_FILTERS,
  onChange = vi.fn(),
  onAgentChange = vi.fn(),
) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <RunFilterBar
        filters={filters}
        period={PERIOD}
        onChange={onChange}
        agentId={agentId}
        onAgentChange={onAgentChange}
      />
    </NextIntlClientProvider>,
  );
}

describe("the filter bar's gates", () => {
  it("offers every filter to a caller who may fill them all", () => {
    perm.agentsView = true;
    org.activeOrgId = "org-1";
    renderBar();

    for (const name of ["Status", "Surface", "Kind", "Rating", "Agent", "Person", "Version"]) {
      expect(screen.getByRole("combobox", { name })).toBeVisible();
    }
  });

  it("withholds the agent and version selects without agents:view", () => {
    perm.agentsView = false;
    org.activeOrgId = "org-1";
    renderBar();

    expect(screen.queryByRole("combobox", { name: "Agent" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Version" })).toBeNull();
    expect(screen.getByRole("combobox", { name: "Status" })).toBeVisible();
  });

  it("withholds the person select with no organization to list members of", () => {
    perm.agentsView = true;
    org.activeOrgId = null;
    renderBar();

    expect(screen.queryByRole("combobox", { name: "Person" })).toBeNull();
  });

  it("withholds the version select when no agent narrows the history", () => {
    perm.agentsView = true;
    org.activeOrgId = "org-1";
    renderBar(null);

    expect(screen.queryByRole("combobox", { name: "Version" })).toBeNull();
  });
});

describe("the model facet", () => {
  it("offers the labels the window actually recorded, not the model catalog", async () => {
    // A run stores the label it ran with, and a profile that has since been
    // renamed or deleted still has runs behind it - so the vocabulary is the
    // window's own, which is what makes the dashboard's bar and this facet the
    // same set.
    usage.value = {
      by_model: [
        { model_label: "gpt-4o-mini", runs: 3 },
        { model_label: "claude-sonnet-5", runs: 2 },
        // The same model through another provider.
        { model_label: "gpt-4o-mini", runs: 1 },
        // A run that recorded no label cannot be asked for by one: the filter
        // matches the column, and "not recorded" is its absence.
        { model_label: null, runs: 1 },
      ],
    };
    renderBar();

    await userEvent.click(screen.getByRole("combobox", { name: "Model" }));

    expect(await screen.findByRole("option", { name: "gpt-4o-mini" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "claude-sonnet-5" })).toBeInTheDocument();
    expect(screen.getAllByRole("option")).toHaveLength(3);
  });

  it("is not rendered for a window with nothing to choose between", () => {
    // One model, or none: a facet whose only choice is the set you already have.
    usage.value = { by_model: [{ model_label: "gpt-4o-mini", runs: 3 }] };
    renderBar();

    expect(screen.queryByRole("combobox", { name: "Model" })).toBeNull();
  });

  it("keeps a model the window has no runs of, when a link narrowed to it", async () => {
    // A card links here with `?model=`; if the window since moved past those
    // runs the facet still has to say what it is showing - and be clearable.
    usage.value = { by_model: [{ model_label: "gpt-4o-mini", runs: 3 }] };
    renderBar("agent-1", { ...DEFAULT_RUN_FILTERS, model: "claude-sonnet-5" });

    await userEvent.click(screen.getByRole("combobox", { name: "Model" }));

    expect(await screen.findByRole("option", { name: "claude-sonnet-5" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Any model" })).toBeInTheDocument();
  });
});

describe("the group filter", () => {
  const SALES = { id: "group-1", name: "Sales", icon: null };
  beforeEach(() => {
    groups.value = [];
  });

  it("is offered only where the organization has groups", () => {
    renderBar();

    expect(screen.queryByRole("combobox", { name: "Group" })).toBeNull();
  });

  it("narrows to one group and back to everybody", async () => {
    groups.value = [SALES];
    const onChange = vi.fn();
    renderBar(null, { ...DEFAULT_RUN_FILTERS, status: "failed" }, onChange);

    await userEvent.click(screen.getByRole("combobox", { name: "Group" }));
    await userEvent.click(screen.getByRole("option", { name: "Sales" }));
    const narrowed = { ...DEFAULT_RUN_FILTERS, status: "failed", groupId: "group-1" } as const;
    expect(onChange).toHaveBeenLastCalledWith(narrowed);

    cleanup();
    renderBar(null, narrowed, onChange);
    await userEvent.click(screen.getByRole("combobox", { name: "Group" }));
    await userEvent.click(screen.getByRole("option", { name: "Every group" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...narrowed, groupId: "all" });
  });

  it("offers the models that group's runs used", () => {
    renderBar(null, { ...DEFAULT_RUN_FILTERS, groupId: "group-1" });

    expect(usageQuery).toHaveBeenLastCalledWith(
      { from: PERIOD.from, to: PERIOD.to },
      { filter: { groupId: "group-1" } },
    );
  });
});

describe("the kind filter", () => {
  it("narrows to voice calls", async () => {
    perm.agentsView = true;
    org.activeOrgId = "org-1";
    const onChange = vi.fn();
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <RunFilterBar
          filters={DEFAULT_RUN_FILTERS}
          period={PERIOD}
          onChange={onChange}
          agentId={null}
          onAgentChange={vi.fn()}
        />
      </NextIntlClientProvider>,
    );
    await userEvent.click(screen.getByRole("combobox", { name: "Kind" }));
    expect(screen.getByRole("option", { name: "Any kind" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Text" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "Voice calls" }));
    expect(onChange).toHaveBeenCalledWith({ ...DEFAULT_RUN_FILTERS, modality: "voice" });
  });
});

describe("the surface filter", () => {
  const surfaceFilter = () => screen.getByRole("combobox", { name: "Surface" });

  it("offers an agent's work on its own under two names, and none for both", async () => {
    renderBar();
    await userEvent.click(surfaceFilter());

    expect(screen.getByRole("option", { name: "Watch check" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Channel reply" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Proactive|, / })).toBeNull();
  });

  it("says what an older link holds that narrowed to all of it", () => {
    renderBar("agent-1", { ...DEFAULT_RUN_FILTERS, surface: "proactive" });

    expect(surfaceFilter()).toHaveTextContent("Watch check, Channel reply, Platform work");
  });
});

describe("the source filter", () => {
  it("takes off the kind of platform work together with its source", async () => {
    const onChange = vi.fn();
    const filters = { ...DEFAULT_RUN_FILTERS, source: "platform_work", work: "other" } as const;
    renderBar("agent-1", filters, onChange);

    await userEvent.click(screen.getByRole("combobox", { name: "Source" }));
    await userEvent.click(screen.getByRole("option", { name: "Agent work" }));

    expect(onChange).toHaveBeenCalledWith({ ...DEFAULT_RUN_FILTERS, source: "conversation" });
  });
});

describe("test runs (#2074)", () => {
  it("hides or keeps only the Builder's test runs", async () => {
    const onChange = vi.fn();
    renderBar("agent-1", DEFAULT_RUN_FILTERS, onChange);

    await userEvent.click(screen.getByRole("combobox", { name: "Test runs" }));
    await userEvent.click(await screen.findByRole("option", { name: "Only test runs" }));

    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ test: "only" }));
  });
});

it("lets go of the agent for a kind of model call, which belongs to none", async () => {
  const onChange = vi.fn();
  const onAgentChange = vi.fn();
  renderBar("agent-1", { ...DEFAULT_RUN_FILTERS, test: "only" }, onChange, onAgentChange);

  await userEvent.click(screen.getByRole("combobox", { name: "Type" }));
  await userEvent.click(await screen.findByRole("option", { name: "Page recognition" }));

  expect(onAgentChange).toHaveBeenCalledExactlyOnceWith(null);
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ ...DEFAULT_RUN_FILTERS, type: "vision" });
});
