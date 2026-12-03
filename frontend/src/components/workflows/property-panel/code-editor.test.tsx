import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import type { CodeLanguage } from "@/lib/workflows/code-editing";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";

import { CodeEditor } from "./code-editor";

function Harness({
  initial = "",
  language = "python",
  argKeys = [],
  withActionCalls = false,
  compact = false,
  disabled = false,
  onChange = vi.fn(),
}: {
  initial?: string;
  language?: CodeLanguage;
  argKeys?: string[];
  withActionCalls?: boolean;
  compact?: boolean;
  disabled?: boolean;
  onChange?: (next: string) => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <CodeEditor
        id="code"
        language={language}
        label="Code"
        value={value}
        argKeys={argKeys}
        compact={compact}
        disabled={disabled}
        actionCalls={
          withActionCalls
            ? [
                <option key="read" value="read(id=...)">
                  Read
                </option>,
                <option key="list" value="list_items()">
                  List
                </option>,
              ]
            : undefined
        }
        onChange={(next) => {
          onChange(next);
          setValue(next);
        }}
      />
      <button type="button">after</button>
    </>
  );
}

const editor = () => screen.getByRole("textbox", { name: "Code" }) as HTMLTextAreaElement;

describe("CodeEditor", () => {
  it("keeps short action scripts compact while bounding long scripts without losing text", () => {
    const { rerender } = render(<Harness compact initial="args" />);
    expect(editor().parentElement).toHaveStyle({ height: "144px" });
    rerender(
      <CodeEditor
        id="code"
        language="python"
        label="Code"
        compact
        value={"args\n".repeat(40)}
        argKeys={[]}
        onChange={vi.fn()}
      />,
    );
    expect(editor().parentElement).toHaveStyle({ height: "344px" });
    expect(editor()).toHaveValue("args\n".repeat(40));
  });

  it("inserts action calls at the selection and selects the argument placeholder", async () => {
    render(<Harness initial="row = old" withActionCalls />);
    editor().focus();
    editor().setSelectionRange(6, 9);
    const calls = screen.getByRole("combobox", { name: "Insert function call at cursor" });

    fireEvent.change(calls, { target: { value: "" } });
    expect(editor()).toHaveValue("row = old");

    await userEvent.selectOptions(calls, "read(id=...)");

    expect(editor()).toHaveValue("row = read(id=...)");
    expect(editor()).toHaveFocus();
    expect(editor().value.slice(editor().selectionStart, editor().selectionEnd)).toBe("...");

    editor().setSelectionRange(6, editor().value.length);
    await userEvent.selectOptions(calls, "list_items()");
    expect(editor()).toHaveValue("row = list_items()");
    expect(editor().selectionStart).toBe(editor().value.length);
    expect(editor().selectionEnd).toBe(editor().value.length);
  });

  it("edits the same script in full view, with function insertion and numbered lines", async () => {
    const user = userEvent.setup();
    render(<Harness compact withActionCalls initial={"first\nsecond"} />);
    editor().setSelectionRange(6, 12);
    const trigger = screen.getByRole("button", { name: "Full view" });
    await user.click(trigger);

    const dialog = within(screen.getByRole("dialog", { name: "Code" }));
    const fullEditor = dialog.getByRole<HTMLTextAreaElement>("textbox", { name: "Code" });
    const gutter = dialog.getByTestId("code-line-numbers");
    expect(fullEditor).toHaveFocus();
    expect(fullEditor.value.slice(fullEditor.selectionStart, fullEditor.selectionEnd)).toBe(
      "second",
    );
    expect(gutter.textContent).toBe("1\n2");

    await user.selectOptions(
      dialog.getByRole("combobox", { name: "Insert function call at cursor" }),
      "list_items()",
    );
    await user.keyboard("{Enter}third");
    expect(gutter.textContent).toBe("1\n2\n3");
    fullEditor.scrollTop = 40;
    fireEvent.scroll(fullEditor);
    expect(gutter).toHaveStyle({ transform: "translateY(-40px)" });

    await user.click(dialog.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    expect(editor()).toHaveValue("first\nlist_items()\nthird");
  });

  it("lets Escape and Tab leave the full-view textarea without closing the step editor", async () => {
    const user = userEvent.setup();
    render(
      <Dialog defaultOpen>
        <DialogContent aria-describedby={undefined}>
          <DialogTitle>Step</DialogTitle>
          <Harness compact />
        </DialogContent>
      </Dialog>,
    );
    await user.click(screen.getByRole("button", { name: "Full view" }));
    const fullView = screen.getByRole("dialog", { name: "Code" });
    await user.keyboard("{Escape}{Tab}");
    expect(within(fullView).getByRole("button", { name: "Done" })).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Code" })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Step" })).toBeInTheDocument();
  });

  it("lets readers open and select a script without enabling editing", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness compact disabled initial="args" withActionCalls onChange={onChange} />);
    expect(editor()).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Full view" }));

    const dialog = within(screen.getByRole("dialog", { name: "Code" }));
    const field = dialog.getByRole<HTMLTextAreaElement>("textbox", { name: "Code" });
    expect(field).toHaveFocus();
    expect(field).toHaveAttribute("readonly");
    expect(dialog.getByRole("combobox", { name: "Insert function call at cursor" })).toBeDisabled();
    field.select();
    expect(field.selectionEnd - field.selectionStart).toBe(4);
    await user.keyboard("{Backspace}{Enter}");
    expect(onChange).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("indents with Tab, keeps indentation on Enter and closes brackets", async () => {
    render(<Harness />);
    await userEvent.click(editor());
    await userEvent.keyboard("if x:{Enter}f({Enter}");
    expect(editor().value).toBe("if x:\n    f(\n        \n    )");
    await userEvent.keyboard("{Backspace}{Backspace}{Backspace}{Backspace}{Backspace}");
    await userEvent.keyboard("{Tab}");
    expect(editor().value).toBe(`if x:\n    f(\n${" ".repeat(7)}\n    )`);
  });

  it("types a closer over the one already there, and erases an empty pair at once", async () => {
    render(<Harness initial="" language="javascript" />);
    await userEvent.click(editor());
    await userEvent.keyboard("g[[]");
    expect(editor().value).toBe("g[]");
    await userEvent.keyboard("{ArrowLeft}{Backspace}");
    expect(editor().value).toBe("g");
  });

  it("scrolls its highlighted copy with the text", () => {
    const { container } = render(<Harness initial={"x\n".repeat(60)} />);
    const underlay = container.querySelector("pre") as HTMLPreElement;
    editor().scrollTop = 120;
    editor().scrollLeft = 8;
    fireEvent.scroll(editor());
    expect([underlay.scrollTop, underlay.scrollLeft]).toEqual([120, 8]);
  });

  it("marks the bracket beside the caret and its match, scrolled with the text", async () => {
    render(<Harness initial={"f(a)\n".repeat(40)} />);
    editor().scrollTop = 60;
    await userEvent.click(editor());
    editor().setSelectionRange(2, 2);
    fireEvent.select(editor());

    const layer = screen.getByTestId("bracket-match");
    expect([...layer.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual(["(", ")"]);
    expect(layer.scrollTop).toBe(60);
    editor().scrollTop = 90;
    fireEvent.scroll(editor());
    expect(layer.scrollTop).toBe(90);

    editor().setSelectionRange(0, 0);
    fireEvent.select(editor());
    expect(screen.queryByTestId("bracket-match")).not.toBeInTheDocument();
  });

  it("lets Tab leave once Escape is pressed", async () => {
    render(<Harness />);
    await userEvent.click(editor());
    await userEvent.keyboard("{Escape}{Tab}");
    expect(screen.getByRole("button", { name: "after" })).toHaveFocus();
  });

  it("leaves shortcuts with a modifier to the browser", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    await userEvent.click(editor());
    await userEvent.keyboard("{Control>}({/Control}");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("offers the keys of args as one is typed, by keyboard and by pointer", async () => {
    render(<Harness argKeys={["name", "score"]} />);
    await userEvent.click(editor());
    await userEvent.keyboard("args[['");
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "name",
      "score",
    ]);
    await userEvent.keyboard("{ArrowDown}{ArrowUp}{ArrowUp}{Enter}");
    expect(editor().value).toBe("args['score']");

    await userEvent.keyboard(" + args[['n");
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["name"]);
    await userEvent.pointer({ keys: "[MouseLeft]", target: screen.getByRole("option") });
    expect(editor().value).toBe("args['score'] + args['name']");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("completes a dotted key in JavaScript with Tab, and hides the list on Escape", async () => {
    render(<Harness language="javascript" argKeys={["rows"]} />);
    await userEvent.click(editor());
    await userEvent.keyboard("args.r");
    expect(screen.getByRole("listbox")).toBeVisible();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    await userEvent.keyboard("o{Tab}");
    expect(editor().value).toBe("args.rows");
  });
});
