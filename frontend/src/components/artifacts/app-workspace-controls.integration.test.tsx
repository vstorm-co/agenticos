import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLayoutEffect, useState, type ComponentProps, type PropsWithChildren } from "react";
import { toast } from "sonner";
import { afterEach, expect, it, vi } from "vitest";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { apiClient } from "@/lib/api-client";
import type { ArtifactVersion } from "@/types/artifact";
import type { Draft } from "@/hooks/use-app-workspace";
import type { DocumentEditor } from "./document-editor";
import type { HtmlEditor } from "./html-editor";
import type { LinkData } from "./app-values";
import { AppWorkspace } from "./app-workspace";
import { createDeck } from "./slide-format";

const push = vi.fn();
const id = "ce34e203-3849-455e-96b6-6b305278a565";
const token = "{{table:" + id + ":" + id + ":" + id + "}}";
const inserted = vi.fn();
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: vi.fn(() => false) }));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push }) }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/components/sharing/sharing-panel", () => ({ SharingPanel: () => <p>Grant editor</p> }));
vi.mock("@/hooks/use-members", () => ({ useMembers: () => ({ members: [] }) }));
vi.mock("@/hooks/use-agents", () => ({ useAgents: () => ({ agents: [] }) }));
vi.mock("./document-editor", () => ({
  DocumentEditor: function Document({
    insertField,
    onCursor,
    threads,
    onOpenThread,
  }: ComponentProps<typeof DocumentEditor>) {
    useLayoutEffect(() => {
      if (insertField) insertField.current = inserted;
      return () => {
        if (insertField) insertField.current = null;
      };
    }, [insertField]);
    return (
      <>
        <button onClick={() => onCursor?.(3)}>Place caret</button>
        {threads?.map((thread) => (
          <button key={thread.id} onClick={() => onOpenThread?.(thread.id)}>
            Open note
          </button>
        ))}
      </>
    );
  },
}));
vi.mock("./html-editor", () => ({
  HtmlEditor: function Html({ onAsk, renderThread }: ComponentProps<typeof HtmlEditor>) {
    const [thread, setThread] = useState<string | null>(null);
    return (
      <>
        <div>HTML editor</div>
        <button onClick={async () => setThread((await onAsk?.("Shorter", "blue")) ?? "none")}>
          Ask here
        </button>
        {thread}
        {thread && renderThread?.(thread, { x: 10, y: 10 }, () => setThread(null))}
      </>
    );
  },
}));
vi.mock("./slide-editor", () => ({ SlideEditor: () => <div>Slide editor</div> }));
vi.mock("@/lib/tables-api", () => ({
  getTable: async () => ({ id, name: "Research", columns: [{ id, label: "Stage" }] }),
  getRecord: async () => ({ id, table_id: id, values: { [id]: "Frozen" } }),
}));
vi.mock("./app-values", async (actual) => ({
  ...(await actual<typeof import("./app-values")>()),
  LinkData: ({ insert, freeze, current }: ComponentProps<typeof LinkData>) => (
    <>
      <button onClick={() => insert(token)}>Insert value</button>
      <button disabled={current.rendered === null} onClick={freeze}>
        Freeze
      </button>
    </>
  ),
}));

const version: ArtifactVersion = {
  id: "version",
  number: 1,
  media_type: "text/markdown",
  size_bytes: 31,
  run_id: null,
  restored_from: null,
  consent_state: "not_needed",
  created_at: "2026-03-01T10:00:00Z",
};
const base: Draft = {
  revision: 1,
  base_version_id: null,
  content: "Red blue",
  published: false,
  outdated: false,
  media_type: "text/markdown",
};
/** What the editor's header keeps behind "App controls". */
async function choose(name: string) {
  const controls = await screen.findByRole("button", { name: "App controls" });
  await waitFor(() => expect(controls).toBeEnabled());
  await userEvent.click(controls);
  await userEvent.click(screen.getByRole("menuitem", { name }));
}

