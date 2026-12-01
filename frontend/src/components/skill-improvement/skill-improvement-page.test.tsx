import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { checkAgent, skillCheck, skillSession } from "@/test-utils/skill-improvement";
import type { SkillContinuationEstimate } from "@/types/skill-improvement";

const checkAgentRunning = () => checkAgent("Support", "running");
const END = "End without changes";
import { SkillImprovementPage } from "./skill-improvement-page";

const state = vi.hoisted(() => ({
  step: null as string | null,
  runsView: true,
  permissionsLoaded: true,
  permissionsError: null as Error | null,
  permissionsRefetch: vi.fn(),
  canEdit: true,
  session: null as unknown,
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(state.step === null ? {} : { step: state.step }),
  usePathname: () => "/skills/k1/improve/s1",
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: () => state.runsView,
    isLoaded: state.permissionsLoaded,
    error: state.permissionsError,
    refetch: state.permissionsRefetch,
  }),
}));
vi.mock("@/hooks/use-organizations", async (original) => ({
  ...(await original<typeof import("@/hooks/use-organizations")>()),
  useOrganizationList: () => ({ data: [] }),
}));
vi.mock("./skill-understand", () => ({ SkillUnderstand: () => <p>understand</p> }));
vi.mock("@/components/improvement/attempt-changes", () => ({
  AttemptChanges: () => <p>attempt changes</p>,
}));
vi.mock("@/components/improvement/tried-changes", () => ({
  TriedChanges: () => <p>tried changes</p>,
  AcceptedChanges: () => <p>measured changes</p>,
}));
vi.mock("./skill-start", () => ({ SkillStart: () => <p>start a session</p> }));
vi.mock("./check-again", () => ({ CheckAgain: () => <p>check again</p> }));
vi.mock("@/components/improvement/next-step", () => ({
  NextStep: ({ detail }: { detail?: (quote: SkillContinuationEstimate) => ReactNode }) => (
    <div>
      {detail?.({
        mode: "next_step",
        number: 1,
        total_usd: "0.10",
        budget_usd: "1.00",
        affordable: true,
        candidate_hash: "h",
        check_estimate: { ...skillCheck(), agents: [checkAgent("Support", "queued")] },
      })}
    </div>
  ),
}));

const SEARCH = {
  budget_usd: "3",
  cost_usd: "0.38",
  grading_model_profile_id: null,
  max_variants: 3,
  per_generation: 2,
  patience: 1,
  questions: 12,
  generation: 1,
  tried: 3,
  pending: 0,
  seed_score: 0,
  best_score: 1,
  stop_reason: null,
  chosen_variant_id: "v1",
  agent_id: "a1",
  agent_name: "Support",
  agent_version: 2,
  top: [
    {
      id: "v1",
      generation: 1,
      parent_id: null,
      status: "scored" as const,
      train_score: 1,
      cases_scored: 12,
      cases_passed: 12,
      cost_usd: "0.12",
      rationale: "",
      content: "a",
    },
    {
      id: "v2",
      generation: 1,
      parent_id: null,
      status: "scored" as const,
      train_score: 0.9,
      cases_scored: 12,
      cases_passed: 11,
      cost_usd: "0.12",
      rationale: "",
      content: "b",
    },
  ],
};

function serve() {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    if (path === "/skills/k1")
      return {
        id: "k1",
        name: "returns-policy",
        description: "Returns.",
        content: "",
        category: null,
        version: 12,
        latest_version_id: "m12",
        can_edit: state.canEdit,
        visibility: "org",
        owner_user_id: null,
      };
    if (path === "/skills/k1/improvements/s1") {
      if (state.session instanceof Error) throw state.session;
      return state.session;
    }
    throw new ApiError(404, "None");
  });
}

function mount(sessionId = "s1") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<SkillImprovementPage skillId="k1" sessionId={sessionId} forkId={null} />, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  state.step = null;
  state.runsView = true;
  state.permissionsLoaded = true;
  state.permissionsError = null;
  state.canEdit = true;
  state.session = skillSession();
  serve();
});

