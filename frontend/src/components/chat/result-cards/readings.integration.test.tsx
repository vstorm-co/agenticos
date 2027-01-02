import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { useAuthStore } from "@/stores/auth-store";
import type { ToolCall } from "@/types";
import { AnswerResults } from "./answer-results";
import { SpendResult } from "./spend-result";
import { WorkflowRunResult } from "./workflow-run-result";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), raw: vi.fn() },
}));
const permissions = vi.hoisted(() => ({ can: vi.fn(() => true) }));
vi.mock("@/hooks/use-permissions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-permissions")>()),
  usePermissions: () => ({ can: permissions.can, isLoaded: true }),
}));

const RUN = "10000000-0000-4000-8000-000000000001";
const FLOW = "20000000-0000-4000-8000-000000000002";
const STEP = "30000000-0000-4000-8000-000000000003";

let answers: Record<string, unknown>;
const wrap = (children: ReactNode) =>
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      {children}
    </QueryClientProvider>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  permissions.can.mockReturnValue(true);
  useAuthStore.setState({ user: { id: "me", email: "me@example.com" } as never });
  answers = {};
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    const path = url.split("?")[0] ?? url;
    if (path in answers) return answers[path] as never;
    throw new ApiError(404, "Not found");
  });
});
afterEach(() => useAuthStore.setState({ user: null }));

describe("WorkflowRunResult", () => {
  beforeEach(() => {
    answers = {
      [`/workflow-runs/${RUN}`]: {
        id: RUN,
        workflow_id: FLOW,
        mode: "real",
        status: "failed",
        spent_cost: 0.08,
        started_at: "2026-12-01T10:00:00Z",
        ended_at: "2026-12-01T10:00:42Z",
        can_cancel: true,
      },
      [`/workflow-runs/${RUN}/nodes`]: {
        items: [
          {
            id: STEP,
            node_instance_id: STEP,
            status: "failed",
            error: { code: "x", message: "The table has no such column" },
            started_at: null,
            ended_at: null,
          },
        ],
        total: 1,
      },
      [`/workflows/${FLOW}`]: { id: FLOW, name: "New offer", can_edit: true },
    };
  });

  it("shows why the step failed and offers to go on from it", async () => {
    wrap(<WorkflowRunResult id={RUN} />);
    expect(await screen.findByText("The table has no such column")).toBeVisible();
    expect(await screen.findByRole("heading", { name: "New offer" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Retry from failed step" })).toBeEnabled();
  });

  it("hides the retry from somebody who may not run workflows", async () => {
    permissions.can.mockReturnValue(false);
    wrap(<WorkflowRunResult id={RUN} />);
    expect(await screen.findByRole("link", { name: "Open run" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Retry from failed step" })).toBeNull();
  });
});

it("adds what the listed agents did not spend as one row", async () => {
  const row = (id: string, month: string) => ({
    agent_id: id,
    agent_slug: id,
    agent_name: `Agent ${id}`,
    cost_usd: month,
    // Delegated runs included, so it would not add up to the total.
    month_to_date_usd: "15",
  });
  answers["/spend"] = {
    month_to_date_usd: "20",
    by_agent: [row("a", "2"), row("b", "9"), row("c", "4"), row("d", "1")],
    by_day: [],
  };
  wrap(<SpendResult />);
  const names = (await screen.findAllByRole("listitem")).map((item) => item.textContent);
  expect(names).toEqual([
    expect.stringContaining("Agent b"),
    expect.stringContaining("Agent c"),
    expect.stringContaining("Agent a"),
    expect.stringMatching(/Everything else.*5/),
  ]);
  const asked = new URLSearchParams(
    vi.mocked(apiClient.get).mock.calls.find(([path]) => path === "/spend")?.[1]?.params,
  );
  expect(asked.get("from")).toMatch(/-01T00:00:00\.000Z$/);
});

describe("AnswerResults", () => {
  const script: ToolCall = {
    id: "1",
    name: "run_python",
    args: { code: "print('x')" },
    status: "completed",
    result: "stdout:\nLumena: 41200\nPapirus: 48300\n\nresult: 7100",
  };
  const source = {
    index: 1,
    type: "rag" as const,
    title: "contract.txt",
    content: "Ten percent at most",
    collection: "contracts",
  };

  it("draws the figures and opens the code", () => {
    wrap(<AnswerResults calls={[script]} sources={[]} answer="" />);
    expect(screen.getByRole("heading", { name: "7,100" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Show code" }));
    expect(screen.getByRole("button", { name: "Hide code" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("keeps a script hidden from others out of the answer", () => {
    const { container } = wrap(
      <AnswerResults calls={[{ ...script, ui_visibility: "redacted" }]} sources={[]} answer="" />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("quotes the passage of a base the reader may open", async () => {
    answers["/kb"] = { items: [{ id: "kb", name: "Contracts", collection_name: "contracts" }] };
    wrap(<AnswerResults calls={[]} sources={[source]} answer="Ten percent" />);
    expect(await screen.findByText("Ten percent at most")).toBeVisible();
    expect(screen.getByRole("button", { name: "Show in document" })).toBeVisible();
  });

  it("leaves a passage the answer numbers to that number", async () => {
    answers["/kb"] = { items: [{ id: "kb", name: "Contracts", collection_name: "contracts" }] };
    wrap(<AnswerResults calls={[]} sources={[source]} answer="Ten percent [1]" />);
    expect(screen.queryByText("Ten percent at most")).toBeNull();
  });

  it("does not read a base for a visitor without a session", () => {
    useAuthStore.setState({ user: null });
    wrap(<AnswerResults calls={[]} sources={[source]} answer="" />);
    expect(apiClient.get).not.toHaveBeenCalledWith(expect.stringMatching(/^\/kb/));
  });
});
