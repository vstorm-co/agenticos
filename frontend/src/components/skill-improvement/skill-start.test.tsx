import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { skillSession } from "@/test-utils/skill-improvement";
import { CurrencyProvider } from "@/components/providers/currency-provider";
import { SkillStart } from "./skill-start";

const push = vi.fn();
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push }),
}));
vi.mock("@/hooks/use-currencies", () => ({ useCurrencies: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-model-providers", () => ({
  useModelProviders: () => ({ profiles: [], profilesStatus: "success" }),
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const ESTIMATE = {
  line: { fork_id: null, name: "main" },
  base_version: { id: "m12", number: 12 },
  proposal_usd: "0.02",
  check_usd: "0.03",
  search_usd: "0",
  per_round_usd: "0.05",
  total_usd: "0.20",
  max_iterations: 3,
  evidence_runs: 12,
  usage_unknown: 4,
  agents: 2,
  hidden_agents: 1,
  estimated_minutes: 9,
  affordable: true,
  reason: null,
};

function mount(forkId: string | null = null, fromRun: string | null = null, withCurrency = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<SkillStart skillId="k1" forkId={forkId} fromRun={fromRun} />, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>
        {withCurrency ? <CurrencyProvider>{children}</CurrencyProvider> : children}
      </QueryClientProvider>
    ),
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockResolvedValue([]);
  vi.mocked(apiClient.post).mockImplementation(async (path: string) =>
    path.endsWith("/estimate") ? ESTIMATE : skillSession({ id: "s9" }),
  );
});

describe("SkillStart", () => {
  it("names no currency for the limit until the organization's is known", async () => {
    mount(null, null, true);

    expect(
      await screen.findByLabelText(/Spending limit for the whole session \(—\)/),
    ).toBeVisible();
  });

  it("says what it reads and how many agents the line serves, before anything is spent", async () => {
    mount();

    expect(
      await screen.findByText(
        "It reads 12 answers that loaded this line and were rated down or failed. The line serves 2 agents.",
      ),
    ).toBeVisible();
    expect(screen.getByText("1 more agent you can't see uses this line.")).toBeVisible();
    expect(screen.getByText(/4 answers are from before skill loads were recorded/)).toBeVisible();
    expect(apiClient.post).toHaveBeenCalledWith("/skills/k1/improvements/estimate", {
      fork_id: null,
    });
  });

  it("fills in a limit for the first proposal and every attempt, and says what it caps", async () => {
    mount();

    expect(await screen.findByLabelText(/Spending limit/)).toHaveValue("0.35");
    expect(
      screen.getByText(
        "Up to $0.20 (estimate) to its first proposal; each attempt after it about $0.05, up to 3 attempts. The limit of $0.35 caps the whole session.",
      ),
    ).toBeVisible();
    await userEvent.clear(screen.getByLabelText(/Spending limit/));
    await userEvent.type(screen.getByLabelText(/Spending limit/), "1");
    expect(screen.getByText(/The limit of \$1\.00 caps the whole session/)).toBeVisible();
    await userEvent.clear(screen.getByLabelText(/Spending limit/));
    await userEvent.type(screen.getByLabelText(/Spending limit/), "abc");
    expect(screen.getByText(/The limit of \$0\.35 caps the whole session/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("starts on the line with the limit set, and opens the session", async () => {
    mount("f1");

    await screen.findByText(/It reads 12 answers/);
    await userEvent.clear(screen.getByLabelText(/Spending limit/));
    await userEvent.type(screen.getByLabelText(/Spending limit/), "0.5");
    await userEvent.click(screen.getByRole("button", { name: "Start" }));

    expect(apiClient.post).toHaveBeenCalledWith("/skills/k1/improvements", {
      fork_id: "f1",
      budget_usd: "0.5",
      monetary_inputs: { budget_usd: { amount: "0.5", currency: "USD" } },
    });
    expect(apiClient.get).toHaveBeenCalledWith("/skills/k1/improvements", {
      params: { fork_id: "f1" },
    });
    expect(push).toHaveBeenCalledWith("/skills/k1/improve/s9");
  });

  it("starts from the problems an agent's session handed over", async () => {
    mount(null, "run-7");

    await screen.findByText(/It reads 12 answers/);
    await userEvent.click(screen.getByRole("button", { name: "Start" }));

    expect(apiClient.post).toHaveBeenCalledWith("/skills/k1/improvements/estimate", {
      fork_id: null,
      from_run: "run-7",
    });
    expect(apiClient.post).toHaveBeenCalledWith(
      "/skills/k1/improvements",
      expect.objectContaining({ fork_id: null, from_run: "run-7" }),
    );
  });

  it("sends the person to the line's open session instead of a second one", async () => {
    vi.mocked(apiClient.get).mockResolvedValue([skillSession({ id: "s3", status: "waiting" })]);
    mount();

    expect(await screen.findByRole("link", { name: "Continue it" })).toHaveAttribute(
      "href",
      "/skills/k1/improve/s3",
    );
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("says a single answer it reads in the singular", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ ...ESTIMATE, evidence_runs: 1, agents: 1 });
    mount();

    expect(
      await screen.findByText(
        "It reads 1 answer that loaded this line and was rated down or failed. The line serves 1 agent.",
      ),
    ).toBeVisible();
  });

  it("holds the start up front when there is nothing to learn from, and says how to give some", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      ...ESTIMATE,
      evidence_runs: 0,
      reason: "no_evidence",
    });
    mount();

    expect(
      await screen.findByText(
        "No answer that loaded this line was rated down or failed yet, so there is nothing to learn from. Rate down an answer in chat where an agent used this skill, then start again.",
      ),
    ).toBeVisible();
    expect(screen.queryByText(/It reads/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Start" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open chat" }));
    expect(push).toHaveBeenCalledWith("/chat");
    expect(screen.queryByLabelText(/Spending limit/)).toBeNull();
  });

  it("holds the start while the limit is below the first proposal's estimate, and says so", async () => {
    mount();

    const limit = await screen.findByLabelText(/Spending limit/);
    await userEvent.clear(limit);
    await userEvent.type(limit, "0.1");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The limit is below what the session costs to its first proposal, $0.20.",
    );
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();

    await userEvent.clear(limit);
    await userEvent.type(limit, "0.2");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Start" })).toBeEnabled();
  });

  it("holds the start when the organization cannot pay for it", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ ...ESTIMATE, affordable: false, reason: null });
    mount();

    expect(await screen.findByText("The organization's budget does not cover this.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("says what refused the price", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(400, "No agents", { error: { code: "VALIDATION", message: "No agents" } }),
    );
    mount();

    expect(await screen.findByText("No agents")).toBeInTheDocument();
  });

  it("sends a line whose test questions all come from the evidence to add others", async () => {
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(400, "Every case was taken from the conversations", {
        error: {
          code: "BAD_REQUEST",
          message: "Every case was taken from the conversations",
          details: { dataset_id: "d7", excluded: 3, reason: "all_evidence" },
        },
      }),
    );
    mount();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Every question of this dataset comes from the conversations this change learned from, so none of them can test it.",
    );
    expect(
      screen.getByRole("link", { name: "Add questions from other conversations" }),
    ).toHaveAttribute("href", "/datasets/d7");
  });

  it("says what refused the start, and stays", async () => {
    vi.mocked(apiClient.post).mockImplementation(async (path: string) => {
      if (path.endsWith("/estimate")) return ESTIMATE;
      throw new ApiError(400, "Over budget", { error: { code: "BUDGET", message: "Over budget" } });
    });
    mount();

    await userEvent.click(await screen.findByRole("button", { name: "Start" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Over budget");
    expect(push).not.toHaveBeenCalled();
  });

  it("says when the line's sessions cannot be read", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(
      new ApiError(500, "Boom", { error: { code: "INTERNAL", message: "Boom" } }),
    );
    mount();

    expect(await screen.findByText("Boom")).toBeInTheDocument();
  });
});

