import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppTaskFileDialog } from "./app-task-file-dialog";
import type { ChooseRequest } from "@/hooks/use-app-task-bridge";
import { apiClient } from "@/lib/api-client";
import { appTaskFileFixture, appTaskFixture } from "@/test-utils/app-task";

/**
 * The files a page asks the person for (#3712): from their computer or the task's
 * Project, each added as the task's own input, and the page told only what was added.
 */

vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

function dialog(
  request: Partial<Extract<ChooseRequest, { task: NonNullable<ChooseRequest["task"]> }>> = {},
) {
  const onDone = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AppTaskFileDialog
        request={{ field: "contract", multiple: true, task: appTaskFixture(), ...request }}
        onDone={onDone}
      />
    </QueryClientProvider>,
  );
  return onDone;
}

const picker = () => document.querySelector<HTMLInputElement>('input[type="file"]')!;
const pdf = (name: string) => new File(["%PDF"], name, { type: "application/pdf" });

function listing(paths: string[]) {
  return {
    scope: "project",
    backend: "state",
    items: [
      { path: "quotes", size: null, is_dir: true, modified_at: null },
      ...paths.map((path) => ({ path, size: 4, is_dir: false, modified_at: null })),
    ],
  };
}

describe("files from the person's computer", () => {
  it("adds each chosen file in order, after any the person took back out", async () => {
    const upload = vi
      .spyOn(apiClient, "upload")
      .mockImplementation(async (_path, form) =>
        appTaskFileFixture({ id: ((form as FormData).get("file") as File).name }),
      );
    const onDone = dialog();
    const browse = vi.spyOn(picker(), "click");
    await userEvent.click(screen.getByRole("button", { name: "Browse files" }));
    expect(browse).toHaveBeenCalled();
    fireEvent.change(picker(), { target: { files: [pdf("a.pdf"), pdf("b.pdf")] } });
    fireEvent.change(picker(), { target: { files: [pdf("c.pdf")] } });
    await userEvent.click(screen.getByRole("button", { name: "Remove b.pdf" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 files" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(upload).toHaveBeenCalledTimes(2);
    expect(onDone.mock.calls[0]?.[0].map((file: { id: string }) => file.id)).toEqual([
      "a.pdf",
      "c.pdf",
    ]);
  });

  it("keeps one file for a field that takes one, the last chosen", async () => {
    dialog({ multiple: false });
    expect(screen.getByRole("dialog", { name: "Choose a file" })).toBeInTheDocument();
    fireEvent.change(picker(), { target: { files: [pdf("a.pdf")] } });
    fireEvent.change(picker(), { target: { files: [pdf("b.pdf")] } });
    expect(screen.queryByText("a.pdf")).toBeNull();
    expect(screen.getByText("b.pdf")).toBeInTheDocument();
  });

  it("says why a file was refused, and tells the page of what was added before it", async () => {
    vi.spyOn(apiClient, "upload")
      .mockResolvedValueOnce(appTaskFileFixture({ id: "a" }))
      .mockRejectedValueOnce(new Error("too large"));
    const onDone = dialog();
    fireEvent.change(picker(), { target: { files: [pdf("a.pdf"), pdf("b.pdf")] } });
    await userEvent.click(screen.getByRole("button", { name: "Add 2 files" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(onDone.mock.calls[0]?.[0].map((file: { id: string }) => file.id)).toEqual(["a"]);
  });

  it("tells the page nothing when the first file was refused", async () => {
    vi.spyOn(apiClient, "upload").mockRejectedValue(new Error("unsupported"));
    const onDone = dialog();
    fireEvent.change(picker(), { target: { files: [pdf("a.pdf")] } });
    await userEvent.click(screen.getByRole("button", { name: "Add 1 file" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(onDone).not.toHaveBeenCalled();
  });

  it("closes as cancelled, by its button or by Escape", async () => {
    const onDone = dialog();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.keyboard("{Escape}");
    expect(onDone.mock.calls).toEqual([[null], [null]]);
  });
});

describe("files from the task's Project", () => {
  it("lists the Project's files, narrowed by the search, and adds those picked", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue(
      listing(["quotes/acme.pdf", "quotes/globex.pdf", "notes.md"]),
    );
    const post = vi
      .spyOn(apiClient, "post")
      .mockImplementation(async (_path, body) =>
        appTaskFileFixture({ id: (body as { path: string }).path }),
      );
    const onDone = dialog();
    await userEvent.click(screen.getByRole("tab", { name: "From the Project" }));
    expect(await screen.findByText("notes.md")).toBeInTheDocument();
    expect(screen.queryByText("quotes")).toBeNull();
    await userEvent.type(screen.getByLabelText("Search the Project's files"), "QUOTES");
    expect(screen.queryByText("notes.md")).toBeNull();
    await userEvent.click(screen.getByRole("checkbox", { name: "quotes/acme.pdf" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "quotes/globex.pdf" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "quotes/globex.pdf" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 file" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(post).toHaveBeenCalledWith("/app-tasks/t1/inputs/from-project", {
      field: "contract",
      project_id: "p1",
      path: "quotes/acme.pdf",
    });
    expect(onDone.mock.calls[0]?.[0].map((file: { id: string }) => file.id)).toEqual([
      "quotes/acme.pdf",
    ]);
  });

  it("swaps the pick for a field that takes one file", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue(listing(["a.pdf", "b.pdf"]));
    dialog({ multiple: false });
    await userEvent.click(screen.getByRole("tab", { name: "From the Project" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "a.pdf" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "b.pdf" }));
    expect(screen.getByRole("checkbox", { name: "a.pdf" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "b.pdf" })).toBeChecked();
  });

  it("says when the Project has no file", async () => {
    vi.spyOn(apiClient, "get").mockResolvedValue(listing([]));
    dialog();
    await userEvent.click(screen.getByRole("tab", { name: "From the Project" }));
    expect(await screen.findByText("No files in the Project match.")).toBeInTheDocument();
  });

  it("says why the Project cannot be listed", async () => {
    vi.spyOn(apiClient, "get").mockRejectedValue(new Error("The Project is not yours to read"));
    dialog();
    await userEvent.click(screen.getByRole("tab", { name: "From the Project" }));
    expect(await screen.findByText("The Project is not yours to read")).toBeInTheDocument();
  });

  it("is offered only for a task kept in a Project", () => {
    dialog({ task: appTaskFixture({ project_id: null }) });
    expect(screen.queryByRole("tab", { name: "From the Project" })).toBeNull();
  });
});
