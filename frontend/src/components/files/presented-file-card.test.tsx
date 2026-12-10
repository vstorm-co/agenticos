import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { listedEntry, parsePresentedFile, type PresentedFile } from "@/lib/presented-file";

import { PresentedFileCard } from "./presented-file-card";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), raw: vi.fn() } }));
// The viewer has its own tests; here only the card's opening and closing of it.
vi.mock("./file-viewer", () => ({
  FileViewer: ({ file, onClose }: { file: { name: string }; onClose: () => void }) => (
    <div role="dialog" aria-label={file.name}>
      <button onClick={onClose}>Close viewer</button>
    </div>
  ),
}));

const projectFile: PresentedFile = {
  origin: { kind: "project", project_id: "p-1" },
  path: "Quotes/proposal.xlsx",
  name: "proposal.xlsx",
  size: 2048,
};

function listing(paths: string[]) {
  return {
    scope: "project",
    backend: "state",
    owner_label: "Project",
    items: paths.map((path) => ({ path, size: 2048, is_dir: false, modified_at: null })),
    total: paths.length,
    bytes_total: 0,
    unreadable_reason: null,
    truncated: false,
  };
}

function show(file: PresentedFile = projectFile, live = false) {
  // The console's own freshness: a listing read once is not read again on its own.
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 5 * 60 * 1000 } },
  });
  const card = (isLive: boolean) => (
    <QueryClientProvider client={client}>
      <PresentedFileCard file={file} live={isLive} />
    </QueryClientProvider>
  );
  const view = render(card(live));
  return { client, settle: () => view.rerender(card(false)) };
}

beforeEach(() => {
  vi.mocked(apiClient.get).mockReset();
});

it("reads the file's own origin and offers Open and Download", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(listing(["Quotes/proposal.xlsx"]));
  show();
  expect(await screen.findByRole("button", { name: "Open" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Download/ })).toBeInTheDocument();
  expect(screen.getByText(/Project files/)).toBeInTheDocument();
  expect(apiClient.get).toHaveBeenCalledWith("/projects/p-1/files");
});

it("says a file the reader may no longer open is unavailable, with no actions", async () => {
  vi.mocked(apiClient.get).mockRejectedValue(new ApiError(404, "Not found"));
  show();
  expect(await screen.findByText(/no longer have access/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Open" })).not.toBeInTheDocument();
});

it("says a deleted file is gone once its turn has finished", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(listing(["proposal.xlsx"]));
  show();
  expect(await screen.findByText(/deleted or moved/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Open" })).not.toBeInTheDocument();
});

it("keeps the controls while the turn runs and the listing has not caught up", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(listing([]));
  show({ ...projectFile, origin: { kind: "agent", workspace_id: "w-1" } }, true);
  expect(await screen.findByRole("button", { name: "Open" })).toBeInTheDocument();
  expect(apiClient.get).toHaveBeenCalledWith("/sandbox-workspaces/w-1/files");
});

it("reads the listing again when the turn ends, so a flushed file is not called missing", async () => {
  const workspaceFile: PresentedFile = {
    ...projectFile,
    origin: { kind: "agent", workspace_id: "w-1" },
  };
  vi.mocked(apiClient.get)
    .mockResolvedValueOnce(listing([]))
    .mockResolvedValue(listing(["Quotes/proposal.xlsx"]));
  const { settle } = show(workspaceFile, true);
  expect(await screen.findByRole("button", { name: "Open" })).toBeInTheDocument();
  settle();
  await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  expect(screen.getByRole("button", { name: "Open" })).toBeInTheDocument();
  expect(screen.queryByText(/deleted or moved/)).not.toBeInTheDocument();
});

it("drops a download's refusal once the listing names the file another way", async () => {
  const workspaceFile: PresentedFile = {
    origin: { kind: "agent", workspace_id: "w-1" },
    path: "/workspace/report.pdf",
    name: "report.pdf",
    size: 10,
  };
  vi.mocked(apiClient.get)
    .mockResolvedValueOnce(listing([]))
    .mockResolvedValue(listing(["report.pdf"]));
  vi.mocked(apiClient.raw).mockRejectedValueOnce(new ApiError(404, "No such file"));
  const { client } = show(workspaceFile, true);
  await userEvent.click(await screen.findByRole("button", { name: /Download/ }));
  expect(await screen.findByText("No such file")).toBeInTheDocument();
  // Files, open beside the chat, reads the same listing while the turn still runs.
  await client.invalidateQueries();
  await waitFor(() => expect(screen.queryByText("No such file")).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: /Download/ })).toBeInTheDocument();
});

