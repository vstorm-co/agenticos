import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef, type ComponentProps, type ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import { SessionChangedError } from "@/lib/api-error";
import { exportDocument } from "@/lib/artifact-documents-api";
import { useAuthStore, useOrgStore } from "@/stores";
import type { VisualPreview } from "@/lib/visuals-api";

import { DocumentEditor } from "./document-editor";
import { compileValues } from "./app-values";
import { asMarkdown, parseDocument, quoteMarkdown } from "./document-markdown";

const rights = vi.hoisted(() => ({ canViewApps: true }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => rights.canViewApps }),
}));
vi.mock("@/components/chat/viewport-visual-frame", () => ({
  ViewportVisualFrame: ({ title }: VisualPreview) => <span>{title}</span>,
}));
vi.mock("@/lib/file-access", () => ({ saveBlob: vi.fn() }));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

const id = "39b68ecb-8586-40da-a8e3-dc4a60a21b05";
const token = "{{table:" + id + ":" + id + ":" + id + "}}";
const visual: VisualPreview = { title: "Budget", kind: "html", content: "<button>Run</button>" };
const fence = "~~~agenticos-visual\n" + JSON.stringify(visual) + "\n~~~";

function edit(props: Partial<ComponentProps<typeof DocumentEditor>> = {}) {
  const onChange = vi.fn();
  const onCursor = vi.fn();
  const onSelectText = vi.fn();
  const initial = { value: "Hello", onChange, onCursor, onSelectText, ...props };
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const result = render(<DocumentEditor {...initial} />, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  const editor = screen.getByRole("textbox", { name: "Document body" });
  return {
    editor,
    unmount: result.unmount,
    onChange,
    onCursor,
    onSelectText,
    update(next: Partial<typeof initial>) {
      result.rerender(<DocumentEditor {...initial} {...next} />);
    },
  };
}

function button(name: string) {
  return screen.getByRole("button", { name });
}

afterEach(() => {
  rights.canViewApps = true;
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("Document editor", () => {
  it("dismisses the keyboard without clearing the draft", () => {
    const { editor, onChange } = edit();
    editor.focus();
    expect(editor).toHaveFocus();
    const hideKeyboard = button("Hide keyboard");
    expect(fireEvent.mouseDown(hideKeyboard)).toBe(false);
    fireEvent.click(hideKeyboard);
    expect(editor).not.toHaveFocus();
    expect(editor).toHaveTextContent("Hello");
    expect(onChange).not.toHaveBeenCalled();
  });

  it.each([
    ["Hello", "2", "## Hello", "h2"],
    ["## Hello", "0", "Hello", "p"],
  ])("converts %s to block style %s and restores focus", async (value, level, markdown, tag) => {
    const user = userEvent.setup();
    const { editor, onChange } = edit({ value });
    await user.selectOptions(screen.getByRole("combobox", { name: "Text style" }), level);
    expect(editor.querySelector(tag)).toHaveTextContent("Hello");
    expect(onChange).toHaveBeenLastCalledWith(markdown);
    expect(editor).toHaveFocus();
  });

  it("changes typing style at a collapsed cursor without publishing an edit or selection", () => {
    const { onChange, onCursor, onSelectText } = edit();
    fireEvent.click(button("Italic"));
    expect(button("Italic")).toHaveAttribute("aria-pressed", "true");
    expect(onChange).not.toHaveBeenCalled();
    expect(onCursor).not.toHaveBeenCalled();
    expect(onSelectText).not.toHaveBeenCalled();
  });

  it("preserves literal character references when the visual editor rewrites Markdown", () => {
    const doc = parseDocument("R\\&D \\&copy; \\&amp; \\&\\#169; **\\&lt;**");
    expect(doc.textContent).toBe("R&D &copy; &amp; &#169; &lt;");
    expect(parseDocument(asMarkdown(doc)).eq(doc)).toBe(true);
    expect(parseDocument("&copy;").textContent).toBe("©");
  });

  it("keeps literal pipes in table code when editing another paragraph", async () => {
    const user = userEvent.setup();
    const table = [
      "| `a\\|b` | Notes |",
      "| --- | --- |",
      "| `x\\|\\|y` | left \\| right |",
      '| `a\\\\|b` | [Link](https://example.test/ "x\\|y") |',
    ].join("\n");
    const { onChange } = edit({ value: "Hello\n\n" + table + "\n\n`outside|code`" });
    await user.selectOptions(screen.getByRole("combobox", { name: "Text style" }), "2");
    const saved: unknown = onChange.mock.lastCall?.[0];
    if (typeof saved !== "string") throw new Error("Missing Markdown update");
    const reopened = parseDocument(saved);
    expect(reopened.eq(parseDocument("## Hello\n\n" + table + "\n\n`outside|code`"))).toBe(true);
    expect(reopened.child(1).child(0).child(0).textContent).toBe("a|b");
    expect(reopened.child(1).child(1).child(0).textContent).toBe("x||y");
    expect(reopened.child(1).child(2).child(0).textContent).toBe("a\\|b");
    expect(asMarkdown(reopened)).toBe(saved);
  });

  it("round trips headings, tables, links and visual snapshots without loading remote content", () => {
    const value = [
      "# Report",
      "| Month | Amount |\n| --- | ---: |\n| May | **42** |",
      "[Link](https://example.test/) ![Logo](https://example.test/logo.png)",
      fence,
      "~~~agenticos-visual\nnot json\n~~~",
    ].join("\n\n");
    const doc = parseDocument(value);
    expect(parseDocument(asMarkdown(doc)).eq(doc)).toBe(true);
    const { editor, update, onChange, onSelectText } = edit({ value });
    expect(screen.getByRole("heading")).toHaveTextContent("Report");
    expect(screen.getByRole("table")).toHaveTextContent("42");
    expect(editor.querySelector("img[src], a[href], button")).toBeNull();
    expect(editor.querySelector("figure")).toHaveTextContent("Budget");
    expect(editor.querySelector("pre")).toHaveTextContent("not json");
    fireEvent.keyDown(screen.getByText("Budget"), { key: "a", ctrlKey: true });
    expect(onChange).not.toHaveBeenCalled();
    expect(onSelectText).not.toHaveBeenCalled();
    update({ value: "Another version" });
    expect(editor.querySelector("figure")).toBeNull();
  });

  it("quotes the saved Markdown across inline marks and refuses an unmappable selection", () => {
    const value = "Hello **world**";
    const { editor, onSelectText } = edit({ value });
    fireEvent.keyDown(editor, { key: "a", ctrlKey: true });
    expect(onSelectText).toHaveBeenLastCalledWith(value);
    expect(quoteMarkdown(parseDocument("**Hello**"), "**Hello**", 2, 4)).toBe("el");
    expect(quoteMarkdown(parseDocument(value), value, 1, 10)).toBe("");
    expect(quoteMarkdown(parseDocument(value), value, 1, 1)).toBe("");
  });

  it("reports selected text and offsets, supports undo, and resets undo on remote edits", () => {
    const { editor, onChange, onCursor, onSelectText, update } = edit();
    fireEvent.keyDown(editor, { key: "a", ctrlKey: true });
    expect(onSelectText).toHaveBeenLastCalledWith("Hello");
    expect(onCursor).toHaveBeenLastCalledWith(5);
    expect(fireEvent.mouseDown(button("Bold"))).toBe(false);
    fireEvent.click(button("Bold"));
    expect(onChange).toHaveBeenLastCalledWith("**Hello**");
    update({ value: "**Hello**" });
    fireEvent.click(button("Undo"));
    expect(onChange).toHaveBeenLastCalledWith("Hello");
    fireEvent.click(button("Redo"));
    expect(onChange).toHaveBeenLastCalledWith("**Hello**");
    update({ value: "Other user's changes" });
    expect(button("Undo")).toBeDisabled();
    expect(editor).toHaveTextContent("Other user's changes");
    expect(onChange).toHaveBeenCalledTimes(3);
  });

  it("updates remote cursors and read-only table values without modifying source or anchors", () => {
    const value = "Hello\n\n**Team** " + token;
    const { editor, onChange, onSelectText, update } = edit({
      value,
      editors: [
        { id: "alice", name: "Alice", position: 9 },
        { id: "missing", name: "Offline", position: null },
        { id: "old", name: "Stale", position: 9999 },
      ],
      resolveText: (source) => source.replaceAll(token, "42"),
    });
    const cursor = screen.getByText("Alice").parentElement;
    expect(cursor?.previousSibling?.textContent).toBe("Tea");
    expect(cursor).toHaveAttribute("aria-hidden", "true");
    expect(editor).not.toHaveTextContent("Offline");
    expect(editor).not.toHaveTextContent("Stale");
    expect(screen.getByText("42")).toBeVisible();
    update({
      editors: [{ id: "alice", name: "Alice", position: 0 }],
      resolveText: (source) => source.replaceAll(token, "<img src=x>"),
    });
    expect(screen.getByText("Alice").parentElement?.previousSibling).toBeNull();
    expect(screen.queryByText("42")).toBeNull();
    expect(screen.getByText("<img src=x>")).toBeVisible();
    expect(editor.querySelector("img")).toBeNull();
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.keyDown(editor, { key: "a", ctrlKey: true });
    expect(onSelectText).toHaveBeenLastCalledWith(value);
    fireEvent.click(button("Italic"));
    expect(onChange).toHaveBeenCalledWith(expect.stringContaining(token));
    expect(onChange).not.toHaveBeenCalledWith(expect.stringContaining("Alice"));
    expect(onChange).not.toHaveBeenCalledWith(expect.stringContaining("img src"));
    update({ value, editors: [], resolveText: (source) => source });
    expect(screen.queryByText("Alice")).toBeNull();
    expect(editor.querySelector(".app-document-reference")).toBeNull();
  });

  it("inserts a field at the current selection and releases the insert command on unmount", () => {
    const insertField = createRef<(token: string) => void>();
    const { editor, onChange, unmount } = edit({ insertField });
    fireEvent.keyDown(editor, { key: "a", ctrlKey: true });
    const insert = insertField.current;
    if (!insert) throw new Error("Missing field insertion command");
    act(() => insert(token));
    expect(onChange).toHaveBeenLastCalledWith(token);
    unmount();
    expect(insertField.current).toBeNull();
    act(() => insert("Late field"));
    expect(onChange).toHaveBeenCalledOnce();
  });

  it("keeps the editor usable without the App permission required by Word conversion", () => {
    rights.canViewApps = false;
    edit();
    expect(screen.queryByText("DOCX")).toBeNull();
    expect(button("Bold")).toBeEnabled();
  });

  it.each(["session", "org"])(
    "discards a download that finishes after the %s changed",
    async (boundary) => {
      const generation = useAuthStore.getState().sessionGeneration;
      const org = useOrgStore.getState().activeOrgId;
      const response = new Response("private");
      const buffer = Promise.withResolvers<Blob>();
      vi.spyOn(response, "blob").mockReturnValue(buffer.promise);
      vi.spyOn(apiClient, "raw").mockResolvedValue(response);
      try {
        const download = exportDocument("private");
        await waitFor(() => expect(response.blob).toHaveBeenCalled());
        if (boundary === "session") useAuthStore.setState({ sessionGeneration: generation + 1 });
        else useOrgStore.setState({ activeOrgId: "another" });
        buffer.resolve(new Blob(["private"]));
        await expect(download).rejects.toBeInstanceOf(SessionChangedError);
        expect(saveBlob).not.toHaveBeenCalled();
      } finally {
        useAuthStore.setState({ sessionGeneration: generation });
        useOrgStore.setState({ activeOrgId: org });
      }
    },
  );

  it("keeps unavailable references out of document exports", async () => {
    const user = userEvent.setup();
    edit({ value: token, exportSource: null });
    await user.click(button("DOCX"));
    expect(screen.getByRole("menuitem", { name: "Download DOCX" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("inserts DOCX at the current selection and exports live table values on demand", async () => {
    const upload = vi.spyOn(apiClient, "upload").mockResolvedValue({ content: "# Imported" });
    const raw = vi.spyOn(apiClient, "raw").mockResolvedValue(new Response("docx"));
    const user = userEvent.setup();
    const file = new File(["word"], "report.docx");
    const { onChange } = edit({
      value: "Total " + token,
      resolveText: (source) => source.replaceAll(token, "**pending** | B"),
      exportSource: compileValues("Total " + token, false, new Map([[token, "**pending** | B"]])),
    });
    await user.click(button("DOCX"));
    await user.click(screen.getByRole("menuitem", { name: "Download DOCX" }));
    expect(raw).toHaveBeenCalledWith("/apps/documents/export", {
      method: "POST",
      body: { content: "Total &#42;&#42;pending&#42;&#42; &#124; B" },
    });
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(expect.anything(), "document.docx"));
    const picker = screen.getByLabelText("Insert from DOCX");
    const open = vi.spyOn(picker, "click");
    await user.click(button("DOCX"));
    await user.click(screen.getByRole("menuitem", { name: "Insert from DOCX" }));
    expect(open).toHaveBeenCalledOnce();
    fireEvent.change(picker, { target: { files: [] } });
    expect(upload).not.toHaveBeenCalled();
    fireEvent.change(picker, { target: { files: [file] } });
    await waitFor(() =>
      expect(onChange).toHaveBeenCalledWith(expect.stringContaining("# Imported")),
    );
    expect(upload).toHaveBeenCalledWith("/apps/documents/import", file);
    expect(onChange).toHaveBeenCalledWith(expect.stringContaining(token));
  });

  it("reports a refused import and leaves the document intact", async () => {
    vi.spyOn(apiClient, "upload").mockRejectedValue(new Error("Bad file"));
    const { editor, onChange } = edit();
    const file = new File(["x"], "invalid.docx");
    fireEvent.change(screen.getByLabelText("Insert from DOCX"), { target: { files: [file] } });
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(editor).toHaveTextContent("Hello");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("keeps the picker open during a retry and distinguishes a failed read from an empty list", async () => {
    const get = vi
      .spyOn(apiClient, "get")
      .mockRejectedValueOnce(new Error("Offline"))
      .mockResolvedValueOnce({ items: [] });
    const user = userEvent.setup();
    const { onChange } = edit();
    await user.click(button("Insert a visual"));
    await user.click(await screen.findByRole("menuitem", { name: "Try again" }));
    expect(await screen.findByRole("menuitem", { name: "No recent visuals" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(get).toHaveBeenCalledTimes(2);
    expect(get).toHaveBeenLastCalledWith("/visuals?limit=24");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("fetches a visual only after the user picks it and inserts a portable snapshot", async () => {
    const get = vi
      .spyOn(apiClient, "get")
      .mockResolvedValueOnce({ items: [{ id: "a", title: "Budget" }] })
      .mockResolvedValueOnce(visual);
    const user = userEvent.setup();
    const { onChange, editor } = edit();
    expect(get).not.toHaveBeenCalled();
    await user.click(button("Insert a visual"));
    await user.click(await screen.findByRole("menuitem", { name: "Budget" }));
    expect(get).toHaveBeenLastCalledWith("/visuals/a/preview");
    await waitFor(() => expect(onChange).toHaveBeenCalledWith(expect.stringContaining(fence)));
    expect(editor.querySelector("figure")).toHaveTextContent("Budget");
  });
});

it("pins only unique quotes, including marked text, without editing the document", () => {
  let resize: () => void = () => {
    throw Error("No observer");
  };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {}
      disconnect() {}
      unobserve() {}
    },
  );
  const onOpenThread = vi.fn();
  const threads = ["**First** step", "missing", "step"].map((quote, index) => ({
    quote,
    id: String(index),
    author: index === 1 ? "" : "Marta",
    author_id: index === 0 ? "marta" : null,
  }));
  const onChange = vi.fn();
  edit({ value: "# **First** step\n\nNext step", threads, onOpenThread, onChange });
  const markers = screen.getAllByRole("button", { name: /Comments · Marta/ });
  expect(markers).toHaveLength(1);
  vi.unstubAllGlobals();
  const pin = document.querySelector<HTMLElement>("[data-thread-anchor]");
  if (!pin) throw Error("Missing comment position");
  vi.spyOn(pin, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 32, 1, 1));
  resize();
  expect(markers[0]).toHaveStyle({ top: "28px" });
  expect(fireEvent.mouseDown(markers[0]!)).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: /First/ }));
  expect(onOpenThread).toHaveBeenCalledWith("0");
  expect(onChange).not.toHaveBeenCalled();
});

it("turns off editing without dropping document annotations or replacing the editor", () => {
  const onChange = vi.fn();
  const threads = [{ id: "a", author: "Editor", author_id: null, quote: "sample" }];
  const { editor: body, update } = edit({ value: "A sample", threads, onChange });
  update({ previewing: true });
  expect(body).toHaveAttribute("contenteditable", "false");
  expect(body.querySelector(".app-quote")).toHaveTextContent("sample");
  update({ previewing: false });
  expect(screen.getByRole("textbox")).toBe(body);
  expect(body).toHaveAttribute("contenteditable", "true");
  expect(onChange).not.toHaveBeenCalled();
});
