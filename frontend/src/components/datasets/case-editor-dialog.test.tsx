import type { ComponentProps } from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { UnsavedChangesGuard } from "@/components/layout/unsaved-changes-guard";
import { ApiError } from "@/lib/api-error";
import { useUnsavedChangesStore } from "@/stores/unsaved-changes-store";
import { copyKey, readCopies } from "@/lib/unsaved-copies";
import { announceChange } from "@/lib/live-updates";
import { CaseEditorDialog } from "./case-editor-dialog";
import { DEFAULT_SCORING } from "@/lib/scoring";
import type { DatasetCase } from "@/types/datasets";
import { draftOf, EMPTY_DRAFT } from "./case-form";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import { toast } from "sonner";
vi.mock("@/hooks/use-agents", () => ({
  useCapabilityCatalog: () => ({
    capabilities: [
      { id: "kb", tools: [{ id: "search_kb" }, { id: "fetch_page" }] },
      { id: "web", tools: [{ id: "fetch_page" }] },
    ],
  }),
}));

const keyDraft = {
  draft: {
    id: "k1",
    case_id: "c1",
    status: "ready" as const,
    keys: [{ key: "Window", value: "30 days" }],
    error: null,
    created_at: "2026-11-20T00:00:00Z",
    finished_at: null,
  },
  start: vi.fn(),
  starting: false,
  dismiss: vi.fn(),
};
vi.mock("@/hooks/use-case-key-draft", () => ({ useCaseKeyDraft: () => keyDraft }));

const STORED = {
  input: "How long is the return window?",
  history: [
    { role: "user" as const, content: "I bought a kettle" },
    { role: "assistant" as const, content: "How can I help?" },
  ],
  reference_answer: "30 days",
  counter_example: "90 days",
  expected_tool_calls: [{ tool: "search_kb", args: { q: "refund" } }],
  order_mode: "in_order" as const,
  checks: [{ type: "contains", value: "30 days" }],
  tags: ["returns"],
  note: "Asked weekly",
};

const input = () => screen.getByLabelText(/^User message/);
const save = () => screen.getByRole("button", { name: "Save case" });
const answer = () => screen.getByLabelText("Reference answer");

async function openSection(name: string) {
  const summary = screen.getByText(name, { selector: "summary" });
  if (!summary.closest("details")?.open) await userEvent.click(summary);
}

function mount(onSave?: (content: unknown) => Promise<unknown>, onOpenChange = vi.fn()) {
  render(
    <CaseEditorDialog
      open
      onOpenChange={onOpenChange}
      initial={EMPTY_DRAFT}
      onSave={onSave}
      title="Add case"
    />,
  );
  return onOpenChange;
}

/** The dialog with the page-wide guard that asks about leaving it. */
function guarded(props: Partial<ComponentProps<typeof CaseEditorDialog>>) {
  render(
    <>
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={EMPTY_DRAFT}
        title="Add case"
        onSave={vi.fn().mockResolvedValue({})}
        {...props}
      />
      <UnsavedChangesGuard />
    </>,
  );
}