function openWorkspace(
  change: Partial<Draft> = {},
  published: boolean | { content: string } = false,
  backHref = "/apps",
  comments: {
    id: string;
    quote: string;
    author: string;
    body: string;
    resolved: boolean;
    parent_id: string | null;
  }[] = [],
  onView?: () => void,
) {
  let draft = { ...base, ...change };
  const post = vi.spyOn(apiClient, "post").mockImplementation(async () => ({
    draft,
    editors: Array.from({ length: 6 }, (_, index) => ({
      id: String(index),
      name: "Editor " + index,
      position: index,
      avatar_url: index ? null : "/avatar.png",
    })),
  }));
  vi.spyOn(apiClient, "put").mockImplementation(async (_path, body) => {
    if (
      !body ||
      typeof body !== "object" ||
      !("content" in body) ||
      typeof body.content !== "string"
    )
      throw new Error("Expected draft content");
    draft = { ...draft, revision: draft.revision + 1, content: body.content };
    return draft;
  });
  vi.spyOn(apiClient, "get").mockImplementation(async (path) => {
    if (path === "/apps/" + id + "/template" && typeof published === "object") {
      return { title: "Report", media_type: "text/markdown", content: published.content };
    }
    return path.includes("/comments") ? { access: "edit", comments } : [];
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  function Wrapper({ children }: PropsWithChildren) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  render(
    <AppWorkspace
      app={{
        id,
        title: "Notebook",
        current_version: published ? version : null,
        can_edit: true,
        public_url: null,
        visibility: "org",
      }}
      onPublished={vi.fn()}
      initialQuote=""
      showDiscussion={false}
      threadId={null}
      backHref={backHref}
      onView={onView}
    />,
    { wrapper: Wrapper },
  );
  return { post };
}
const button = (name: string) => screen.getByRole("button", { name });
afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.mocked(usePhoneLayout).mockReturnValue(false);
});

it.each([
  [createDeck("Report"), "Slide editor"],
  ["<p>Text</p>", "HTML editor"],
])("chooses the correct editor for HTML variant %#", async (content, label) => {
  openWorkspace({ media_type: "text/html", content });
  expect(await screen.findByText(label)).toBeVisible();
  fireEvent.click(button("Back"));
  expect(push).toHaveBeenCalledWith("/apps");
});

it.each([true, false])(
  "opens history, link, sharing and discussion panels on a phone (%s)",
  async (phone) => {
    const user = userEvent.setup();
    vi.mocked(usePhoneLayout).mockReturnValue(phone);
    const backHref = phone ? "/chat?id=123" : "/apps";
    openWorkspace({}, true, backHref);
    expect(await screen.findByText("+1")).toBeVisible();
    expect(screen.getByTitle("Editor 0")).toBeInTheDocument();
    await user.click(await screen.findByText("Place caret"));
    for (const [name, child] of [
      ["Edit history", "No edits yet"],
      ["Share", "Grant editor"],
      ["Link data", "Insert value"],
    ] as const) {
      await choose(name);
      const dialog = within(await screen.findByRole("dialog"));
      expect(await dialog.findByText(child)).toBeInTheDocument();
      if (name === "Link data") {
        await user.click(dialog.getByText(child));
        expect(inserted).toHaveBeenCalledWith(token);
      } else await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
    await user.click(button("Comments"));
    await user.click(await screen.findByText("Published version"));
    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith(
        "/apps/" + id + "/comments?version_id=version",
        expect.anything(),
      ),
    );
    await user.click(button("Close"));
    await user.click(button("Back"));
    expect(push).toHaveBeenCalledWith(backHref);
  },
);

