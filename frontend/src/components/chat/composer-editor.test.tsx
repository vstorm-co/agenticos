import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Mentionable } from "@/types/mention";
import { ComposerEditor, messageOf, type ComposerEditorHandle } from "./composer-editor";

vi.mock("@/components/agents/agent-avatar", () => ({ AgentAvatar: () => <span /> }));

const NOTION: Mentionable = { kind: "mcp", id: "n", name: "Notion" };

/** The editor under a parent that holds its message, as the composer does. */
function Harness({
  initial = "",
  mentions = [],
  onCaret,
  handle,
  disabled,
  readOnly,
}: {
  initial?: string;
  mentions?: Mentionable[];
  onCaret?: (caret: number) => void;
  handle?: React.Ref<ComposerEditorHandle>;
  disabled?: boolean;
  readOnly?: boolean;
}) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <ComposerEditor
        ref={handle}
        value={value}
        mentions={mentions}
        onChange={(text, caret) => {
          setValue(text);
          onCaret?.(caret);
        }}
        placeholder="Type a message..."
        disabled={disabled}
        readOnly={readOnly}
      />
      <button type="button" onClick={() => setValue("set from outside")}>
        outside
      </button>
    </>
  );
}

const box = () => screen.getByRole("textbox", { name: "Type a message..." });
const chips = (kind: string) =>
  [...box().querySelectorAll<HTMLElement>(`[data-chip="${kind}"]`)].map(
    (chip) => chip.dataset.text,
  );

describe("phone drafts", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("applies only the latest editor measurement on the next frame and cancels pending writes", () => {
    vi.useFakeTimers();
    const phone = Object.assign(new EventTarget(), { matches: true });
    vi.stubGlobal("matchMedia", () => phone);
    const observe = vi.fn();
    const disconnect = vi.fn();
    type EditorEntry = { borderBoxSize: { blockSize: number }[] };
    const observeSize = vi.fn<(callback: (entries: EditorEntry[]) => void) => void>();
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe = observe;
        disconnect = disconnect;
        constructor(callback: (entries: EditorEntry[]) => void) {
          observeSize(callback);
        }
      },
    );
    const view = render(
      <div data-main-composer>
        <Harness />
      </div>,
    );
    const editor = box();
    const shell = editor.parentElement!;
    const height = () => shell.style.getPropertyValue("--draft-height");
    expect(observe).toHaveBeenCalledWith(editor, { box: "border-box" });
    const resize = observeSize.mock.calls[0]![0];
    const measure = (blockSize: number) => resize([{ borderBoxSize: [{ blockSize }] }]);
    measure(32);
    measure(72);
    expect(height()).toBe("");
    vi.advanceTimersToNextFrame();
    expect(height()).toBe("72px");
    Object.defineProperty(editor, "offsetHeight", { value: 44 });
    resize([]);
    vi.advanceTimersToNextFrame();
    expect(height()).toBe("44px");
    phone.matches = false;
    phone.dispatchEvent(new Event("change"));
    expect(height()).toBe("");
    expect(disconnect).toHaveBeenCalledOnce();
    phone.matches = true;
    phone.dispatchEvent(new Event("change"));
    expect(observe).toHaveBeenCalledTimes(2);
    measure(48);
    vi.advanceTimersToNextFrame();
    expect(height()).toBe("48px");
    measure(0);
    vi.advanceTimersToNextFrame();
    expect(height()).toBe("");
    measure(120);
    view.unmount();
    vi.advanceTimersToNextFrame();
    expect(height()).toBe("");
    expect(disconnect).toHaveBeenCalledTimes(2);
  });

  it("lets a phone control focus and dismiss the draft programmatically", () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness handle={handle} initial="Draft" />);
    handle.current?.focus({ preventScroll: true });
    expect(box()).toHaveFocus();
    handle.current?.blur();
    expect(box()).not.toHaveFocus();
  });

  it("highlights only live words and a newly inserted transcript without changing the draft", () => {
    const highlights = new Map<string, Set<Range>>();
    vi.stubGlobal("CSS", { ...CSS, highlights });
    vi.stubGlobal("Highlight", Set);
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: !query.includes("reduced-motion"),
    }));
    const marked = () => Array.from(highlights.get("composer-transcript") ?? [], String);
    const props = { mentions: [], onChange: vi.fn(), placeholder: "Type a message..." };
    const view = render(<ComposerEditor {...props} value={"Draft \u200Bhello there"} listening />);
    expect(marked()).toEqual(["there"]);
    const dictated = { at: 17, length: 11 };
    view.rerender(<ComposerEditor {...props} value="Draft hello there!" dictated={dictated} />);
    expect(marked()).toEqual(["hello", "there"]);
    expect(messageOf(box())).toBe("Draft hello there!");
    view.rerender(<ComposerEditor {...props} value="Draft hello there!" dictated={null} />);
    expect(marked()).toEqual([]);
    expect(props.onChange).not.toHaveBeenCalled();
  });
});

