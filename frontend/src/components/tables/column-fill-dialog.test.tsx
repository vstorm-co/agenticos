import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ColumnDef, FillEstimate, FillMode, TableRead } from "@/types/tables";

import { ColumnFillDialog } from "./column-fill-dialog";

const state = vi.hoisted(() => ({
  estimate: undefined as FillEstimate | undefined,
  estimateLoading: false,
  estimateError: null as unknown,
  asked: [] as (FillMode & { enabled: boolean | undefined })[],
  started: [] as FillMode[],
  startError: null as unknown,
}));

vi.mock("@/hooks/use-column-fill", () => ({
  useFillEstimate: (_table: string, _column: string, mode: FillMode, enabled?: boolean) => {
    state.asked.push({ ...mode, enabled });
    return {
      data: enabled ? state.estimate : undefined,
      isLoading: state.estimateLoading,
      error: state.estimateError,
    };
  },
  useFillControls: () => ({
    start: {
      mutate: (mode: FillMode, options: { onSuccess: () => void }) => {
        state.started.push(mode);
        options.onSuccess();
      },
      isPending: false,
      error: state.startError,
    },
  }),
}));

vi.mock("@/hooks/use-eval-runs", () => ({
  useEveryAgent: () => ({
    agents: [
      { id: "a1", name: "Researcher", can_run: true, status: "published", kind: "standard" },
      { id: "a2", name: "Draft", can_run: true, status: "draft", kind: "standard" },
      { id: "a3", name: "Locked", can_run: false, status: "published", kind: "standard" },
      { id: "a4", name: "Judge", can_run: true, status: "published", kind: "judge" },
    ],
    isLoading: false,
  }),
}));

// The searchable combobox is its own component's business: a plain select stands in.
vi.mock("@/components/agents/agent-select", () => ({
  AgentSelect: ({
    agents,
    value,
    onChange,
  }: {
    agents: { id: string; name: string }[];
    value: string;
    onChange: (id: string) => void;
  }) => (
    <select aria-label="Agent" value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">-</option>
      {agents.map((agent) => (
        <option key={agent.id} value={agent.id}>
          {agent.name}
        </option>
      ))}
    </select>
  ),
}));

const base: ColumnDef = {
  id: "c1",
  label: "City",
  type: "text",
  nullable: true,
  default: null,
  options: [],
  archived: false,
};
const company: ColumnDef = { ...base, id: "c2", label: "Company" };
const site: ColumnDef = { ...base, id: "c3", label: "Website", type: "url" };
const gone: ColumnDef = { ...base, id: "c4", label: "Old", archived: true };
const created: ColumnDef = { ...base, id: "created_at", label: "Created", system: "created_at" };

const filled: ColumnDef = {
  ...base,
  fill: {
    agent_id: "a1",
    instruction: "Find the city.",
    reads: ["c2"],
    when_added: true,
    when_inputs_change: false,
    review_when_unsure: true,
    configured_by: "u1",
  },
};

function tableWith(column: ColumnDef): TableRead {
  return {
    id: "t1",
    name: "Leads",
    description: null,
    visibility: "private",
    owner_user_id: null,
    schema_version: 2,
    archived_at: null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: null,
    can_edit: true,
    can_restore: false,
    can_manage: true,
    columns: [column, company, site, gone, created],
  };
}

function open(column: ColumnDef | null, overrides: { error?: unknown } = {}) {
  const onSave = vi.fn();
  const onOpenChange = vi.fn();
  const view = render(
    <ColumnFillDialog
      table={tableWith(column ?? base)}
      column={column}
      onOpenChange={onOpenChange}
      onSave={onSave}
      isSaving={false}
      error={overrides.error ?? null}
    />,
  );
  return { onSave, onOpenChange, ...view };
}

beforeEach(() => {
  state.estimate = undefined;
  state.estimateLoading = false;
  state.estimateError = null;
  state.asked = [];
  state.started = [];
  state.startError = null;
});