it("holds a placeholder, not a verdict, between the turn's end and its listing", async () => {
  const workspaceFile: PresentedFile = {
    ...projectFile,
    origin: { kind: "agent", workspace_id: "w-1" },
  };
  let answer: (value: ReturnType<typeof listing>) => void = () => {};
  vi.mocked(apiClient.get)
    .mockResolvedValueOnce(listing([]))
    .mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
  const { settle } = show(workspaceFile, true);
  expect(await screen.findByRole("button", { name: "Open" })).toBeInTheDocument();

  settle();

  expect(screen.queryByText(/deleted or moved/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Open" })).not.toBeInTheDocument();
  expect(screen.getByTestId("presented-file")).toHaveAttribute("aria-busy", "true");
  answer(listing(["Quotes/proposal.xlsx"]));
  expect(await screen.findByRole("button", { name: "Open" })).toBeInTheDocument();
  expect(screen.getByTestId("presented-file")).toHaveAttribute("aria-busy", "false");
  expect(screen.queryByText(/deleted or moved/)).not.toBeInTheDocument();
});

it("shows a placeholder while an earlier conversation's card reads its listing", async () => {
  let answer: (value: ReturnType<typeof listing>) => void = () => {};
  vi.mocked(apiClient.get).mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
  show();
  expect(screen.getByTestId("presented-file")).toHaveAttribute("aria-busy", "true");
  expect(screen.queryByRole("button", { name: /Download/ })).not.toBeInTheDocument();
  answer(listing(["proposal.xlsx"]));
  expect(await screen.findByText(/deleted or moved/)).toBeInTheDocument();
  expect(screen.getByTestId("presented-file")).toHaveAttribute("aria-busy", "false");
});

it("parses only the server's reference, never a refusal sentence", () => {
  expect(parsePresentedFile("No file exists at that path.")).toBeNull();
  expect(
    parsePresentedFile(
      JSON.stringify({
        presented_file: {
          origin: { kind: "project", project_id: "p-1" },
          path: "a/b.pdf",
          name: "b.pdf",
          size: null,
        },
        note: "shown",
      }),
    ),
  ).toEqual({
    origin: { kind: "project", project_id: "p-1" },
    path: "a/b.pdf",
    name: "b.pdf",
    size: null,
  });
  expect(
    parsePresentedFile(
      JSON.stringify({ presented_file: { origin: { kind: "agent" }, path: "x" } }),
    ),
  ).toBeNull();
});

it("matches a listing that spells the path with its mount root", () => {
  const items = listing(["/workspace/out/report.pdf", "/workspace/report.pdf"]).items;
  expect(listedEntry(items, "out/report.pdf", "agent")?.path).toBe("/workspace/out/report.pdf");
  expect(listedEntry(items, "/workspace/report.pdf", "agent")?.path).toBe("/workspace/report.pdf");
  expect(listedEntry(items, "missing.pdf", "agent")).toBeNull();
});

it("opens the file in the console's viewer, and closes it", async () => {
  vi.mocked(apiClient.get).mockResolvedValue(listing(["Quotes/proposal.xlsx"]));
  vi.mocked(apiClient.raw).mockResolvedValue(new Response("x"));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Open" }));
  expect(await screen.findByRole("dialog", { name: "proposal.xlsx" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Close viewer" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});