describe("the composer's editor", () => {
  it("reads a plain caret without cloning the draft on every input", () => {
    const onCaret = vi.fn();
    render(<Harness initial="A😀 B" onCaret={onCaret} />);
    const editor = box();
    window.getSelection()?.collapse(editor.firstChild, 3);
    const clone = vi.spyOn(Range.prototype, "cloneContents");
    try {
      fireEvent.input(editor);
      expect(onCaret).toHaveBeenLastCalledWith(3);
      expect(clone).not.toHaveBeenCalled();
    } finally {
      clone.mockRestore();
    }
  });

  it("shows its placeholder only while empty", async () => {
    render(<Harness />);
    expect(screen.getByText("Type a message...")).toBeInTheDocument();
    await userEvent.type(box(), "hi");
    expect(screen.queryByText("Type a message...")).toBeNull();
    expect(messageOf(box())).toBe("hi");
  });

  it("lets IME confirm text without sending or inserting a newline", () => {
    const keyDown = vi.fn();
    render(
      <ComposerEditor
        value=""
        mentions={[]}
        onChange={vi.fn()}
        onKeyDown={keyDown}
        placeholder="Type a message..."
      />,
    );
    fireEvent.compositionStart(box());
    expect(screen.queryByText("Type a message...")).toBeNull();
    fireEvent.keyDown(box(), { key: "Enter", isComposing: true });
    expect(keyDown).not.toHaveBeenCalled();
    fireEvent.compositionEnd(box());
    fireEvent.keyDown(box(), { key: "Enter", isComposing: true });
    expect(keyDown).not.toHaveBeenCalled();
    fireEvent.keyDown(box(), { key: "Enter", keyCode: 229 });
    expect(keyDown).not.toHaveBeenCalled();
    expect(messageOf(box())).toBe("");
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(keyDown).toHaveBeenCalledOnce();
  });

  it("makes an address a chip once something follows it, so it can still be typed", async () => {
    render(<Harness />);
    await userEvent.type(box(), "see https://github.com/acme/repo");
    expect(chips("link")).toEqual([]);

    await userEvent.type(box(), " now");
    expect(chips("link")).toEqual(["https://github.com/acme/repo"]);
    expect(messageOf(box())).toBe("see https://github.com/acme/repo now");
    const chip = box().querySelector('[data-chip="link"]')!;
    expect(chip).toHaveTextContent("github.com/acme/repo");
    expect(chip).toHaveAttribute("contenteditable", "false");
  });

  it("draws a picked mention as its name, and reads it back as the token", () => {
    render(<Harness initial="ask @Notion please" mentions={[NOTION]} />);
    expect(chips("mention")).toEqual(["@Notion"]);
    expect(box().querySelector('[data-chip="mention"]')).toHaveTextContent("Notion");
    expect(messageOf(box())).toBe("ask @Notion please");
  });

  it("takes a value set from outside, caret and all", async () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness handle={handle} />);
    act(() => handle.current!.focus());
    await userEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(messageOf(box())).toBe("set from outside");
  });

  it("starts a new line on Enter and keeps a trailing one", async () => {
    const onCaret = vi.fn();
    render(<Harness onCaret={onCaret} />);
    await userEvent.type(box(), "one{Enter}");
    expect(messageOf(box())).toBe("one\n");
    // The browser draws a trailing break only with a line under it.
    expect(box().querySelector("br[data-sentinel]")).not.toBeNull();
    await userEvent.type(box(), "two");
    expect(messageOf(box())).toBe("one\ntwo");
    expect(onCaret).toHaveBeenLastCalledWith(7);
  });

  it("pastes and drops as plain text, never markup", async () => {
    render(<Harness />);
    await userEvent.click(box());
    await userEvent.paste("<b>bold</b>");
    expect(messageOf(box())).toBe("<b>bold</b>");
    expect(box().querySelector("b")).toBeNull();

    const transfer = { files: [], getData: () => " dropped" } as unknown as DataTransfer;
    fireEvent.drop(box(), { dataTransfer: transfer });
    expect(messageOf(box())).toBe("<b>bold</b> dropped");
  });

  it("leaves a dropped file to whoever handles files", () => {
    render(<Harness initial="x" />);
    const transfer = {
      files: [new File(["a"], "a.txt")],
      getData: () => "",
    } as unknown as DataTransfer;
    expect(fireEvent.drop(box(), { dataTransfer: transfer })).toBe(true);
    expect(messageOf(box())).toBe("x");
  });

  it("does nothing on a formatting shortcut", () => {
    render(<Harness initial="x" />);
    expect(fireEvent.keyDown(box(), { key: "b", metaKey: true })).toBe(false);
    expect(fireEvent.keyDown(box(), { key: "B", ctrlKey: true })).toBe(false);
    expect(fireEvent.keyDown(box(), { key: "a" })).toBe(true);
  });

  it("waits for an input method to finish before reading what it wrote", () => {
    const onCaret = vi.fn();
    render(<Harness onCaret={onCaret} />);
    fireEvent.compositionStart(box());
    box().textContent = "にほ";
    fireEvent.input(box());
    expect(onCaret).not.toHaveBeenCalled();
    // A value set from outside mid-composition waits too: the DOM is the input method's.
    fireEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(box().textContent).toBe("にほ");
    box().textContent = "日本";
    fireEvent.compositionEnd(box());
    expect(messageOf(box())).toBe("日本");
    expect(onCaret).toHaveBeenCalledOnce();
  });

  it("puts the caret after a chip that spans the offset it is asked for", () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness handle={handle} initial="ask @Notion now" mentions={[NOTION]} />);
    act(() => handle.current!.setCaret(6));
    const selection = window.getSelection()!;
    // Right after the chip: the editor's third child is the text that follows it.
    expect(selection.focusNode).toBe(box());
    expect(selection.focusOffset).toBe(2);

    act(() => handle.current!.setCaret(2));
    expect(selection.focusNode?.textContent).toBe("ask ");
    expect(selection.focusOffset).toBe(2);

    act(() => handle.current!.setCaret(99));
    expect(selection.focusNode).toBe(box());
  });

  it("reads what a browser wrapped in blocks and breaks as lines", () => {
    render(<Harness />);
    box().innerHTML = "<div>one</div><div>two<br>three</div><p>four</p><!-- x --><br>";
    fireEvent.input(box());
    expect(messageOf(box())).toBe("one\ntwo\nthree\nfour");
  });

  it("reads a chip that names nothing as nothing", () => {
    render(<Harness />);
    box().innerHTML = 'a<span data-chip="mention">ghost</span>b';
    fireEvent.input(box());
    expect(messageOf(box())).toBe("ab");
  });

  it("hands a paste and a key to the composer first, and leaves what it took", async () => {
    const onPaste = vi.fn((event: React.ClipboardEvent) => event.preventDefault());
    const onKeyDown = vi.fn((event: React.KeyboardEvent) => event.preventDefault());
    function Taken() {
      const [value, setValue] = useState("");
      return (
        <ComposerEditor
          value={value}
          mentions={[]}
          onChange={setValue}
          onPaste={onPaste}
          onKeyDown={onKeyDown}
          placeholder="Type a message..."
        />
      );
    }
    render(<Taken />);
    await userEvent.click(box());
    await userEvent.paste("a whole document");
    expect(onPaste).toHaveBeenCalledOnce();
    expect(messageOf(box())).toBe("");
    // A key the composer took - a menu's Enter - is not also a new line.
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(messageOf(box())).toBe("");
  });

  it("writes at the end when the caret is somewhere else on the page", () => {
    const onCaret = vi.fn();
    render(<Harness initial="start" onCaret={onCaret} />);
    window.getSelection()!.removeAllRanges();
    const transfer = { files: [], getData: () => " end" } as unknown as DataTransfer;
    fireEvent.drop(box(), { dataTransfer: transfer });
    expect(messageOf(box())).toBe("start end");

    fireEvent.compositionStart(box());
    fireEvent.compositionEnd(box());
    expect(onCaret).toHaveBeenLastCalledWith(9);
  });

  it("keeps the caret where it was when typing rebuilds the chips", async () => {
    const onCaret = vi.fn();
    render(<Harness onCaret={onCaret} />);
    await userEvent.type(box(), "https://a.io then");
    expect(chips("link")).toEqual(["https://a.io"]);
    expect(onCaret).toHaveBeenLastCalledWith(17);
    await userEvent.keyboard("!");
    expect(messageOf(box())).toBe("https://a.io then!");
  });

  it("steps over a trailing break to the end", () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness handle={handle} initial={"one\n"} />);
    act(() => handle.current!.setCaret(10));
    expect(window.getSelection()!.focusNode).toBe(box());
  });

  it("copies canonical URL and mention chips, then preserves them through cut and paste", () => {
    const initial = "siema http://localhost:3018/chat @Notion ";
    render(<Harness initial={initial} mentions={[NOTION]} />);
    expect(chips("link")).toEqual(["http://localhost:3018/chat"]);
    const range = document.createRange();
    range.selectNodeContents(box());
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);
    let copied = "";
    const clipboardData = {
      setData: vi.fn((kind: string, text: string) => {
        expect(kind).toBe("text/plain");
        copied = text;
      }),
      getData: () => copied,
    };
    fireEvent.copy(box(), { clipboardData });
    expect(copied).toBe(initial);
    fireEvent.cut(box(), { clipboardData });
    expect(messageOf(box())).toBe("");
    fireEvent.paste(box(), { clipboardData });
    expect(messageOf(box())).toBe(initial);
    expect(chips("link")).toEqual(["http://localhost:3018/chat"]);
    expect(chips("mention")).toEqual(["@Notion"]);
  });

  it("leaves the clipboard alone when no editor selection exists", () => {
    render(<Harness initial="Keep this message" />);
    window.getSelection()?.removeAllRanges();
    const clipboardData = { setData: vi.fn() };
    fireEvent.copy(box(), { clipboardData });
    fireEvent.cut(box(), { clipboardData });
    const unavailable = vi.spyOn(window, "getSelection").mockReturnValueOnce(null);
    try {
      fireEvent.copy(box(), { clipboardData });
    } finally {
      unavailable.mockRestore();
    }
    expect(clipboardData.setData).not.toHaveBeenCalled();
    expect(messageOf(box())).toBe("Keep this message");
  });

  it.each(["disabled", "readOnly"] as const)("does not cut a %s draft", (mode) => {
    render(
      <Harness
        initial="Protected draft"
        disabled={mode === "disabled"}
        readOnly={mode === "readOnly"}
      />,
    );
    const range = document.createRange();
    range.selectNodeContents(box());
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);
    const clipboardData = { setData: vi.fn() };
    fireEvent.cut(box(), { clipboardData });
    expect(clipboardData.setData).not.toHaveBeenCalled();
    expect(messageOf(box())).toBe("Protected draft");
  });

  it("is not editable while disabled", () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness handle={handle} disabled />);
    const focus = vi.spyOn(box(), "focus");
    handle.current?.focus();
    expect(focus).not.toHaveBeenCalled();
    expect(box()).toHaveAttribute("contenteditable", "false");
    expect(box()).toHaveAttribute("aria-disabled", "true");
  });

  it("does nothing when asked after it is gone", () => {
    const handle = createRef<ComposerEditorHandle>();
    const { unmount } = render(<Harness handle={handle} />);
    const held = handle.current!;
    unmount();
    expect(() => {
      held.focus();
      held.setCaret(1);
    }).not.toThrow();
  });
});

