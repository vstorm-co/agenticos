import { Suspense } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-error";
import { datasetFixture } from "@/test-utils/datasets";
import { arm, evalRun } from "@/test-utils/eval-runs";
import { DEFAULT_SCORING } from "@/lib/scoring";
import { draftOf } from "@/components/datasets/case-form";
import * as copies from "@/lib/unsaved-copies";
import DatasetPage from "./page";

const state = vi.hoisted(() => ({
  total: 0,
  metadataLoading: false,
  casesLoading: false,
  datasetError: null as unknown,
  cases: [] as unknown[],
  skips: [] as number[],
  canEdit: true,
  tab: null as string | null,
  version: null as string | null,
  linked: null as string | null,
  linkedCase: undefined as unknown,
  linkedError: null as Error | null,
  retryCase: vi.fn(),
  retryDataset: vi.fn(),
  push: vi.fn(),
  remove: vi.fn(),
  runsView: true,
  agentsRun: true,
  findTwin: vi.fn(),
  runs: [] as unknown[],
  versions: [] as unknown[],
  answers: new Map<string, unknown>(),
}));
vi.mock("@/hooks/use-agents", async (original) => ({
  ...(await original<typeof import("@/hooks/use-agents")>()),
  useAgents: () => ({ agents: [], isLoading: false, error: null }),
  useCapabilityCatalog: () => ({ capabilities: [] }),
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push: state.push }),
  useSearchParams: () =>
    new URLSearchParams({
      ...(state.tab === null ? {} : { tab: state.tab }),
      ...(state.version === null ? {} : { version: state.version }),
      ...(state.linked === null ? {} : { case: state.linked }),
    }),
  usePathname: () => "/datasets/d1",
}));
vi.mock("@/hooks/use-eval-runs", async (original) => ({
  ...(await original<typeof import("@/hooks/use-eval-runs")>()),
  useDatasetEvalRuns: () => ({ runs: state.runs }),
  useEvalCases: () => ({ cases: [] }),
}));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));
vi.mock("@/hooks/use-latest-answers", async (original) => ({
  ...(await original<typeof import("@/hooks/use-latest-answers")>()),
  useLatestAnswers: () => state.answers,
  useAnswersBy: () => [],
}));
vi.mock("@/components/datasets/from-conversations", () => ({
  ConversationPicker: ({
    onPick,
    onScratch,
  }: {
    onPick: (chat: unknown) => void;
    onScratch?: () => void;
  }) => (
    <section aria-label="From real conversations">
      <button onClick={() => onPick({ id: "chat-1" })}>a chat</button>
      {onScratch && <button onClick={onScratch}>from scratch</button>}
    </section>
  ),
  ConversationQuestion: ({
    onClose,
    onKept,
    onCorrect,
  }: {
    onClose: () => void;
    onKept: () => void;
    onCorrect: (taken: unknown) => void;
  }) => (
    <aside aria-label="The chat">
      <button onClick={onClose}>close chat</button>
      <button onClick={onKept}>keep</button>
      <button onClick={() => onCorrect({ input: "Taken", counter_example: "Wrong" })}>
        correct
      </button>
    </aside>
  ),
}));
vi.mock("@/components/evals/start-eval-dialog", () => ({
  StartEvalDialog: ({
    caseIds,
    onOpenChange,
  }: {
    caseIds: string[];
    onOpenChange: (open: boolean) => void;
  }) => <button onClick={() => onOpenChange(false)}>asking {caseIds.join()}</button>,
}));
vi.mock("@/hooks/use-datasets", () => ({
  useDataset: () => ({
    dataset: state.metadataLoading
      ? undefined
      : datasetFixture({
          id: "d1",
          name: "refunds",
          description: null,
          latest_version: 3,
          case_count: 1,
          can_edit: state.canEdit,
          pending_proposals: 0,
          scoring: DEFAULT_SCORING,
        }),
    error: state.datasetError,
    refetch: state.retryDataset,
    update: { mutateAsync: vi.fn(), isPending: false },
    remove: { mutateAsync: state.remove, isPending: false },
  }),
  useDatasetVersions: () => ({ versions: state.versions, isLoading: false }),
  useDatasetCase: () => ({
    kase: state.linkedCase,
    isLoading: false,
    error: state.linkedError,
    fetchedAt: 1,
    refetch: state.retryCase,
  }),
  useDatasetCases: (_id: string, { skip }: { skip: number }) => {
    state.skips.push(skip);
    return {
      cases: state.cases,
      total: state.total,
      isLoading: state.casesLoading,
      error: null,
      add: { mutateAsync: vi.fn() },
      update: { mutateAsync: vi.fn() },
      remove: { mutate: vi.fn() },
      importFile: { mutateAsync: vi.fn() },
      refetch: vi.fn(),
      findTwin: state.findTwin,
    };
  },
}));
vi.mock("@/hooks/use-organizations", async (original) => ({
  ...(await original<typeof import("@/hooks/use-organizations")>()),
  useOrganizationList: () => ({ data: [] }),
}));
vi.mock("@/components/sharing/sharing-panel", () => ({ SharingPanel: () => null }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({
    can: (perm: string) => (perm === "agents:run" ? state.agentsRun : state.runsView),
  }),
}));
vi.mock("@/components/evals/dataset-evals-panel", () => ({
  DatasetEvalsPanel: ({ datasetId }: { datasetId: string }) => <p>evals of {datasetId}</p>,
  DatasetRunEvalsButton: () => <button>run evals</button>,
}));
vi.mock("@/components/datasets/grading-panel", () => ({
  GradingPanel: ({ onDirtyChange }: { onDirtyChange: (dirty: boolean) => void }) => (
    <button type="button" onClick={() => onDirtyChange(true)}>
      grading
    </button>
  ),
}));
vi.mock("@/components/datasets/helper-settings", () => ({
  HelperSettings: () => <p>helper settings</p>,
}));
vi.mock("@/components/datasets/review-panel", () => ({ ReviewPanel: () => <p>review</p> }));
vi.mock("@/components/datasets/key-coverage-panel", () => ({
  KeyCoveragePanel: ({ datasetId }: { datasetId: string }) => <p>coverage of {datasetId}</p>,
}));
vi.mock("@/components/datasets/key-draft-panel", () => ({
  KeyDraftPanel: ({ caseId }: { caseId: string }) => <p>keys of {caseId}</p>,
}));
vi.mock("@/components/datasets/generate-panel", () => ({ GeneratePanel: () => <p>generated</p> }));