it("inserts a field at the raw selection, freezes its value and cancels publishing", async () => {
  const user = userEvent.setup();
  const { post } = openWorkspace();
  await waitFor(() => expect(button("Publish changes")).toBeEnabled());
  await user.click(button("Publish changes"));
  await user.click(button("Cancel"));
  expect(post).not.toHaveBeenCalledWith(
    expect.stringContaining("/publish"),
    expect.anything(),
    expect.anything(),
  );
  await choose("Source");
  const input = screen.getByRole("textbox", { name: "Source" });
  fireEvent.change(input, { target: { value: "Good day" } });
  fireEvent.select(input, { target: { selectionStart: 5, selectionEnd: 8 } });
  expect(button("Publish changes")).toBeEnabled();
  await waitFor(() => expect(apiClient.put).toHaveBeenCalled(), { timeout: 3000 });
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("All changes saved"));
  expect(input).toHaveValue("Good day");
  await user.click(button("Comments"));
  await user.click(await screen.findByRole("button", { name: "Clear" }));
  await user.click(button("Close"));
  await choose("Link data");
  await user.click(button("Insert value"));
  expect(input).toHaveValue("Good " + token);
  await choose("Link data");
  await waitFor(() => expect(button("Freeze")).toBeEnabled());
  await user.click(button("Freeze"));
  expect(input).toHaveValue("Good Frozen");
});

it("offers a private copy on conflict and only leaves the original once creation succeeds", async () => {
  const user = userEvent.setup();
  const { post } = openWorkspace({ outdated: true });
  const copy = await screen.findByRole("button", { name: "Save a copy" });
  const failed = vi.spyOn(toast, "error");
  post.mockRejectedValueOnce(new Error("network")).mockResolvedValueOnce({ id });
  await user.click(copy);
  await waitFor(() => expect(failed).toHaveBeenCalledOnce());
  expect(push).not.toHaveBeenCalled();
  await user.click(copy);
  await waitFor(() => expect(push).toHaveBeenCalledWith("/apps/" + id));
  expect(post).toHaveBeenCalledWith(
    "/apps/drafts",
    { title: "Notebook", media_type: "text/markdown", content: base.content },
    expect.anything(),
  );
});

it("copies attachments from the original App when saving a conflicting draft", async () => {
  const content = "app-file:7d2ef158-4eab-436f-87fd-71cff2ff423d";
  const { post } = openWorkspace({ outdated: true, content });
  const copy = await screen.findByRole("button", { name: "Save a copy" });
  post.mockResolvedValueOnce({ id });
  await userEvent.click(copy);
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/apps/drafts",
      {
        title: "Notebook",
        media_type: "text/markdown",
        content,
        copy_files_from: id,
      },
      expect.anything(),
    ),
  );
});

it("keeps actions visible when typing and gates the exact revision in the publish dialog", async () => {
  const user = userEvent.setup();
  const { post } = openWorkspace({}, true);
  await choose("Source");
  const field = screen.getByRole("textbox", { name: "Source" });
  const publish = button("Publish changes");
  const comments = button("Comments");
  for (const value of ["First", "Second", "Last"]) {
    fireEvent.change(field, { target: { value } });
    expect(button("Publish changes")).toBe(publish);
    expect(button("Comments")).toBe(comments);
    expect(publish).toBeEnabled();
    expect(comments).toBeEnabled();
  }
  await user.click(publish);
  const confirm = within(screen.getByRole("dialog")).getByRole("button", {
    name: "Publish changes",
  });
  expect(confirm).toBeDisabled();
  await waitFor(() => expect(confirm).toBeEnabled(), { timeout: 3000 });
  expect(post).not.toHaveBeenCalledWith(
    expect.stringContaining("/publish"),
    expect.anything(),
    expect.anything(),
  );
  await user.click(button("Cancel"));
  expect(field).toHaveValue("Last");
});

it("keeps the panel closed until an open thread in the document margin is clicked", async () => {
  const note = {
    id: "anchor",
    quote: "blue",
    author: "Jo",
    body: "Check the data",
    resolved: false,
    parent_id: null,
  };
  openWorkspace({}, false, "/apps", [
    note,
    { ...note, id: "reply", body: "Checking now", parent_id: note.id },
    { ...note, id: "other", resolved: true, body: "Done" },
    { ...note, id: "general", quote: "", body: "General feedback" },
  ]);
  const marker = await screen.findByText("Open note");
  expect(screen.queryByText(note.body)).toBeNull();
  fireEvent.click(marker);
  expect(await screen.findByText(note.body)).toBeVisible();
  expect(screen.getByText("Checking now")).toBeVisible();
});