describe("the editor's selection", () => {
  it("reads the selection inside it, and falls back to where it was left otherwise", () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness initial="hello world" handle={handle} />);
    const text = box().firstChild!;
    const select = (node: Node, from: number, to: number) => {
      const range = document.createRange();
      range.setStart(node, from);
      range.setEnd(node, to);
      const selection = window.getSelection()!;
      selection.removeAllRanges();
      selection.addRange(range);
    };

    select(text, 0, 5);
    expect(handle.current!.selection()).toEqual({ from: 0, to: 5 });

    // Leaving the box - for the `+` menu, say - keeps where the selection was.
    fireEvent.blur(box());
    const outside = screen.getByRole("button", { name: "outside" }).firstChild!;
    select(outside, 0, 3);
    expect(handle.current!.selection()).toEqual({ from: 0, to: 5 });

    // Nothing selected anywhere: still the place it was left.
    window.getSelection()!.removeAllRanges();
    expect(handle.current!.selection()).toEqual({ from: 0, to: 5 });
  });
});

describe("Markdown drafts", () => {
  it("replaces the selected part of a list item without continuing the marker", () => {
    render(<Harness initial="- first" />);
    const text = box().firstChild!;
    window.getSelection()!.setBaseAndExtent(text, 2, text, 7);
    fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
    expect(messageOf(box())).toBe("- \n");
  });

  it.each([
    ["- first", "- first\n- "],
    ["* first", "* first\n* "],
    ["  9. first", "  9. first\n  10. "],
    ["first\n  - ", "first\n"],
    ["```yaml\n- first", "```yaml\n- first\n"],
  ])("continues or ends %j with Shift+Enter", (initial, expected) => {
    render(<Harness initial={initial} />);
    fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
    expect(messageOf(box())).toBe(expected);
  });

  it("moves a nested item around a mention, preserving text and caret", () => {
    const handle = createRef<ComposerEditorHandle>();
    render(<Harness initial={"- ticket\n* @Notion issue"} handle={handle} mentions={[NOTION]} />);
    handle.current?.setCaret(18);
    fireEvent.keyDown(box(), { key: "Tab" });
    expect(messageOf(box())).toBe("- ticket\n  * @Notion issue");
    expect(handle.current?.selection()).toEqual({ from: 20, to: 20 });
    fireEvent.keyDown(box(), { key: "Tab", shiftKey: true });
    expect(messageOf(box())).toBe("- ticket\n* @Notion issue");
    expect(handle.current?.selection()).toEqual({ from: 18, to: 18 });
    fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
    expect(messageOf(box())).toBe("- ticket\n* @Notion\n*  issue");
  });

  it("removes the empty marker on Backspace and leaves other keys native", () => {
    render(<Harness initial={"- first\n2. "} />);
    fireEvent.keyDown(box(), { key: "Backspace" });
    expect(messageOf(box())).toBe("- first\n");
    expect(fireEvent.keyDown(box(), { key: "Tab" })).toBe(true);
    expect(fireEvent.keyDown(box(), { key: "Backspace" })).toBe(true);
  });

  it("keeps literal links inside code when the surrounding prose has chips", () => {
    const value =
      "https://before.test \n```js\nconst url = 'https://code.test ';\n```\nhttps://after.test ";
    render(<Harness initial={value} />);
    expect(chips("link")).toEqual(["https://before.test", "https://after.test"]);
    expect(messageOf(box())).toBe(value);
  });
});

it("leaves non-empty bullet deletion to the browser and reverts a root indent", () => {
  const handle = createRef<ComposerEditorHandle>();
  const initial = "```txt\nexample\n```\n- item\nnext";
  render(<Harness initial={initial} handle={handle} />);
  handle.current?.setCaret(initial.indexOf("item"));
  expect(fireEvent.keyDown(box(), { key: "Backspace" })).toBe(true);
  fireEvent.keyDown(box(), { key: "Tab", shiftKey: true });
  expect(messageOf(box())).toBe(initial);
  fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
  expect(messageOf(box())).toBe(initial.replace("- item", "- \n- item"));
});