const CASE = {
  id: "r1",
  case_id: "c1",
  input: "How long is the return window?",
  history: [],
  reference_answer: "30 days",
  counter_example: null,
  expected_tool_calls: [],
  order_mode: "any",
  checks: [],
  tags: [],
  note: null,
  source: "manual",
  source_run_id: null,
  source_conversation_id: null,
  source_message_id: null,
  created_by_user_id: null,
  created_at: "2026-10-13T00:00:00Z",
};

/** Opens one of the dataset's other views, or does one of its rarer actions. */
async function choose(item: string) {
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: item }));
}

const PARAMS = Promise.resolve({ id: "d1" });

function page() {
  return (
    <Suspense fallback={null}>
      <DatasetPage params={PARAMS} />
    </Suspense>
  );
}

async function mount() {
  let rerender: (ui: ReturnType<typeof page>) => void = () => undefined;
  await act(async () => {
    rerender = render(page()).rerender;
  });
  return () => act(() => rerender(page()));
}

describe("the dataset page", () => {
  beforeEach(() => {
    state.datasetError = null;
    state.metadataLoading = false;
    state.casesLoading = false;
    state.runsView = true;
    state.agentsRun = true;
    state.total = 0;
    state.cases = [];
    state.skips = [];
    state.canEdit = true;
    state.tab = null;
    state.version = null;
    state.linked = null;
    state.linkedCase = undefined;
    state.linkedError = null;
    state.retryCase.mockReset();
    state.push.mockReset();
    state.remove.mockReset();
  });

  it("reserves the dataset header and the cases surface before metadata resolves", async () => {
    state.metadataLoading = true;
    const refresh = await mount();
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    state.metadataLoading = false;
    await refresh();
    expect(screen.getByRole("heading", { name: "refunds" })).toBeVisible();
  });

  it("keeps the list and the open question in place while they load", async () => {
    state.casesLoading = true;
    const refresh = await mount();
    expect(screen.getByRole("list", { name: "Cases" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("complementary", { name: "Case" })).toBeVisible();
    state.casesLoading = false;
    state.cases = [CASE];
    state.total = 1;
    await refresh();
    expect(screen.getByRole("list", { name: "Cases" })).not.toHaveAttribute("aria-busy");
    expect(screen.getByRole("complementary", { name: "Case" })).toHaveTextContent("30 days");
  });

  it("keeps both creation buttons mounted and disabled while reading a pinned version", async () => {
    state.cases = [CASE];
    state.total = 1;
    const refresh = await mount();
    const add = screen.getByRole("button", { name: "Add case" });
    const more = screen.getByRole("button", { name: "Generate cases" });
    expect(add).toBeEnabled();
    expect(more).toBeEnabled();
    state.version = "2";
    refresh();
    expect(screen.getByRole("button", { name: "Add case" })).toBe(add);
    expect(screen.getByRole("button", { name: "Generate cases" })).toBe(more);
    expect(add).toBeDisabled();
    expect(more).toBeDisabled();
    await userEvent.click(add);
    await userEvent.click(more);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("menu")).toBeNull();
    state.version = null;
    refresh();
    expect(add).toBeEnabled();
    expect(more).toBeEnabled();
  });

  it("steps back to the last page that still exists once its cases are gone", async () => {
    state.total = 51;
    state.cases = [CASE];
    const refresh = await mount();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(state.skips.at(-1)).toBe(50);

    // The one case on the second page was removed: that page is empty, the total 50.
    state.total = 50;
    state.cases = [];
    refresh();
    expect(state.skips.at(-1)).toBe(0);
  });

  it("offers the first case from the empty list to somebody who may add one", async () => {
    await mount();
    await userEvent.click(screen.getAllByRole("button", { name: "Add case" }).at(-1)!);
    expect(screen.getByRole("dialog", { name: "Add case" })).toBeInTheDocument();
  });

  it("opens the case a new one would repeat in its place", async () => {
    state.findTwin.mockResolvedValue({
      id: "r9",
      case_id: "c9",
      input: "How long is the return window?",
      history: [],
      reference_answer: "30 days",
      counter_example: null,
      expected_tool_calls: [],
      order_mode: "any",
      checks: [],
      tags: [],
      note: null,
      source: "manual",
      source_run_id: null,
      source_conversation_id: null,
      source_message_id: null,
      created_by_user_id: null,
      created_at: "2026-10-01T00:00:00Z",
    });
    await mount();
    await userEvent.click(screen.getAllByRole("button", { name: "Add case" }).at(-1)!);
    await userEvent.type(screen.getByLabelText(/^User message/), "how long is the return window?");
    await userEvent.type(screen.getByLabelText("Reference answer"), "30 days");
    await userEvent.click(screen.getByRole("button", { name: "Save case" }));

    await userEvent.click(await screen.findByRole("button", { name: "Open it" }));

    const opened = screen.getByRole("dialog", { name: "Case" });
    expect(within(opened).getByText("How long is the return window?")).toBeInTheDocument();
    expect(within(opened).getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });

  it("offers editing the name and description to somebody who may edit it", async () => {
    await mount();
    await choose("Edit details");
    expect(screen.getByRole("dialog", { name: "Edit details" })).toBeInTheDocument();
  });

  it("offers no edit to somebody who may only read it", async () => {
    state.canEdit = false;
    await mount();
    expect(screen.queryByRole("button", { name: "Add case" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(await screen.findByRole("menuitem", { name: "Share" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Edit details" })).toBeNull();
  });

  it("shares from the menu, in a dialog", async () => {
    await mount();
    await choose("Share");
    expect(screen.getByRole("dialog", { name: "Share refunds" })).toBeInTheDocument();
  });

  it("deletes after a confirmation and goes back to the datasets", async () => {
    state.remove.mockResolvedValue(undefined);
    await mount();
    await choose("Delete");
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(state.push).toHaveBeenCalledWith("/datasets"));
    expect(state.remove).toHaveBeenCalled();
  });

  it("keeps the view in the address, so Back to the dataset opens it again", async () => {
    window.history.replaceState({}, "", "/datasets/d1");
    await mount();
    await choose("Settings");
    expect(new URL(window.location.href).searchParams.get("tab")).toBe("settings");
  });

  it("opens a listed case as a step of its own, which Back closes", async () => {
    window.history.replaceState({}, "", "/datasets/d1");
    state.total = 1;
    state.cases = [CASE];
    const refresh = await mount();
    const length = window.history.length;

    await userEvent.click(screen.getByRole("button", { name: /^How long is the return window/ }));
    expect(screen.getByRole("heading", { name: "Case" })).toBeInTheDocument();
    expect(window.history.length).toBe(length + 1);
    expect(new URL(window.location.href).searchParams.get("case")).toBe("c1");

    // The router catches up with the address, then Back takes the case out of it.
    state.linked = "c1";
    refresh();
    state.linked = null;
    refresh();
    // The question read last stays beside the list, with nothing to close.
    const panel = screen.getByRole("complementary", { name: "Case" });
    expect(within(panel).queryByRole("button", { name: "Close" })).toBeNull();
  });

  it("opens the case a link names, once, and edits it from there", async () => {
    state.linked = "c1";
    state.linkedCase = CASE;
    await mount();

    const dialog = screen.getByRole("dialog", { name: "Case" });
    expect(dialog).toHaveTextContent("How long is the return window?");
    await userEvent.click(within(dialog).getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("button", { name: "Save case" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Other checks" }));
    expect(screen.getByText("keys of c1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers no key listing to an editor who may not run agents", async () => {
    state.agentsRun = false;
    state.linked = "c1";
    state.linkedCase = CASE;
    await mount();

    const dialog = screen.getByRole("dialog", { name: "Case" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("button", { name: "Save case" })).toBeInTheDocument();
    expect(screen.queryByText("keys of c1")).not.toBeInTheDocument();
  });

  it("explains a case deleted after opening and retries its live query", async () => {
    state.linked = "c1";
    state.linkedCase = CASE;
    const refresh = await mount();
    state.linkedError = new ApiError(404, "Case no longer exists");
    refresh();
    const dialog = screen.getByRole("dialog", { name: "Case" });
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Case no longer exists");
    await userEvent.click(within(dialog).getByRole("button", { name: "Retry" }));
    expect(state.retryCase).toHaveBeenCalledOnce();
  });

  it("keeps a historical case readable when its latest version no longer exists", async () => {
    state.version = "2";
    state.linked = "c1";
    state.linkedCase = CASE;
    state.linkedError = new ApiError(404, "Case no longer exists");
    await mount();
    const dialog = screen.getByRole("dialog", { name: "Case" });
    expect(dialog).toHaveTextContent("How long is the return window?");
    expect(within(dialog).queryByText("Case no longer exists")).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("says when the case a link names is gone", async () => {
    state.linked = "c9";
    state.linkedError = new ApiError(404, "Not found");
    await mount();

    expect(screen.getByRole("alert")).toHaveTextContent("not in the newest version");
  });

  it("says the case a link names could not be read, not that it is gone, and reads it again", async () => {
    state.linked = "c9";
    state.linkedError = new ApiError(500, "Internal error", {
      error: { code: "INTERNAL", message: "Internal error" },
    });
    await mount();

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The case this link names could not be read. Internal error",
    );
    expect(screen.queryByText(/not in the newest version/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(state.retryCase).toHaveBeenCalled();
  });

  it("marks Settings in the menu while a change there is unsaved", async () => {
    state.tab = "grading";
    await mount();
    await userEvent.click(screen.getByRole("button", { name: "grading" }));
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));

    expect(await screen.findByRole("menuitem", { name: /Settings/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("img", { name: "Unsaved" })).toBeInTheDocument();
  });

  it("shows the dataset's eval runs, and starts one from its header", async () => {
    state.tab = "evals";
    await mount();
    expect(screen.getByText("evals of d1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "run evals" })).toBeInTheDocument();
  });

  it("shows no eval runs to who may not read runs, and leaves the start to its button", async () => {
    state.runsView = false;
    await mount();
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(await screen.findByRole("menuitem", { name: "Key coverage" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Test runs" })).toBeNull();
    await userEvent.keyboard("{Escape}");
    // The button says why it is disabled, or hides itself; the page does not decide.
    expect(screen.getByRole("button", { name: "run evals" })).toBeInTheDocument();
  });

  it("opens on Cases when a link names Evals to who may not read runs", async () => {
    state.runsView = false;
    state.tab = "evals";
    await mount();
    expect(screen.getByRole("region", { name: "Cases" })).toBeVisible();
  });
});

describe("the views of a dataset", () => {
  beforeEach(() => {
    state.runsView = true;
  });

  it.each([
    ["generated", "Cases"],
    ["grading", "Settings"],
    ["evals", "Test runs"],
    ["review", "Review answers"],
    ["coverage", "Key coverage"],
  ])("keeps the %s deep link inside %s", async (route, section) => {
    state.tab = route;
    await mount();
    expect(screen.getByRole("region", { name: section })).toBeVisible();
  });

  it("opens each view in place of the questions, and goes back to them", async () => {
    state.tab = "review";
    await mount();
    expect(screen.getByText("review")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Cases" })).toBeNull();
    await choose("Test runs");
    expect(new URL(window.location.href).searchParams.get("tab")).toBe("evals");
    await userEvent.click(screen.getByRole("button", { name: "Back to cases" }));
    expect(new URL(window.location.href).searchParams.get("tab")).toBeNull();
  });

  it("offers key coverage to a reader who may not read runs too", async () => {
    state.runsView = false;
    state.tab = "review";
    await mount();
    await choose("Key coverage");
    expect(new URL(window.location.href).searchParams.get("tab")).toBe("coverage");
  });
});

it.each([403, 404])("shows a no-access view for an unreadable dataset (%s)", async (status) => {
  state.datasetError = new ApiError(status, "Dataset not found");
  await act(async () => {
    render(
      <Suspense fallback={null}>
        <DatasetPage params={Promise.resolve({ id: "d1" })} />
      </Suspense>,
    );
  });
  expect(await screen.findByText("Resource unavailable")).toBeVisible();
  expect(screen.queryByText("Something went wrong")).toBeNull();
});

it("offers recovery for a failed dataset read", async () => {
  state.datasetError = new Error("Dataset service unavailable");
  await mount();
  expect(screen.getByRole("alert")).toHaveTextContent("Dataset service unavailable");
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(state.retryDataset).toHaveBeenCalledOnce();
});

it("lets dataset settings use the full width of the workspace", async () => {
  state.datasetError = null;
  state.tab = "settings";
  await mount();
  expect(screen.getByRole("region", { name: "Settings" })).toHaveClass("w-full", "min-w-0");
});

describe("what testing found", () => {
  beforeEach(() => {
    state.datasetError = null;
    state.runsView = true;
    state.tab = null;
    state.cases = [CASE];
    state.total = 1;
    state.runs = [];
    state.versions = [];
  });

  it("leads with the last result, and shows each version as a step", async () => {
    state.runs = [
      evalRun(),
      evalRun({
        id: "run-0",
        created_at: "2026-10-12T10:00:00Z",
        arms: [arm({ version_number: 6 })],
      }),
    ];
    await mount();
    expect(screen.getByText("An agent you cannot see answers 3 of 4 questions well")).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: "By version" }));
    expect(new URL(window.location.href).searchParams.get("tab")).toBe("versions");
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("follows a run as it answers, and says how it came out once it ends", async () => {
    state.runs = [evalRun({ status: "running", first_done: 1 })];
    const refresh = await mount();
    expect(screen.getByRole("progressbar")).toHaveTextContent("25%");
    expect(screen.getByText("Checking 4 questions")).toBeVisible();
    state.runs = [evalRun()];
    refresh();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("link", { name: "Done. 1 question to fix." })).toHaveAttribute(
      "href",
      "/agents/agent-1/evals/run-1",
    );
    state.runs = [evalRun({ status: "cancelled" })];
    refresh();
    expect(screen.queryByText(/^Done/)).toBeNull();
  });

  it("brings the versions out only when they are asked for", async () => {
    state.versions = [
      { id: "v3", number: 3, change: "edit", changed_cases: 1 },
      { id: "v2", number: 2, change: "add", changed_cases: 1 },
    ];
    await mount();
    expect(screen.queryByRole("combobox", { name: "Version" })).toBeNull();
    await choose("Version");
    expect(screen.getByRole("combobox", { name: "Version" })).toBeInTheDocument();
  });
});

describe("the questions beside the one that is open", () => {
  const SECOND = {
    ...CASE,
    id: "r2",
    case_id: "c2",
    input: "Who pays?",
    reference_answer: "We do",
  };
  const panel = () => screen.getByRole("complementary", { name: "Case" });
  beforeEach(() => {
    window.history.replaceState({}, "", "/datasets/d1");
    state.datasetError = null;
    state.canEdit = true;
    state.agentsRun = true;
    state.linked = null;
    state.linkedCase = undefined;
    state.linkedError = null;
    state.version = null;
    state.tab = null;
    state.cases = [CASE, SECOND];
    state.total = 2;
    state.runs = [];
    state.answers = new Map();
  });

  it("opens the first question, steps to the next, and edits it in place", async () => {
    state.answers = new Map([["c2", { agentId: "a1", passed: true, answer: "Us", error: null }]]);
    await mount();
    expect(panel()).toHaveTextContent("30 days");
    await userEvent.click(within(panel()).getByRole("button", { name: "Next question" }));
    expect(panel()).toHaveTextContent("We do");
    expect(panel()).toHaveTextContent("What the agent said");
    await userEvent.click(within(panel()).getByRole("button", { name: "Edit" }));
    expect(within(panel()).getByLabelText("Reference answer")).toHaveValue("We do");
    await userEvent.click(within(panel()).getByRole("button", { name: "Cancel" }));
    expect(within(panel()).queryByRole("button", { name: "Save case" })).toBeNull();
    expect(panel()).toHaveTextContent("We do");
  });

  it("edits the question that stands open before anything is picked", async () => {
    await mount();
    await userEvent.click(within(panel()).getByRole("button", { name: "Edit" }));
    await userEvent.type(within(panel()).getByLabelText("Reference answer"), " at most");
    expect(within(panel()).getByLabelText("Reference answer")).toHaveValue("30 days at most");
  });

  it("restores an unsaved edit of the question that already stands open", async () => {
    state.linkedCase = CASE;
    vi.spyOn(copies, "readCopies").mockReturnValueOnce([
      {
        key: "kept",
        place: "case:c1",
        base: 3,
        savedAt: "2026-12-30T10:00:00Z",
        value: { draft: { ...draftOf(CASE as never), input: "How long for shoes?" }, json: null },
      },
    ]);
    await mount();
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));
    await waitFor(() =>
      expect(within(panel()).getByLabelText(/^User message/)).toHaveValue("How long for shoes?"),
    );
  });

  it("asks one question again", async () => {
    await mount();
    await userEvent.click(within(panel()).getByRole("button", { name: "Ask it again" }));
    await userEvent.click(screen.getByRole("button", { name: "asking c1" }));
    expect(screen.queryByRole("button", { name: "asking c1" })).toBeNull();
  });

  it("writes a new question beside the conversations it may come from", async () => {
    await mount();
    await userEvent.click(screen.getByRole("button", { name: "Add another question" }));
    const form = () => screen.getByRole("complementary", { name: "Add case" });
    expect(form()).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: "from scratch" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "a chat" }));
    await userEvent.click(screen.getByRole("button", { name: "close chat" }));
    expect(form()).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "a chat" }));
    await userEvent.click(screen.getByRole("button", { name: "correct" }));
    expect(within(form()).getByLabelText(/^User message/)).toHaveValue("Taken");
    expect(within(form()).getByLabelText("Counter-example")).toHaveValue("Wrong");
    await userEvent.click(screen.getByRole("button", { name: "a chat" }));
    await userEvent.click(screen.getByRole("button", { name: "from scratch" }));
    expect(within(form()).getByLabelText(/^User message/)).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: "a chat" }));
    await userEvent.click(screen.getByRole("button", { name: "keep" }));
    expect(panel()).toHaveTextContent("30 days");
  });

  it("goes from the window of a first question to the conversations and back", async () => {
    state.cases = [];
    state.total = 0;
    await mount();
    await userEvent.click(screen.getAllByRole("button", { name: "Add case" }).at(-1)!);
    const dialog = screen.getByRole("dialog", { name: "Add case" });
    await userEvent.click(within(dialog).getByRole("button", { name: "From real conversations" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "from scratch" }));
    expect(screen.getByRole("dialog", { name: "Add case" })).toBeInTheDocument();
  });

  it("gives the versions the page until a question is opened", async () => {
    state.tab = "versions";
    state.runs = [
      evalRun(),
      evalRun({
        id: "run-0",
        created_at: "2026-10-12T10:00:00Z",
        arms: [arm({ version_number: 6 })],
      }),
    ];
    await mount();
    expect(screen.queryByRole("complementary")).toBeNull();
    await userEvent.click(screen.getByText("Who pays?"));
    expect(panel()).toHaveTextContent("We do");
    await userEvent.click(within(panel()).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("complementary")).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Questions" }));
    expect(new URL(window.location.href).searchParams.get("tab")).toBeNull();
  });
});
