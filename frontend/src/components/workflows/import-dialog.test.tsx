import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowImported } from "@/lib/workflows/types";

import { ImportWorkflowDialog } from "./import-dialog";

const push = vi.fn();
const mutate = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/hooks", () => ({
  useWorkflows: () => ({ importFile: { mutate, isPending: false } }),
}));

const IMPORTED: WorkflowImported = {
  workflow: { id: "wf-9" } as WorkflowImported["workflow"],
  unresolved: [{ node_id: "n1", step: "Run an agent", field: "agent", kind: "agent" }],
};

function answer(result: WorkflowImported) {
  mutate.mockImplementation((_file, options) => options.onSuccess(result));
}

beforeEach(() => vi.clearAllMocks());

/** Chooses a file with this text, and waits until it has been read. */
async function choose(text: string, name = "leads.workflow.json") {
  const file = new File([text], name, { type: "application/json" });
  await userEvent.upload(
    screen.getByLabelText("Choose a workflow file", { selector: "input" }),
    file,
  );
  await screen.findByRole("button", { name: new RegExp(name) });
}

describe("ImportWorkflowDialog", () => {
  it("imports a file and lists the pins to choose, then opens the draft", async () => {
    answer(IMPORTED);
    render(<ImportWorkflowDialog open onOpenChange={vi.fn()} />);
    await choose('{"name": "Leads"}');
    await userEvent.click(screen.getByRole("button", { name: "Import" }));

    expect(mutate.mock.calls[0]?.[0]).toEqual({ name: "Leads" });
    expect(screen.getByText("Imported as a draft.")).toBeVisible();
    expect(screen.getByText("Run an agent")).toBeVisible();
    expect(screen.getByText("agent · agent")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Open workflow" }));
    expect(push).toHaveBeenCalledWith("/workflows/wf-9");
  });

  it("reads a chosen file, and says when there is nothing to choose", async () => {
    answer({ ...IMPORTED, unresolved: [] });
    render(<ImportWorkflowDialog open onOpenChange={vi.fn()} />);
    const file = new File(['{"name": "From disk"}'], "leads.workflow.json", {
      type: "application/json",
    });
    await userEvent.upload(
      screen.getByLabelText("Choose a workflow file", { selector: "input" }),
      file,
    );
    await userEvent.click(screen.getByRole("button", { name: "Import" }));

    expect(mutate.mock.calls[0]?.[0]).toEqual({ name: "From disk" });
    expect(screen.getByText(/The file left nothing out/)).toBeVisible();
  });

  it("explains a failed file read and allows choosing a replacement", async () => {
    answer({ ...IMPORTED, unresolved: [] });
    render(<ImportWorkflowDialog open onOpenChange={vi.fn()} />);
    const bad = new File(["{}"], "unreadable.json", { type: "application/json" });
    vi.spyOn(bad, "text").mockRejectedValueOnce(new Error("disk read failed"));
    await userEvent.upload(
      screen.getByLabelText("Choose a workflow file", { selector: "input" }),
      bad,
    );
    expect(await screen.findByText(/Could not read this file/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    const good = new File(['{"name":"Replacement"}'], "good.json", { type: "application/json" });
    await userEvent.upload(
      screen.getByLabelText("Choose a workflow file", { selector: "input" }),
      good,
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Import" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(mutate.mock.calls[0]?.[0]).toEqual({ name: "Replacement" });
  });

  it("refuses text that is not JSON, and ignores a file dialog closed empty", async () => {
    render(<ImportWorkflowDialog open onOpenChange={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Choose a workflow file", { selector: "input" }), {
      target: { files: [] },
    });
    await choose("not json");
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(screen.getByText("This is not a JSON file.")).toBeVisible();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("takes a dropped file, and forgets it when it is closed", async () => {
    const onOpenChange = vi.fn();
    render(<ImportWorkflowDialog open onOpenChange={onOpenChange} />);
    const area = screen.getByRole("button", { name: /Choose a workflow file/ });
    fireEvent.dragOver(area);
    fireEvent.dragLeave(area);
    fireEvent.drop(area, { dataTransfer: { files: [] } });
    fireEvent.drop(area, { dataTransfer: { files: [new File(["{}"], "dropped.json")] } });
    expect(await screen.findByRole("button", { name: /dropped\.json/ })).toBeVisible();
    await userEvent.click(screen.getAllByRole("button", { name: "Close" })[0] as HTMLElement);
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(screen.getByRole("button", { name: /Choose a workflow file/ })).toBeVisible();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
  });
});
