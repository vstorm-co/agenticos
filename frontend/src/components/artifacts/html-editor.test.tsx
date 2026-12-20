import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, it, expect, vi } from "vitest";

import { HtmlEditor } from "./html-editor";

function edit(initial: string) {
  let latest = initial;
  const onSelect = vi.fn();
  function Editor() {
    const [value, setValue] = useState(initial);
    return (
      <HtmlEditor
        value={value}
        onChange={(v) => {
          latest = v;
          setValue(v);
        }}
        onSelectText={onSelect}
      />
    );
  }
  render(<Editor />);
  return { current: () => latest, onSelect };
}

function preview() {
  return screen.getByTitle("Preview").getAttribute("srcdoc");
}

describe("HTML visual editor", () => {
  it("edits an empty heading in place, encodes new text and forwards selections", () => {
    const { current, onSelect } = edit("<!doctype html>\n<H1 class='intro'></H1>");
    const field = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Text" });
    expect(field).toHaveValue("");
    fireEvent.change(field, { target: { value: "R&D </H1><script>" } });
    expect(current()).toBe(
      "<!doctype html>\n<H1 class='intro'>R&amp;D &lt;/H1&gt;&lt;script&gt;</H1>",
    );
    expect(field).toHaveValue("R&D </H1><script>");
    expect(preview()).not.toContain("<script>");
    field.focus();
    field.setSelectionRange(0, 0);
    fireEvent.select(field);
    expect(onSelect).not.toHaveBeenCalled();
    field.setSelectionRange(0, 3);
    fireEvent.select(field);
    expect(onSelect).toHaveBeenLastCalledWith("R&D");
    fireEvent.change(screen.getByLabelText("Color"), { target: { value: "#123456" } });
    expect(current()).toContain(`<H1 style="color:#123456" class='intro'>`);
  });

  it("targets a table cell without rewriting identical text, handlers or scripts", async () => {
    const user = userEvent.setup();
    const prefix = `<script>run("A & B")</script><p>A &amp; B</p>\r\n<table><tr>`;
    const suffix = "</td></tr></table>";
    const { current } = edit(prefix + "<td onclick='show()'>A &amp; B" + suffix);
    await user.selectOptions(
      screen.getByRole("combobox"),
      screen.getByRole("option", { name: "2. <td> A & B" }),
    );
    const size = screen.getByRole("spinbutton", { name: "Font size" });
    fireEvent.change(size, { target: { value: "18" } });
    fireEvent.change(screen.getByLabelText("Color"), { target: { value: "#a0b0c0" } });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Revenue" } });
    expect(current()).toBe(
      prefix + `<td style="font-size:18px;color:#a0b0c0" onclick='show()'>Revenue` + suffix,
    );
    expect(preview()).toContain(`[data-app-block="${prefix.length}"]`);
    expect(preview()).toContain(">Revenue</td>");
    expect(preview()).not.toContain("show()");
  });

  it("updates the winning inline declaration and ignores out-of-range font sizes", () => {
    const start = `<p style='font-family:"A;B"; color: #abc !important; color: red; font-size: 15px !important' id="foo">Hello</p>`;
    const { current } = edit(start);
    const size = screen.getByRole("spinbutton");
    const color = screen.getByLabelText("Color");
    expect(size).toHaveValue(15);
    expect(color).toHaveValue("#aabbcc");
    fireEvent.change(size, { target: { value: "" } });
    fireEvent.change(size, { target: { value: "900" } });
    expect(current()).toBe(start);
    fireEvent.blur(size);
    expect(size).toHaveValue(15);
    fireEvent.change(size, { target: { value: "23" } });
    fireEvent.change(color, { target: { value: "#654321" } });
    expect(current()).toBe(
      `<p style="font-family:&quot;A;B&quot;; color: #654321 !important; color: red; font-size: 23px !important" id="foo">Hello</p>`,
    );
  });

  it("preserves unsupported inline CSS when adding a font size", () => {
    const { current } = edit('<p style="broken; padding: 4px;">Heading</p>');
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "16" } });
    expect(current()).toBe('<p style="broken; padding: 4px;font-size:16px">Heading</p>');
  });

  it("offers only text leaves and isolates the preview from navigation, scripts and remote assets", () => {
    edit(`<!doctype html><base href="https://example.com/">
      <meta http-equiv="refresh" content="0;url=https://example.com/">
      <link rel="preload" href="https://example.com/">
      <style>p {font-weight: bold}</style>
      <p data-app-block="fake">Before <strong>Editable</strong> after</p>
      <a href="javascript:show()" ping="https://example.com/">Link</a>
      <img onerror="show()" src="https://example.com/" srcset="https://example.com/">
      <img src="data:image/png;base64,AA==">
      <svg><script>show()</script></svg>
      <form action="https://example.com/"><input formaction="https://example.com/"></form>
      <iframe src="https://example.com/"></iframe>
      <script>show()</script>`);
    expect(screen.getAllByRole("option")).toHaveLength(2);
    expect(screen.getByRole("textbox")).toHaveValue("Editable");
    const frame = screen.getByTitle("Preview");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(preview()).toContain(
      "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
    );
    expect(preview()).toContain("<style>p {font-weight: bold}</style>");
    expect(preview()).toContain("data:image/png;base64,AA==");
    expect(preview()).not.toMatch(
      /https:|javascript:|<base|refresh|<script|<iframe|onerror|show\(\)|fake/i,
    );
  });

  it("keeps a read-only preview when no safe text range exists", () => {
    const source = "<p>Mixed <br> text</p><p>Unclosed";
    const { current } = edit(source);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(preview()).toContain("Mixed <br> text");
    expect(current()).toBe(source);
  });
});