describe("ColumnFillDialog", () => {
  it("sets an agent to fill a column from what it reads", async () => {
    const { onSave } = open(base);
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    // Only an agent the person may run, published, that is not a judge.
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "-",
      "Researcher",
    ]);
    // Neither the column itself, an archived one nor a system column is offered to read.
    expect(screen.queryByText("Old")).not.toBeInTheDocument();
    expect(screen.queryByText("Created")).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Agent"), "a1");
    await userEvent.type(screen.getByLabelText("Instruction"), "  Find the city.  ");
    await userEvent.click(screen.getByRole("checkbox", { name: "Website" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Company" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "When a column it reads changes" }));
    // Nothing to estimate before the settings are saved.
    expect(screen.queryByRole("button", { name: "Start" })).not.toBeInTheDocument();
    await userEvent.click(save);

    expect(onSave).toHaveBeenCalledWith(base, {
      agent_id: "a1",
      instruction: "Find the city.",
      // In the table's order, whatever order they were ticked in.
      reads: ["c2", "c3"],
      when_added: false,
      when_inputs_change: true,
      review_when_unsure: true,
    });
  });

  it("unticks a column it read and caps what it may read", async () => {
    const many = Array.from({ length: 21 }, (_, index) => ({
      ...base,
      id: `r${index}`,
      label: `Read ${index}`,
    }));
    const table = { ...tableWith(base), columns: [base, ...many] };
    render(
      <ColumnFillDialog
        table={table}
        column={base}
        onOpenChange={vi.fn()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    for (const column of many.slice(0, 20)) {
      await userEvent.click(screen.getByRole("checkbox", { name: column.label }));
    }
    expect(screen.getByRole("checkbox", { name: "Read 20" })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Read 0" }));
    expect(screen.getByRole("checkbox", { name: "Read 0" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Read 20" })).toBeEnabled();
  });

  it("estimates and starts a saved fill, and refills when asked", async () => {
    state.estimate = {
      cells: 3,
      more: 2,
      per_cell_usd: "0.01",
      total_usd: "0.03",
      basis: "column",
    };
    const { onOpenChange } = open(filled);
    expect(screen.getByText(/3 cells to fill, about \$0\.03\./)).toBeInTheDocument();
    expect(screen.getByText("2 more wait for a later fill.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    await userEvent.click(
      screen.getByRole("checkbox", {
        name: "Fill every cell again, including cells people edited",
      }),
    );
    expect(state.asked.at(-1)).toEqual({ refill: true, rest: false, enabled: true });
    // A refill too large for one fill goes on where the last one stopped.
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Only the cells the last refill did not reach" }),
    );
    expect(state.asked.at(-1)).toEqual({ refill: true, rest: true, enabled: true });
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(state.started).toEqual([{ refill: true, rest: true }]);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("says when the cost is not known yet and starts nothing with no cell to fill", () => {
    state.estimate = { cells: 0, more: 0, per_cell_usd: null, total_usd: null, basis: "none" };
    open(filled);
    expect(screen.getByText(/cost unknown until the first cells are filled/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("shows the estimate loading and its refusal", () => {
    state.estimateLoading = true;
    state.estimateError = new Error("Over budget");
    open(filled);
    expect(screen.getByText("Estimating…")).toBeInTheDocument();
    expect(screen.getByText("Over budget")).toBeInTheDocument();
  });

  it("hides the run until changed settings are saved again", async () => {
    state.estimate = { cells: 3, more: 0, per_cell_usd: null, total_usd: "0.03", basis: "agent" };
    const { onSave } = open(filled);
    await userEvent.click(screen.getByRole("checkbox", { name: "When a record is added" }));
    expect(screen.queryByRole("button", { name: "Start" })).not.toBeInTheDocument();
    expect(state.asked.at(-1)?.enabled).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith(filled, expect.objectContaining({ when_added: false }));
  });

  it("stops an agent filling the column", async () => {
    const { onSave } = open(filled);
    await userEvent.click(screen.getByRole("button", { name: "Stop filling" }));
    expect(onSave).toHaveBeenCalledWith(filled, null);
  });

  it("saves nothing when the form is sent before it is ready", () => {
    const { onSave } = open(base);
    fireEvent.submit(screen.getByLabelText("Instruction").closest("form")!);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("shows a refused save", () => {
    open(base, { error: new Error("Choose a published agent you may run") });
    expect(screen.getByText("Choose a published agent you may run")).toBeInTheDocument();
  });

  it("starts afresh on another column and stays closed with none", () => {
    const { rerender } = open(filled);
    expect(screen.getByLabelText("Instruction")).toHaveValue("Find the city.");
    rerender(
      <ColumnFillDialog
        table={tableWith(base)}
        column={null}
        onOpenChange={vi.fn()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    rerender(
      <ColumnFillDialog
        table={tableWith(base)}
        column={base}
        onOpenChange={vi.fn()}
        onSave={vi.fn()}
        isSaving={false}
        error={null}
      />,
    );
    expect(screen.getByLabelText("Instruction")).toHaveValue("");
  });
});