describe("SkillImprovementPage", () => {
  it("shows each agent's result and leads on to the decision", async () => {
    state.step = "result";
    mount();

    expect(await screen.findByText("Impact on agents")).toBeVisible();
    expect(await screen.findByRole("button", { name: "Details of Support" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Decide what to do" }));

    expect(
      await screen.findByRole("button", { name: "Apply as the next version of main" }),
    ).toBeVisible();
  });

  it("follows the line's check while it runs", async () => {
    state.step = "check";
    state.session = skillSession({
      check: skillCheck({ verdict: null, agents: [checkAgentRunning()], finished_at: null }),
    });
    mount();

    expect(await screen.findByText("Checking each agent")).toBeVisible();
    expect(await screen.findByText("Checking")).toBeVisible();
    expect(screen.getByText("Line: main")).toBeVisible();
  });

  it("waits for the check before naming any result", async () => {
    state.step = "check";
    state.session = skillSession({ check: null });
    mount();

    expect(await screen.findByText(/has not started yet/)).toBeVisible();
  });

  it("draws Understand and the tried changes from the shared steps", async () => {
    state.step = "understand";
    mount();
    expect(await screen.findByText("understand")).toBeVisible();
  });

  it("shows the changes a finished attempt tried", async () => {
    state.step = "changes";
    mount();
    expect(await screen.findByText("tried changes")).toBeVisible();
  });

  it("withholds the tried changes when an earlier attempt's text is hidden", async () => {
    state.step = "changes";
    const session = skillSession({ mode: "search" });
    state.session = {
      ...session,
      iterations: [{ ...session.iterations[0]!, text_hidden: true }],
    };
    mount();
    expect(
      await screen.findByText(/A search wrote this text from questions of an agent and a dataset/),
    ).toBeVisible();
    expect(screen.queryByText("tried changes")).toBeNull();
  });

  it("lets the person tick and reword at the Changes stop", async () => {
    state.session = skillSession({ status: "waiting", stage: "filtering" });
    mount();
    expect(await screen.findByText("attempt changes")).toBeVisible();
  });

  it("follows a search over the skill text while it runs", async () => {
    const session = skillSession({ status: "running", stage: "searching", mode: "search" });
    state.session = {
      ...session,
      iterations: [{ ...session.iterations[0]!, number: 1, variant_search: SEARCH }],
    };
    mount();

    expect(await screen.findByText(/Searching for a better skill text/)).toBeVisible();
    expect(screen.getByText("Scored with version 2 of Support, as published.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Bring to Changes instead" })).toBeNull();
  });

  it("offers another of the search's best variants at the Changes stop", async () => {
    const session = skillSession({ status: "waiting", stage: "filtering", mode: "search" });
    state.session = {
      ...session,
      iterations: [{ ...session.iterations[0]!, number: 1, variant_search: SEARCH }],
    };
    mount();

    expect(await screen.findByRole("button", { name: "Bring to Changes instead" })).toBeVisible();
    expect(screen.getByText("attempt changes")).toBeVisible();
  });

  it("withholds a search's text from a reader who may not run its agent and dataset", async () => {
    const session = skillSession({
      status: "waiting",
      stage: "filtering",
      mode: "search",
      text_hidden: true,
    });
    state.session = {
      ...session,
      iterations: [
        { ...session.iterations[0]!, number: 1, variant_search: { ...SEARCH, top: [] } },
      ],
    };
    mount();

    expect(
      await screen.findByText(/A search wrote this text from questions of an agent and a dataset/),
    ).toBeVisible();
    expect(screen.queryByText("attempt changes")).toBeNull();
    expect(screen.queryByRole("button", { name: "Bring to Changes instead" })).toBeNull();
  });

  it("withholds a search's checked text at the result too", async () => {
    state.step = "result";
    state.session = skillSession({ text_hidden: true });
    mount();

    expect(
      await screen.findByText(/A search wrote this text from questions of an agent and a dataset/),
    ).toBeVisible();
    expect(screen.queryByText("measured changes")).toBeNull();
  });

  it("keeps a closed session's result to read, with no decision left", async () => {
    state.step = "accept";
    state.session = skillSession({ status: "published", finished_at: "2026-11-02T11:00:00Z" });
    mount();

    expect(await screen.findByText(/This session is closed/)).toBeVisible();
  });

  it("names what accepting a skill's session did, not an agent's draft", async () => {
    state.step = "accept";
    state.session = skillSession({
      status: "accepted",
      outcome: "applied",
      finished_at: "2026-11-02T11:00:00Z",
    });
    mount();

    const line = await screen.findByRole("region", { name: "Session" });
    expect(within(line).getByRole("status")).toHaveTextContent("Applied");
    expect(screen.queryByText("Kept as draft")).toBeNull();
  });

  it("opens the start of a new session", async () => {
    mount("new");
    expect(await screen.findByText("start a session")).toBeVisible();
  });

  it("refuses a reader without runs, pointing back to the skill", async () => {
    state.runsView = false;
    mount();

    expect(await screen.findByRole("alert")).toHaveTextContent(/needs edit access/);
    expect(screen.getByRole("link", { name: "Open the skill" })).toHaveAttribute(
      "href",
      "/skills/k1",
    );
  });

  it("waits for the permission set before refusing", async () => {
    state.runsView = false;
    state.permissionsLoaded = false;
    mount();

    expect(await screen.findByText("returns-policy")).toBeVisible();
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText(/needs edit access/)).toBeNull();
  });

  it("says the permission read failed instead of refusing, and reads it again", async () => {
    state.runsView = false;
    state.permissionsLoaded = false;
    state.permissionsError = new Error("permissions unavailable");
    mount();

    expect(await screen.findByRole("alert")).toHaveTextContent("permissions unavailable");
    expect(screen.queryByText(/needs edit access/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.permissionsRefetch).toHaveBeenCalled();
  });

  it("refuses to start a session for a reader who may not edit the skill", async () => {
    state.canEdit = false;
    mount("new");

    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByText("start a session")).toBeNull();
  });

  it("says when the session cannot be read", async () => {
    state.session = new ApiError(500, "Gone", { error: { code: "INTERNAL", message: "Gone" } });
    mount();

    expect(await screen.findByText("Gone")).toBeVisible();
    state.session = skillSession();
    await userEvent.click(screen.getByRole("button", { name: "Try reading again" }));
    expect(await screen.findByText("Impact on agents")).toBeVisible();
  });

  it("reads an ended session through compact record tabs without wizard decisions", async () => {
    state.session = skillSession({ status: "rejected", best_iteration_id: null });
    mount();
    expect(await screen.findByRole("tab", { name: "Changes" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Previous step" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Decide what to do" })).toBeNull();
  });

  it("leaves a result with nothing to accept to improve further or end", async () => {
    state.step = "result";
    state.session = skillSession({
      status: "stopped",
      best_iteration_id: null,
      check: skillCheck({ verdict: "no_better", outcomes: ["improve_further", "discard"] }),
      outcomes: ["improve_further", "discard"],
    });
    mount();

    expect(await screen.findByText("Impact on agents")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Decide what to do" })).toBeNull();
    expect(screen.getByRole("button", { name: END })).toBeVisible();
  });

  it("shows a reader who may not edit the skill an open session with no decision", async () => {
    state.canEdit = false;
    state.step = "accept";
    mount();

    expect(await screen.findByText(/No agent got worse/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /Apply/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add test questions" })).toBeNull();
  });

  it("leaves a reader who may not edit the skill nothing to continue at the result", async () => {
    state.canEdit = false;
    state.step = "result";
    state.session = skillSession({ status: "stopped", best_iteration_id: null });
    mount();

    expect(await screen.findByText("Impact on agents")).toBeVisible();
    expect(screen.queryByRole("button", { name: END })).toBeNull();
  });

  it("names the agents the next check runs on at the Changes stop", async () => {
    state.session = skillSession({ status: "waiting", stage: "filtering" });
    mount();

    expect(await screen.findByText("It will be checked on 1 agent: Support.")).toBeVisible();
  });

  it("says Understand and Changes are still being written while the session runs", async () => {
    state.session = skillSession({ status: "running", stage: "analyzing", check: null });
    mount();
    expect(
      await screen.findByText(
        "Reading the answers that loaded this skill and were rated down or failed, and what in the skill they point to…",
      ),
    ).toBeVisible();

    cleanup();
    state.step = "changes";
    state.session = skillSession({ status: "running", stage: "drafting", check: null });
    mount();
    expect(await screen.findByText(/Writing the changes/)).toBeVisible();
  });

  it("says when the skill cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(
      new ApiError(500, "Down", { error: { code: "INTERNAL", message: "Down" } }),
    );
    mount();

    expect(await screen.findByText("Down")).toBeVisible();
  });

  it("offers Check again at a result its line moved past", async () => {
    state.step = "result";
    state.session = skillSession({ stale: true });
    mount();

    expect(await screen.findByText("check again")).toBeVisible();
  });

  it("offers a reader no Check again", async () => {
    state.canEdit = false;
    state.step = "result";
    state.session = skillSession({ stale: true });
    mount();

    expect(await screen.findByText("Impact on agents")).toBeVisible();
    expect(screen.queryByText("check again")).toBeNull();
  });

  it("says the line moved under the changes it stops at", async () => {
    state.session = skillSession({ status: "waiting", stage: "filtering", stale: true });
    mount();

    expect(await screen.findByText(/got a newer version since these changes/)).toBeVisible();
  });
});

it("allows retrying the initial skill read", async () => {
  vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("skill unavailable"));
  mount();
  expect(await screen.findByText("skill unavailable")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Impact on agents")).toBeVisible();
});

it("opens a finished skill's attempts without offering another decision", async () => {
  state.session = skillSession({ status: "accepted", outcome: "applied" });
  mount();
  const navigation = await screen.findByRole("tablist");
  expect(navigation).toBeVisible();
  expect(
    navigation.compareDocumentPosition(document.querySelector("[data-step-panel]")!) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  await userEvent.click(await screen.findByRole("tab", { name: "Attempts" }));
  expect(screen.getByRole("heading", { name: "Attempts" })).toBeVisible();
  expect(screen.getByText(/^Attempt 1:/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Decide what to do" })).toBeNull();
});

it("does not offer an empty attempt tab on a cancelled record", async () => {
  state.session = skillSession({ status: "cancelled", iterations: [], best_iteration_id: null });
  mount();
  expect(await screen.findByRole("tab", { name: "Result" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.queryByRole("tab", { name: "Attempts" })).toBeNull();
});

it("shows the exact checked skill content even when no suggestion batch was stored", async () => {
  const session = skillSession({ status: "accepted", outcome: "applied" });
  for (const round of session.iterations) round.batch_id = null;
  session.check!.candidate = {
    description: "Reviewed service policy",
    content: "Returns are accepted within 30 days.",
  };
  state.session = session;
  mount();
  expect(await screen.findByText("Skill checked in this session")).toBeVisible();
  expect(screen.getByText("Returns are accepted within 30 days.")).toBeVisible();
  expect(screen.getByText("Reviewed service policy")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Decide what to do" })).toBeNull();
});

it("keeps the skill reachable from a completed result without offering edit actions", async () => {
  state.session = skillSession({ status: "accepted", outcome: "applied" });
  state.canEdit = false;
  mount();
  expect(await screen.findByRole("link", { name: "Open the skill" })).toHaveAttribute(
    "href",
    "/skills/k1",
  );
  expect(screen.queryByRole("button", { name: "Decide what to do" })).toBeNull();
});