const SEARCHED = {
  ...ESTIMATE,
  total_usd: "1.50",
  check_usd: "0.30",
  search_usd: "1.00",
  search_agent_id: "a1",
  train_questions: 12,
  search_agents: [
    {
      agent_id: "a1",
      name: "Clerk",
      uses: 7,
      train_questions: 12,
      available: true,
      reason: null,
    },
    {
      agent_id: "a2",
      name: "Desk",
      uses: 1,
      train_questions: 4,
      available: false,
      reason: "too_few_questions",
    },
  ],
};

describe("SkillStart searching variants", () => {
  beforeEach(() => {
    vi.mocked(apiClient.post).mockImplementation(async (path: string, body?: unknown) =>
      path.endsWith("/estimate")
        ? (body as { mode?: string }).mode === "search"
          ? SEARCHED
          : ESTIMATE
        : skillSession({ id: "s9" }),
    );
  });

  it("prices a search with its budget and the agent that answers, listing who cannot and why", async () => {
    mount();

    await userEvent.click(await screen.findByLabelText(/Search variants/));

    const picker = await screen.findByLabelText("Agent that answers");
    expect(picker).toHaveValue("a1");
    expect(
      screen.getByRole("option", { name: /Clerk · 7 uses · 12 training questions/ }),
    ).toBeEnabled();
    expect(
      screen.getByRole("option", {
        name: "Desk — Fewer than ten training questions in the dataset its check uses.",
      }),
    ).toBeDisabled();
    expect(
      screen.getByText(
        "Includes the search budget ($1.00) and the check of the variant it finds ($0.30).",
      ),
    ).toBeVisible();
    expect(apiClient.post).toHaveBeenLastCalledWith("/skills/k1/improvements/estimate", {
      fork_id: null,
      mode: "search",
      search: { budget_usd: "0.35", grading_model_profile_id: null },
      search_agent_id: null,
    });
  });

  it("starts the search with the chosen agent", async () => {
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));
    await screen.findByLabelText("Agent that answers");
    await userEvent.clear(screen.getByLabelText(/Spending limit/));
    await userEvent.type(screen.getByLabelText(/Spending limit/), "2");

    await userEvent.click(screen.getByRole("button", { name: "Start" }));

    expect(apiClient.post).toHaveBeenCalledWith("/skills/k1/improvements", {
      fork_id: null,
      mode: "search",
      search: { budget_usd: "0.35", grading_model_profile_id: null },
      search_agent_id: null,
      budget_usd: "2",
      monetary_inputs: { budget_usd: { amount: "2", currency: "USD" } },
    });
    expect(push).toHaveBeenCalledWith("/skills/k1/improve/s9");
  });

  it("holds the start while the agent that would answer cannot, and says why", async () => {
    vi.mocked(apiClient.post).mockImplementation(async (path: string, body?: unknown) =>
      path.endsWith("/estimate")
        ? (body as { mode?: string }).mode === "search"
          ? { ...SEARCHED, search_agent_id: "a2", search_agents: [SEARCHED.search_agents[1]] }
          : ESTIMATE
        : skillSession({ id: "s9" }),
    );
    mount();

    await userEvent.click(await screen.findByLabelText(/Search variants/));

    expect(
      await screen.findByText("Fewer than ten training questions in the dataset its check uses.", {
        selector: "p",
      }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("says when the person can see none of the line's agents", async () => {
    vi.mocked(apiClient.post).mockImplementation(async (path: string, body?: unknown) =>
      path.endsWith("/estimate")
        ? (body as { mode?: string }).mode === "search"
          ? { ...SEARCHED, search_agent_id: null, search_agents: [] }
          : ESTIMATE
        : skillSession({ id: "s9" }),
    );
    mount();

    await userEvent.click(await screen.findByLabelText(/Search variants/));

    expect(
      await screen.findByText("You can't see any agent this line serves, so no search can answer."),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("does not price a search until it has a budget, and says to set one", async () => {
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));
    await screen.findByLabelText("Agent that answers");
    const calls = vi.mocked(apiClient.post).mock.calls.length;

    await userEvent.clear(screen.getByLabelText("Search budget (USD)"));

    expect(
      screen.getByText("Set a search budget to see which agents of this line can answer."),
    ).toBeVisible();
    expect(vi.mocked(apiClient.post).mock.calls).toHaveLength(calls);
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("keeps the answer to the newest search budget when an older one arrives late", async () => {
    const answers = new Map<string, (value: unknown) => void>();
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) => {
      const asked = body as { mode?: string; search?: { budget_usd: string } };
      if (!path.endsWith("/estimate")) return Promise.resolve(skillSession({ id: "s9" }));
      if (asked.mode !== "search") return Promise.resolve(ESTIMATE);
      return new Promise((resolve) => answers.set(asked.search!.budget_usd, resolve));
    });
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));
    await waitFor(() => expect(answers.has("0.35")).toBe(true));
    const budget = screen.getByLabelText("Search budget (USD)");
    await userEvent.clear(budget);
    await userEvent.type(budget, "2");
    await waitFor(() => expect(answers.has("2")).toBe(true));

    answers.get("2")!({ ...SEARCHED, search_usd: "2.00" });
    answers.get("0.35")!({ ...SEARCHED, search_usd: "0.35" });

    expect(
      await screen.findByText(
        "Includes the search budget ($2.00) and the check of the variant it finds ($0.30).",
      ),
    ).toBeVisible();
    expect(screen.queryByText(/Includes the search budget \(\$0\.35\)/)).toBeNull();
    expect(screen.getByLabelText("Agent that answers")).toHaveValue("a1");
  });

  it("ignores a refusal for an older search budget that arrives after the newer price", async () => {
    const answers = new Map<string, { ok: (v: unknown) => void; no: (e: unknown) => void }>();
    vi.mocked(apiClient.post).mockImplementation((path: string, body?: unknown) => {
      const asked = body as { mode?: string; search?: { budget_usd: string } };
      if (!path.endsWith("/estimate")) return Promise.resolve(skillSession({ id: "s9" }));
      if (asked.mode !== "search") return Promise.resolve(ESTIMATE);
      return new Promise((ok, no) => answers.set(asked.search!.budget_usd, { ok, no }));
    });
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));
    await waitFor(() => expect(answers.has("0.35")).toBe(true));
    const budget = screen.getByLabelText("Search budget (USD)");
    await userEvent.clear(budget);
    await userEvent.type(budget, "2");
    await waitFor(() => expect(answers.has("2")).toBe(true));

    answers.get("2")!.ok({ ...SEARCHED, search_usd: "2.00" });
    answers.get("0.35")!.no(new ApiError(400, "Choose a model from this organization"));

    expect(await screen.findByLabelText("Agent that answers")).toHaveValue("a1");
    expect(screen.queryByText("Choose a model from this organization")).toBeNull();
  });

  it("keeps a limit the person typed when the search is priced again", async () => {
    mount();
    await screen.findByText(/It reads 12 answers/);
    await userEvent.clear(screen.getByLabelText(/Spending limit/));
    await userEvent.type(screen.getByLabelText(/Spending limit/), "4");

    await userEvent.click(screen.getByLabelText(/Search variants/));
    await screen.findByLabelText("Agent that answers");

    expect(screen.getByLabelText(/Spending limit/)).toHaveValue("4");
  });

  it("clears a refusal once a later price answers", async () => {
    let refuse = true;
    vi.mocked(apiClient.post).mockImplementation(async (path: string, body?: unknown) => {
      if (!path.endsWith("/estimate")) return skillSession({ id: "s9" });
      if ((body as { mode?: string }).mode !== "search") return ESTIMATE;
      if (refuse) throw new ApiError(400, "Choose a model from this organization");
      return SEARCHED;
    });
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));
    expect(await screen.findByText("Choose a model from this organization")).toBeVisible();

    refuse = false;
    const budget = screen.getByLabelText("Search budget (USD)");
    await userEvent.clear(budget);
    await userEvent.type(budget, "1");

    await waitFor(() =>
      expect(screen.queryByText("Choose a model from this organization")).toBeNull(),
    );
    expect(await screen.findByLabelText("Agent that answers")).toHaveValue("a1");
  });

  it("keeps the search budget a person typed when they switch modes back and forth", async () => {
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));
    const budget = await screen.findByLabelText("Search budget (USD)");
    await userEvent.clear(budget);
    await userEvent.type(budget, "0.9");

    await userEvent.click(screen.getByLabelText(/Step by step/));
    await userEvent.click(screen.getByLabelText(/Search variants/));

    expect(screen.getByLabelText("Search budget (USD)")).toHaveValue("0.9");
  });

  it("picks another agent from the list", async () => {
    vi.mocked(apiClient.post).mockImplementation(async (path: string, body?: unknown) =>
      path.endsWith("/estimate")
        ? (body as { mode?: string }).mode === "search"
          ? {
              ...SEARCHED,
              search_agents: [
                SEARCHED.search_agents[0],
                { ...SEARCHED.search_agents[0], agent_id: "a3", name: "Back office", uses: 2 },
              ],
            }
          : ESTIMATE
        : skillSession({ id: "s9" }),
    );
    mount();
    await userEvent.click(await screen.findByLabelText(/Search variants/));

    await userEvent.selectOptions(await screen.findByLabelText("Agent that answers"), "a3");

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenLastCalledWith(
        "/skills/k1/improvements/estimate",
        expect.objectContaining({ search_agent_id: "a3" }),
      ),
    );
  });
});