it("previews the page itself while nothing in it changed, and the changes once it did", async () => {
  const user = userEvent.setup();
  const view = vi.fn();
  openWorkspace({ published: true, base_version_id: version.id }, true, "/apps", [], view);
  await user.click(await screen.findByRole("button", { name: "Preview" }));
  expect(view).toHaveBeenCalledOnce();
  await choose("Source");
  fireEvent.change(screen.getByRole("textbox", { name: "Source" }), {
    target: { value: "changed" },
  });
  await user.click(screen.getByRole("button", { name: "Preview" }));
  expect(view).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "Preview" })).toHaveAttribute("aria-pressed", "true");
});

it.each(["Frozen", "Previous"])(
  "only offers to republish changed linked values (published %s)",
  async (content) => {
    openWorkspace({ published: true, content: token, base_version_id: version.id }, { content });
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/apps/" + id + "/template"));
    if (content === "Frozen") {
      await choose("Link data");
      await waitFor(() => expect(button("Freeze")).toBeEnabled());
      // What it says is what is published, so there is nothing to offer.
      expect(screen.queryByRole("button", { name: "Publish changes" })).toBeNull();
    } else await waitFor(() => expect(button("Publish changes")).toBeEnabled());
  },
);

it("offers retry without dropping the editor after a failed autosave", async () => {
  const user = userEvent.setup();
  openWorkspace();
  vi.mocked(apiClient.put).mockRejectedValueOnce(new Error("network"));
  await choose("Source");
  const field = screen.getByRole("textbox", { name: "Source" });
  fireEvent.change(field, { target: { value: "changed" } });
  await user.click(await screen.findByRole("button", { name: "Retry" }));
  expect(field).toHaveValue("changed");
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("All changes saved"));
});
it("blocks a missing linked field and shows a notice", async () => {
  openWorkspace({ content: token.slice(0, -14) + "000000000001}}" });
  expect(await screen.findByText("Some values could not be loaded.")).toBeVisible();
  expect(button("Publish changes")).toBeDisabled();
});
it("uses the current value in a publish confirmation", async () => {
  const user = userEvent.setup();
  openWorkspace({ content: token });
  const publish = button("Publish changes");
  await waitFor(() => expect(publish).toBeEnabled());
  await user.click(publish);
  expect(await screen.findByText("Frozen")).toBeVisible();
});

it("does not publish a revision that changed while the confirmation was open", async () => {
  const user = userEvent.setup();
  const { post } = openWorkspace();
  vi.mocked(apiClient.put).mockResolvedValueOnce({
    ...base,
    revision: 2,
    content: "Merged with another editor",
  });
  await choose("Source");
  fireEvent.change(screen.getByRole("textbox", { name: "Source" }), {
    target: { value: "Local copy" },
  });
  await user.click(button("Publish changes"));
  const modal = within(screen.getByRole("dialog"));
  expect(await modal.findByRole("alert")).toHaveTextContent("draft changed");
  expect(modal.getByRole("button", { name: "Publish changes" })).toBeDisabled();
  expect(post).not.toHaveBeenCalledWith(
    expect.stringContaining("/publish"),
    expect.anything(),
    expect.anything(),
  );
});

it.each([
  { format: "document", draft: {} },
  { format: "slides", draft: { media_type: "text/html", content: createDeck("Report") } },
  { format: "page", draft: { media_type: "text/html", content: "<p>Text</p>" } },
] as const)(
  "keeps the $format header controls in place when switching modes",
  async ({ draft }) => {
    openWorkspace(draft);
    const preview = await screen.findByRole("button", { name: "Preview" });
    const controls = () => within(screen.getByRole("banner")).getAllByRole("button");
    const original = controls();
    fireEvent.click(preview);
    expect(controls()).toEqual(original);
    fireEvent.click(button("Edit"));
    expect(controls()).toEqual(original);
  },
);