describe("CaseEditorDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useUnsavedChangesStore.setState({ sources: {}, prompt: null, saving: false });
  });

  it("freezes a pending case and restores editing after refusal", async () => {
    let rejectWrite: (error: Error) => void = () => {
      throw new Error("Not started");
    };
    const onSave = vi.fn(
      () =>
        new Promise((_resolve, reject) => {
          rejectWrite = reject;
        }),
    );
    const onOpenChange = mount(onSave);
    await userEvent.type(input(), "How long?");
    await userEvent.type(answer(), "30 days");
    await userEvent.click(save());
    expect(onSave).toHaveBeenCalledOnce();
    expect(input()).toBeDisabled();
    expect(answer()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Edit as JSON" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(onOpenChange).not.toHaveBeenCalled();
    const proceed = vi.fn();
    act(() => useUnsavedChangesStore.getState().leave(proceed));
    await act(() => useUnsavedChangesStore.getState().answer("save"));
    expect(proceed).not.toHaveBeenCalled();
    await act(async () => rejectWrite(new Error("Controlled case refusal")));
    await waitFor(() => expect(input()).toBeEnabled());
    expect(input()).toHaveValue("How long?");
    expect(answer()).toHaveValue("30 days");
    expect(screen.getByRole("button", { name: "Edit as JSON" })).toBeEnabled();
  });

  it("saves what was written and closes", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    const onOpenChange = mount(onSave);
    expect(save()).toBeDisabled();

    expect(screen.getByRole("status")).toHaveTextContent("Write the input the agent answers.");
    await userEvent.type(input(), "How long?");
    expect(screen.getByRole("status")).toHaveTextContent(/a case needs something to test/);
    expect(save()).toBeDisabled();
    await userEvent.type(answer(), "30 days");
    expect(screen.queryByRole("status")).toBeNull();
    await openSection("Tags and notes");
    await userEvent.type(screen.getByLabelText("Tags"), "returns");
    expect(screen.getByText(/order and other calls do not matter/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("combobox", { name: "How expected calls are matched" }));
    await userEvent.click(screen.getByRole("option", { name: "In this order" }));
    expect(screen.getByText(/other calls may come between them/)).toBeInTheDocument();
    await userEvent.click(save());

    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        input: "How long?",
        reference_answer: "30 days",
        tags: ["returns"],
        order_mode: "in_order",
      }),
    );
  });

  it("builds the conversation, the tool calls and the checks row by row", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    mount(onSave);
    await userEvent.type(input(), "And for a kettle?");

    await openSection("Conversation context");
    await userEvent.click(screen.getByRole("button", { name: "Add a turn" }));
    await userEvent.type(screen.getByLabelText("Turn 1: what was said"), "I bought a kettle");
    await userEvent.click(screen.getByRole("button", { name: "Add a turn" }));
    await userEvent.type(screen.getByLabelText("Turn 2: what was said"), "Happy to help");
    await userEvent.click(screen.getByRole("combobox", { name: "Turn 2: who speaks" }));
    await userEvent.click(screen.getByRole("option", { name: "Person" }));
    await userEvent.click(screen.getByRole("button", { name: "Add a turn" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove turn 3" }));

    await openSection("Tool expectations");
    await openSection("Tool expectations");
    await userEvent.click(screen.getByRole("button", { name: "Add a tool call" }));
    const tool = screen.getByLabelText("Call 1: tool");
    expect(document.getElementById(tool.getAttribute("list")!)?.children).toHaveLength(2);
    await userEvent.type(tool, "search_kb");
    await userEvent.click(screen.getByRole("button", { name: "Add an argument" }));
    await userEvent.type(screen.getByLabelText("Call 1, argument 1: name"), "q");
    await userEvent.type(screen.getByLabelText("Call 1, argument 1: value"), "kettle");
    await userEvent.click(screen.getByRole("button", { name: "Add an argument" }));
    await userEvent.type(screen.getByLabelText("Call 1, argument 2: name"), "limit");
    await userEvent.type(screen.getByLabelText("Call 1, argument 2: value"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Add an argument" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove argument 3 of call 1" }));
    await openSection("Tool expectations");
    await openSection("Tool expectations");
    await userEvent.click(screen.getByRole("button", { name: "Add a tool call" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove call 2" }));

    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    await userEvent.type(screen.getByLabelText("Check 1: what it checks"), "30 days");
    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Check 2: type" }));
    await userEvent.click(screen.getByRole("option", { name: "Costs at most (USD)" }));
    await userEvent.type(screen.getByLabelText("Check 2: what it checks (USD)"), "0.05");
    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Check 3: type" }));
    await userEvent.click(screen.getByRole("option", { name: "Judge criterion" }));
    await userEvent.type(screen.getByLabelText("Check 3: what it checks"), "Polite");
    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Check 4: type" }));
    await userEvent.click(screen.getByRole("option", { name: "Matches a JSON schema" }));
    await userEvent.type(screen.getByLabelText("Check 4: what it checks"), '{{"type": "object"}');
    await userEvent.click(screen.getByRole("button", { name: "Remove check 4" }));
    await userEvent.click(save());

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        history: [
          { role: "user", content: "I bought a kettle" },
          { role: "user", content: "Happy to help" },
        ],
        expected_tool_calls: [{ tool: "search_kb", args: { q: "kettle", limit: 5 } }],
        checks: [
          { type: "contains", value: "30 days" },
          {
            type: "max_cost_usd",
            value: 0.05,
            monetary_input: { amount: "0.05", currency: "USD" },
          },
          { type: "judge", criterion: "Polite" },
        ],
      }),
    );
  });

  it("marks a check it cannot read without sending anything", async () => {
    const onSave = vi.fn();
    mount(onSave);
    await userEvent.type(input(), "q");
    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    await userEvent.click(save());

    expect(
      await screen.findByText("Say what each check checks, or remove it."),
    ).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
    await userEvent.type(screen.getByLabelText("Check 1: what it checks"), "x");
    expect(screen.queryByText("Say what each check checks, or remove it.")).toBeNull();
  });

  it("opens a stored case as it reads, and edits it only on Edit", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={draftOf({ ...STORED, checks: [...STORED.checks, { type: "from_the_future" }] })}
        viewing={STORED}
        onSave={onSave}
        title="Case"
      />,
    );

    expect(screen.getByText("I bought a kettle")).toBeInTheDocument();
    // Looked up and asserted in one step: the markdown renderer replaces its
    // loading fallback's paragraph, so an element found earlier can be detached.
    await waitFor(() => expect(screen.getByText("How can I help?")).toBeInTheDocument());
    expect(screen.getByText("search_kb").closest("details")).toHaveTextContent('"q": "refund"');
    expect(screen.getByText("contains 30 days")).toBeInTheDocument();
    expect(screen.getByText("returns")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save case" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Call 1, argument 1: value")).toHaveValue("refund");
    expect(screen.getAllByText("from_the_future").length).toBeGreaterThan(0);
    expect(screen.getByRole("combobox", { name: "Check 2: type" })).toBeDisabled();
    await userEvent.click(save());

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]![0].checks).toEqual([
      { type: "contains", value: "30 days" },
      { type: "from_the_future" },
    ]);
  });

  it("reads a case it may not change without offering an edit", () => {
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={draftOf({
          ...STORED,
          history: [],
          tags: [],
          note: null,
          checks: [],
          expected_tool_calls: [],
        })}
        viewing={{
          ...STORED,
          history: [],
          tags: [],
          note: null,
          checks: [],
          expected_tool_calls: [],
          reference_answer: null,
          counter_example: null,
        }}
        title="Case"
      />,
    );

    expect(screen.getByText("How long is the return window?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.getByText(/Read-only/)).toBeInTheDocument();
  });

  it("puts the server's refusal under the field it names, and the rest in a toast", async () => {
    const refusal = new ApiError(400, "invalid", {
      error: {
        code: "BAD_REQUEST",
        message: "invalid",
        details: {
          fields: [
            { field: "input", message: "Too long" },
            { field: "elsewhere", message: "Unrelated" },
          ],
        },
      },
    });
    const onOpenChange = mount(vi.fn().mockRejectedValue(refusal));
    await userEvent.type(input(), "q");
    await userEvent.type(answer(), "a");
    await userEvent.click(save());

    expect(await screen.findByText("Too long")).toBeInTheDocument();
    expect(toast.error).toHaveBeenCalledWith("elsewhere: Unrelated");
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("opens optional sections when the server refuses their fields", async () => {
    const refusal = new ApiError(400, "invalid", {
      error: {
        code: "BAD_REQUEST",
        message: "invalid",
        details: {
          fields: [
            { field: "history", message: "Invalid conversation context" },
            { field: "counter_example", message: "Invalid counter-example" },
            { field: "note", message: "Invalid note" },
          ],
        },
      },
    });
    mount(vi.fn().mockRejectedValue(refusal));
    await userEvent.type(input(), "q");
    await userEvent.type(answer(), "a");
    await userEvent.click(save());
    for (const message of [
      "Invalid conversation context",
      "Invalid counter-example",
      "Invalid note",
    ]) {
      const error = await screen.findByText(message);
      expect(error.closest("details")).toHaveProperty("open", true);
    }
  });

  it("needs no toast when every refusal has a field to stand under", async () => {
    const refusal = new ApiError(400, "invalid", {
      error: {
        code: "BAD_REQUEST",
        message: "invalid",
        details: { fields: [{ field: "note", message: "Too short" }] },
      },
    });
    mount(vi.fn().mockRejectedValue(refusal));
    await userEvent.type(input(), "q");
    await userEvent.type(answer(), "a");
    await userEvent.click(save());
    expect(await screen.findByText("Too short")).toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("only reads a case it may not change", async () => {
    const onOpenChange = mount(undefined);
    expect(screen.queryByRole("button", { name: "Save case" })).toBeNull();
    expect(screen.getByText(/Read-only/)).toBeInTheDocument();
    const [footerClose] = screen
      .getAllByRole("button", { name: "Close" })
      .filter((button) => button.textContent === "Close");
    await userEvent.click(footerClose!);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("says which version a save makes, and what would grade the case as written", async () => {
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={EMPTY_DRAFT}
        onSave={vi.fn()}
        title="Add case"
        nextVersion={4}
        scoring={{
          ...DEFAULT_SCORING,
          judge: {
            ...DEFAULT_SCORING.judge,
            enabled: true,
            criteria: [{ name: "Tone", description: "Polite", required: true }],
          },
          reference: { enabled: true, required: true },
        }}
        knownTools={["refund_order"]}
      />,
    );

    expect(screen.getByText(/Saving creates dataset version v4/)).toBeInTheDocument();
    expect(screen.queryByText("Graded here by the judge (Tone).")).toBeNull();
    await userEvent.type(input(), "How long?");
    await userEvent.type(answer(), "30 days");
    expect(
      screen.getByText("Graded here by the judge (Tone) and Reference answer."),
    ).toBeInTheDocument();
    await openSection("Tool expectations");
    await openSection("Tool expectations");
    await userEvent.click(screen.getByRole("button", { name: "Add a tool call" }));
    const tool = screen.getByLabelText("Call 1: tool");
    const options = document.getElementById(tool.getAttribute("list")!)!.children;
    expect([...options].map((option) => option.getAttribute("value"))).toEqual([
      "refund_order",
      "search_kb",
      "fetch_page",
    ]);
  });

  it("warns when nothing on the dataset's Grading would grade the case", async () => {
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={EMPTY_DRAFT}
        onSave={vi.fn()}
        title="Add case"
        scoring={DEFAULT_SCORING}
      />,
    );

    expect(screen.queryByText(/Nothing on the dataset's Grading tab/)).toBeNull();
    await userEvent.type(input(), "How long?");
    await userEvent.type(answer(), "30 days");
    expect(screen.getByText(/Nothing on the dataset's Grading tab/)).toBeInTheDocument();
    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    expect(screen.getByText("Graded here by Checks.")).toBeInTheDocument();
    await openSection("Tool expectations");
    await openSection("Tool expectations");
    await userEvent.click(screen.getByRole("button", { name: "Add a tool call" }));
    await userEvent.type(screen.getByLabelText("Call 1: tool"), "search_kb");
    expect(screen.getByText("Graded here by Checks and Expected tool calls.")).toBeInTheDocument();
  });

  it("edits the whole case as JSON and back, and saves what the JSON says", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={draftOf(STORED)}
        onSave={onSave}
        title="Add case"
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Edit as JSON" }));
    const box = screen.getByLabelText("The case as JSON");
    expect(JSON.parse((box as HTMLTextAreaElement).value)).toMatchObject({
      input: STORED.input,
      expected_tool_calls: STORED.expected_tool_calls,
    });

    await userEvent.clear(box);
    await userEvent.click(box);
    await userEvent.paste("{ not json");
    await userEvent.click(screen.getByRole("button", { name: "Back to the form" }));
    expect(
      screen.getByText("This is not valid case JSON. Check the field names and value types."),
    ).toBeInTheDocument();
    await userEvent.click(save());
    expect(onSave).not.toHaveBeenCalled();

    await userEvent.clear(box);
    await userEvent.click(box);
    await userEvent.paste(
      '{"input":"Valid JSON, invalid case", "history":[{"role":"tool","content":"Unsupported role"}]}',
    );
    await userEvent.click(screen.getByRole("button", { name: "Back to the form" }));
    expect(
      screen.getByText("This is not valid case JSON. Check the field names and value types."),
    ).toBeInTheDocument();
    await userEvent.click(save());
    expect(onSave).not.toHaveBeenCalled();

    await userEvent.clear(box);
    await userEvent.click(box);
    await userEvent.paste('{"input": "From JSON", "reference_answer": "yes"}');
    await userEvent.click(screen.getByRole("button", { name: "Back to the form" }));
    expect(input()).toHaveValue("From JSON");

    await userEvent.click(screen.getByRole("button", { name: "Edit as JSON" }));
    await userEvent.click(save());
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]![0]).toMatchObject({ input: "From JSON", reference_answer: "yes" });
  });

  it("refuses to show as JSON a form it cannot read", async () => {
    mount(vi.fn());
    await userEvent.type(input(), "q");
    await openSection("Additional checks");
    await openSection("Additional checks");
    await userEvent.click(screen.getByRole("button", { name: "Add a check" }));
    await userEvent.click(screen.getByRole("button", { name: "Edit as JSON" }));

    expect(screen.getByText("Say what each check checks, or remove it.")).toBeInTheDocument();
    expect(screen.queryByLabelText("The case as JSON")).toBeNull();
  });

  it("says when a new case asks a question one already asks, and lets either go ahead", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    const twin: DatasetCase = {
      ...STORED,
      id: "r1",
      case_id: "c1",
      source: "manual",
      source_run_id: null,
      source_conversation_id: null,
      source_message_id: null,
      source_document_id: null,
      created_by_user_id: null,
      created_at: "2026-10-01T00:00:00Z",
    };
    const find = vi.fn().mockResolvedValueOnce(twin).mockResolvedValueOnce(twin);
    const open = vi.fn();
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={EMPTY_DRAFT}
        onSave={onSave}
        title="Add case"
        twins={{ find, open }}
      />,
    );
    await userEvent.type(input(), "how long is the return window?");
    await userEvent.type(answer(), "30 days");

    await userEvent.click(save());
    const notice = await screen.findByRole("alert");
    expect(notice).toHaveTextContent("A case already asks this question:");
    expect(notice).toHaveTextContent(STORED.input);
    expect(find).toHaveBeenCalledWith("how long is the return window?");
    expect(onSave).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Open it" }));
    expect(open).toHaveBeenCalledWith(twin);

    await userEvent.type(input(), "!");
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.click(save());
    await userEvent.click(await screen.findByRole("button", { name: "Add anyway" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(find).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["no case asks its question", () => Promise.resolve(null)],
    ["the check cannot be made", () => Promise.reject(new Error("URI too long"))],
  ])("saves a new case straight away when %s", async (_, reply) => {
    const onSave = vi.fn().mockResolvedValue({});
    const find = vi.fn(reply);
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={EMPTY_DRAFT}
        onSave={onSave}
        title="Add case"
        twins={{ find, open: vi.fn() }}
      />,
    );
    await userEvent.type(input(), "Lost receipt?");
    await userEvent.type(answer(), "Yes");

    await userEvent.click(save());

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks before a change not yet saved is thrown away, and closes at once without one", async () => {
    const onOpenChange = vi.fn();
    guarded({ onOpenChange });

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
    onOpenChange.mockClear();

    await userEvent.type(input(), "How long?");
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("dialog", { name: "You have unsaved changes" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stay" }));
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(input()).toHaveValue("How long?");

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("saves from the question, and stays when the save is refused", async () => {
    const onSave = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(500, "Server error"))
      .mockResolvedValue({});
    const onOpenChange = vi.fn();
    guarded({ onOpenChange, onSave });
    await userEvent.type(input(), "How long?");
    await userEvent.type(answer(), "30 days");

    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog", { name: "You have unsaved changes" })).toBeNull();

    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(onSave).toHaveBeenCalledTimes(2);
  });

  it("offers no Save for a case it cannot save as it stands", async () => {
    guarded({ onOpenChange: vi.fn() });
    await userEvent.type(input(), "How long?");
    await userEvent.keyboard("{Escape}");
    expect(screen.getByText(/Stay to finish them, or discard them/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("keeps a copy in this browser while it has a change, and forgets it once saved", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    guarded({ onOpenChange: vi.fn(), onSave, localCopy: { key: "kept", base: 3 } });
    expect(localStorage.getItem("kept")).toBeNull();

    await userEvent.type(input(), "How long?");
    expect(JSON.parse(localStorage.getItem("kept")!)).toMatchObject({
      base: 3,
      value: { draft: { input: "How long?" }, json: null },
    });
    await userEvent.type(answer(), "30 days");
    await userEvent.click(save());
    await waitFor(() => expect(localStorage.getItem("kept")).toBeNull());
  });

  it("picks up a kept edit where it was left, read against the case it changes", async () => {
    const onOpenChange = vi.fn();
    guarded({
      onOpenChange,
      startFrom: { draft: { ...EMPTY_DRAFT, input: "Kept question" }, json: null },
    });
    expect(input()).toHaveValue("Kept question");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("dialog", { name: "You have unsaved changes" })).toBeInTheDocument();
  });
});

it("closes case details with Escape without entering its editor", async () => {
  const close = vi.fn();
  render(
    <CaseEditorDialog
      open
      onOpenChange={close}
      initial={draftOf(STORED)}
      viewing={STORED}
      title="Case"
    />,
  );
  await userEvent.keyboard("{Escape}");
  expect(close).toHaveBeenCalledWith(false);
  expect(screen.queryByRole("button", { name: "Save case" })).toBeNull();
});

describe("a case saved elsewhere while it is open", () => {
  const elsewhere = () =>
    act(() =>
      announceChange({
        organization_id: "org-1",
        resource: "dataset",
        id: "d1",
        action: "updated",
        surface: "console",
        actor_user_id: "someone-else",
        actor_name: "Ada",
        origin_tab: "another-tab",
      }),
    );
  const dialog = (input: string, fetchedAt: number) => (
    <CaseEditorDialog
      open
      onOpenChange={vi.fn()}
      initial={draftOf(STORED)}
      onSave={vi.fn()}
      title="Case"
      remote={{ datasetId: "d1", stored: { ...draftOf(STORED), input }, fetchedAt }}
    />
  );

  it("asks before replacing an edit made here, and keeps it on request", async () => {
    const { rerender } = render(dialog(STORED.input, 1));
    const question = screen.getByRole("textbox", { name: "User message" });
    await userEvent.type(question, " Still?");

    elsewhere();
    rerender(dialog("Changed by Ada", 2));
    expect(screen.getByText(/Ada changed this in the console/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Keep my changes" }));

    expect(screen.queryByText(/Ada changed this/)).toBeNull();
    expect(question).toHaveValue(`${STORED.input} Still?`);
  });

  it("takes the stored case when nothing was edited here", () => {
    const { rerender } = render(dialog(STORED.input, 1));

    elsewhere();
    rerender(dialog("Changed by Ada", 2));

    expect(screen.queryByText(/Ada changed this/)).toBeNull();
    expect(screen.getByRole("textbox", { name: "User message" })).toHaveValue("Changed by Ada");
  });

  it("counts an edit in the JSON view as an edit, and reloading leaves it", async () => {
    const { rerender } = render(dialog(STORED.input, 1));
    await userEvent.click(screen.getByRole("button", { name: "Edit as JSON" }));

    elsewhere();
    rerender(dialog("Changed by Ada", 2));
    await userEvent.click(screen.getByRole("button", { name: "Reload" }));

    expect(screen.getByRole("textbox", { name: "User message" })).toHaveValue("Changed by Ada");
  });
});

it("holds case and leave-dialog saves before the remote refetch and conflict decision", async () => {
  const save = vi.fn();
  const view = (input: string, at: number) => (
    <CaseEditorDialog
      open
      onOpenChange={vi.fn()}
      initial={draftOf(STORED)}
      onSave={save}
      title="Case"
      remote={{ datasetId: "d1", stored: { ...draftOf(STORED), input }, fetchedAt: at }}
    />
  );
  const { rerender } = render(view(STORED.input, 1));
  await userEvent.type(screen.getByRole("textbox", { name: "User message" }), " Edited");
  act(() =>
    announceChange({
      organization_id: "org-1",
      resource: "dataset",
      id: "d1",
      action: "updated",
      surface: "console",
      actor_user_id: "other",
      actor_name: "Ada",
      origin_tab: "another-tab",
    }),
  );
  expect(screen.getByRole("button", { name: "Save case" })).toBeDisabled();
  expect(
    Object.values(useUnsavedChangesStore.getState().sources).every(
      (source) => source.save === undefined,
    ),
  ).toBe(true);
  rerender(view("Ada's edit", 2));
  expect(screen.getByRole("button", { name: "Save case" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Keep my changes" }));
  await userEvent.click(screen.getByRole("button", { name: "Save case" }));
  expect(save).toHaveBeenCalledTimes(1);
});

it("adopts remote case details visibly and keeps the adopted edit clean", async () => {
  const close = vi.fn();
  const view = (input: string, at: number) => (
    <CaseEditorDialog
      open
      onOpenChange={close}
      initial={draftOf(STORED)}
      viewing={STORED}
      onSave={vi.fn()}
      title="Case"
      remote={{ datasetId: "d1", stored: { ...draftOf(STORED), input }, fetchedAt: at }}
    />
  );
  const { rerender } = render(view(STORED.input, 1));
  act(() =>
    announceChange({
      organization_id: "org-1",
      resource: "dataset",
      id: "d1",
      action: "updated",
      surface: "console",
      actor_user_id: "other",
      actor_name: "Ada",
      origin_tab: "another-tab",
    }),
  );
  rerender(view("New stored question", 2));
  expect(screen.getByText("New stored question")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(screen.getByRole("textbox", { name: "User message" })).toHaveValue("New stored question");
  expect(useUnsavedChangesStore.getState().sources).toEqual({});
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(close).toHaveBeenCalledWith(false);
});

it("explains a remotely deleted case, keeps the local copy, and reconciles after retry", async () => {
  const save = vi.fn();
  const retry = vi.fn();
  const missing = new ApiError(404, "Case no longer exists");
  const view = (input: string, fetchedAt: number, error: Error | null = null) => (
    <CaseEditorDialog
      open
      onOpenChange={vi.fn()}
      initial={draftOf(STORED)}
      onSave={save}
      title="Case"
      localCopy={{ key: copyKey("deletion-org", "d1", "case:c1"), base: 1 }}
      remote={{ datasetId: "d1", stored: { ...draftOf(STORED), input }, fetchedAt, error, retry }}
    />
  );
  const { rerender } = render(view(STORED.input, 1));
  await userEvent.type(screen.getByRole("textbox", { name: "User message" }), " Local change");
  act(() =>
    announceChange({
      organization_id: "org-1",
      resource: "dataset",
      id: "d1",
      action: "updated",
      surface: "console",
      actor_user_id: "other",
      actor_name: "Ada",
      origin_tab: "another-tab",
    }),
  );
  // TanStack retains both cached data and its old success timestamp on a 404.
  rerender(view(STORED.input, 1, missing));
  expect(screen.getByRole("alert")).toHaveTextContent("Case no longer exists");
  expect(screen.getByRole("textbox", { name: "User message" })).toHaveValue(
    `${STORED.input} Local change`,
  );
  expect(screen.getByRole("button", { name: "Save case" })).toBeDisabled();
  const sources = Object.values(useUnsavedChangesStore.getState().sources);
  expect(sources).toHaveLength(1);
  expect(sources[0]?.save).toBeUndefined();
  expect(readCopies("deletion-org", "d1")).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(retry).toHaveBeenCalledOnce();
  rerender(view("Restored remote question", 2));
  expect(screen.queryByText("Case no longer exists")).toBeNull();
  expect(screen.getByText(/Ada changed this/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Reload" }));
  expect(screen.getByRole("textbox", { name: "User message" })).toHaveValue(
    "Restored remote question",
  );
  expect(screen.getByRole("button", { name: "Save case" })).toBeEnabled();
  expect(save).not.toHaveBeenCalled();
});

it("shows a missing case in the details sheet even without a retry callback", () => {
  render(
    <CaseEditorDialog
      open
      onOpenChange={vi.fn()}
      initial={draftOf(STORED)}
      viewing={STORED}
      title="Case"
      remote={{
        datasetId: "d1",
        stored: draftOf(STORED),
        fetchedAt: 1,
        error: new ApiError(404, "Case no longer exists"),
      }}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Case no longer exists");
});

describe("keys drafted from the reference answer", () => {
  it("fills the case's keys check from the draft, for the person to save", async () => {
    const onSave = vi.fn().mockResolvedValue({});
    render(
      <CaseEditorDialog
        open
        onOpenChange={vi.fn()}
        initial={draftOf(STORED)}
        viewing={STORED}
        onSave={onSave}
        keyDraft={{ datasetId: "d1", caseId: "c1" }}
        title="Case"
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await openSection("Additional checks");

    await userEvent.click(screen.getByRole("button", { name: "Use these keys" }));
    expect(screen.getByLabelText("Value of key 1 of check 2")).toHaveValue("30 days");
    expect(keyDraft.dismiss).toHaveBeenCalled();

    await userEvent.click(save());
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]?.[0].checks).toEqual([
      { type: "contains", value: "30 days" },
      { type: "keys", keys: [{ key: "Window", value: "30 days" }] },
    ]);
  });
});

it("reads a case beside its list, steps to its neighbours and turns into the form", async () => {
  const onNext = vi.fn();
  render(
    <CaseEditorDialog
      open
      onOpenChange={vi.fn()}
      initial={draftOf(STORED)}
      viewing={STORED}
      beside={{ answer: <p>What the agent said</p>, onNext }}
      onSave={vi.fn()}
      title="Case 2"
    />,
  );
  expect(screen.getByText("What the agent said")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Previous question" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Next question" }));
  expect(onNext).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(input()).toHaveValue(STORED.input);
});
