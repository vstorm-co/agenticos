import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { listProjectFiles } from "@/lib/projects-api";
import type { WorkspaceFiles } from "@/lib/sandbox-workspaces-api";
import { readFileText } from "@/lib/workspace-files";
import { WorkspaceGraph } from "./workspace-graph";

vi.mock("@/hooks/use-resolved-theme", () => ({ useResolvedTheme: () => "light" }));
vi.mock("@/lib/projects-api", () => ({ listProjectFiles: vi.fn() }));
vi.mock("@/lib/workspace-files", () => ({
  readFileText: vi.fn(),
  textKey: (_source: unknown, path: string) => ["text", path],
  bytesKey: (_source: unknown, path: string) => ["bytes", path],
  workspaceFileAccess: (_source: unknown, path: string) => ({ path }),
}));
vi.mock("@/components/files", async (original) => ({
  ...(await original<typeof import("@/components/files")>()),
  FileViewer: ({ file, onClose }: { file: { path: string }; onClose: () => void }) => (
    <div role="dialog" aria-label={file.path}>
      <button onClick={onClose}>Close viewer</button>
    </div>
  ),
}));

const file = (path: string) => ({ path, size: 100, is_dir: false, modified_at: null });
const listing: WorkspaceFiles = {
  items: [file("notes/plan.md"), file("notes/deal.md"), file("readme.md"), file("legal/2026.pdf")],
  total: 4,
  bytes_total: 400,
  scope: "project",
  backend: "state",
  owner_label: "Wiki",
  unreadable_reason: null,
  truncated: false,
};
const TEXT: Record<string, string> = {
  "notes/plan.md": "---\ntitle: Plan\ntags: [research]\n---\nStarts from the price in [[deal]]",
  "notes/deal.md": "# Deal\n[contract](../legal/2026.pdf)\n\n[[missing]]",
  "readme.md": "# Readme",
};

beforeEach(() => {
  vi.mocked(listProjectFiles).mockReset().mockResolvedValue(listing);
  vi.mocked(readFileText)
    .mockReset()
    .mockImplementation(async (_, path) => ({ content: TEXT[path] ?? "", truncated: false }));
});

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const result = render(
    <QueryClientProvider client={client}>
      <WorkspaceGraph
        source={{ kind: "project", id: "p" }}
        renderEditor={(path) => <button>Edit {path}</button>}
      />
    </QueryClientProvider>,
  );
  return { ...result, refresh: () => client.invalidateQueries() };
}

describe("the files as areas", () => {
  it("shows folders with their files, and the other files a note links to", async () => {
    mount();
    expect(await screen.findByRole("button", { name: "Deal" })).toBeInTheDocument();
    for (const folder of ["notes", "legal", "Root folder"])
      expect(screen.getByText(folder)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2026.pdf" })).toBeInTheDocument();
    expect(vi.mocked(readFileText).mock.calls.every(([, path]) => path.endsWith(".md"))).toBe(true);
  });

  it("brings forward what a file is linked to while it is pointed at", async () => {
    const { container } = mount();
    const plan = await screen.findByRole("button", { name: "Plan" });
    const bold = () => container.querySelectorAll("path.stroke-foreground").length;
    expect(bold()).toBe(0);
    fireEvent.pointerEnter(plan);
    expect(bold()).toBe(1);
    fireEvent.pointerLeave(plan);
    fireEvent.focus(plan);
    expect(bold()).toBe(1);
    fireEvent.blur(plan);
    expect(bold()).toBe(0);
  });

  it("fades what a search leaves out and opens the first match on Enter", async () => {
    mount();
    const search = await screen.findByRole("textbox", { name: "Find a file" });
    const user = userEvent.setup();
    await user.type(search, "#research");
    expect(screen.getByRole("button", { name: "Readme" })).toHaveClass("opacity-25");
    expect(screen.getByRole("button", { name: "Plan" })).not.toHaveClass("opacity-25");
    await user.type(search, "zzz{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("No matching files");
    await user.clear(search);
    await user.type(search, "plan{Enter}");
    expect(screen.getByRole("heading", { name: /Plan and what it is connected to/ })).toBeVisible();
  });
});

describe("one file and what it is connected to", () => {
  it("says why each file is there, follows them and goes back to all files", async () => {
    mount();
    const user = userEvent.setup();
    fireEvent.click(await screen.findByRole("button", { name: "Deal" }));
    const mentions = screen.getByRole("region", { name: "Mentioned in" });
    expect(mentions).toHaveTextContent("Starts from the price in deal");
    const uses = screen.getByRole("region", { name: "Uses" });
    expect(uses).toHaveTextContent("Used here");
    expect(screen.getByText("missing — missing from this scan")).toBeVisible();
    expect(screen.getByRole("button", { name: "Edit notes/deal.md" })).toBeVisible();

    await user.click(within(uses).getByRole("button", { name: /2026\.pdf/ }));
    expect(screen.getByRole("heading", { name: /2026\.pdf and what/ })).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Edit/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open file" }));
    expect(await screen.findByRole("dialog", { name: "legal/2026.pdf" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Close viewer" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "All files" }));
    fireEvent.click(await screen.findByRole("button", { name: "Readme" }));
    await user.click(screen.getByRole("button", { name: /Not linked to other files yet/ }));
    expect(await screen.findByRole("dialog", { name: "readme.md" })).toBeVisible();
  });

  it("returns to the areas when the file is deleted", async () => {
    const { refresh } = mount();
    fireEvent.click(await screen.findByRole("button", { name: "Plan" }));
    vi.mocked(listProjectFiles).mockResolvedValue({ ...listing, items: [file("readme.md")] });
    await refresh();
    expect(await screen.findByRole("textbox", { name: "Find a file" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Plan" })).not.toBeInTheDocument();
  });
});

describe("what the graph could not read", () => {
  it("labels an incomplete graph and invalid metadata rather than claiming a complete one", async () => {
    vi.mocked(listProjectFiles).mockResolvedValue({
      ...listing,
      truncated: true,
      items: [file("a.md"), file("failed.md"), { ...file("large.md"), size: 999999 }],
    });
    vi.mocked(readFileText).mockImplementation(async (_, path) => {
      if (path === "failed.md") throw new Error("unreadable");
      return { content: "---\ntitle: [broken\n---\n# Body", truncated: false };
    });
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid YAML frontmatter");
    await userEvent.click(screen.getByText("This graph is incomplete"));
    expect(screen.getByText("Skipped: large.md")).toBeVisible();
    expect(screen.getByText("Could not read: failed.md")).toBeVisible();
  });

  it("hides what it had read if a refresh loses access, and permits a retry", async () => {
    const { refresh } = mount();
    await screen.findByRole("button", { name: "Deal" });
    vi.mocked(listProjectFiles).mockRejectedValueOnce(new Error("denied"));
    await refresh();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not read this workspace");
    expect(screen.queryByRole("button", { name: "Deal" })).not.toBeInTheDocument();
    await userEvent.click(within(alert).getByRole("button"));
    expect(await screen.findByRole("button", { name: "Deal" })).toBeInTheDocument();
  });

  it("distinguishes an empty workspace from a read failure", async () => {
    vi.mocked(listProjectFiles).mockResolvedValue({ ...listing, items: [] });
    mount();
    expect(screen.getByRole("status")).toHaveTextContent("Reading Markdown notes");
    expect(await screen.findByText("No linked files yet")).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