it.each([true, false])("keeps Link data in its place during preview (phone %s)", async (phone) => {
  vi.mocked(usePhoneLayout).mockReturnValue(phone);
  openWorkspace();
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Preview" }));
  await user.click(button("App controls"));
  const link = screen.getByRole("menuitem", { name: "Link data" });
  expect(link).toHaveAttribute("aria-disabled", "true");
  expect(screen.getAllByRole("menuitem").map((item) => item.textContent.trim())).toEqual([
    "Share",
    "Edit history",
    "Link data",
    "Source",
  ]);
});

it("returns to the same draft from preview and starts a comment at a selected passage", async () => {
  openWorkspace({ content: "Quarterly report" });
  const preview = await screen.findByRole("button", { name: "Preview" });
  fireEvent.click(preview);
  expect(preview).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(button("Edit"));
  await choose("Source");
  const field = screen.getByRole("textbox", { name: "Source" });
  field.focus();
  fireEvent.select(field, { target: { selectionStart: 10, selectionEnd: 16 } });
  fireEvent.keyUp(field, { key: "Shift" });
  fireEvent.click(button("Add a comment"));
  expect(await screen.findByRole("textbox", { name: "Add a comment" })).toHaveFocus();
  expect(screen.getByText("report")).toBeVisible();
  expect(apiClient.put).not.toHaveBeenCalled();
});

it("dismisses a comment shortcut over rendered text and reopens it after selection", async () => {
  openWorkspace({ content: "Quarterly report" });
  const text = await screen.findByText("Place caret");
  const range = document.createRange();
  range.selectNodeContents(text);
  range.getBoundingClientRect = () => new DOMRect(10, 80, 40, 16);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  try {
    fireEvent.pointerUp(text);
    expect(button("Add a comment")).toBeVisible();
    fireEvent.keyUp(text, { key: "Escape" });
    expect(screen.queryByRole("button", { name: "Add a comment" })).toBeNull();
    fireEvent.keyUp(text, { key: "ArrowRight", shiftKey: true });
    fireEvent.click(button("Add a comment"));
    expect(await screen.findByRole("textbox", { name: "Add a comment" })).toHaveFocus();
    expect(screen.getAllByText("Place caret")).toHaveLength(2);
  } finally {
    selection.removeAllRanges();
  }
});

it("asks about one element of the page and opens the thread beside it", async () => {
  const note = {
    id: "asked",
    quote: "blue",
    author: "Jo",
    body: "Shorter",
    resolved: false,
    parent_id: null,
  };
  const { post } = openWorkspace(
    { media_type: "text/html", content: "<p>blue</p>" },
    false,
    "/apps",
    [note],
  );
  const ask = await screen.findByRole("button", { name: "Ask here" });
  post.mockRejectedValueOnce(new Error("network"));
  await userEvent.click(ask);
  expect(await screen.findByText("none")).toBeVisible();
  expect(screen.queryByRole("dialog", { name: "Comments" })).toBeNull();
  post.mockResolvedValueOnce({ id: "asked" });
  await userEvent.click(ask);
  const bubble = await screen.findByRole("dialog", { name: "Comments" });
  expect(bubble).toHaveFocus();
  expect(post).toHaveBeenLastCalledWith(
    "/apps/" + id + "/comments",
    expect.objectContaining({ body: "Shorter", quote: "blue", version_id: null }),
    expect.anything(),
  );
  fireEvent.keyDown(bubble, { key: "a" });
  expect(bubble).toBeVisible();
  fireEvent.keyDown(bubble, { key: "Escape" });
  expect(screen.queryByRole("dialog", { name: "Comments" })).toBeNull();
});
