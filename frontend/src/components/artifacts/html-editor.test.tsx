import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, it, expect, vi } from "vitest";

import { HtmlEditor } from "./html-editor";
import { inspectHtml } from "./html-editor-source";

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
  it.each([
    ["<body><style>.x{color:red}</style><script>hidden()</script></body>", "</body>", false],
    [
      "<body><main><figure data-app-file='invalid'></figure><img alt='Photo'></main></body>",
      "</main>",
      true,
    ],
    ["<section data-slide><svg><rect/></svg></section>", "</section>", true],
  ] as const)(
    "projects streamed content without changing insertion offsets in %s",
    (source, end, visible) => {
      const page = inspectHtml(source);
      expect(page.previewNodes() !== null).toBe(visible);
      expect(page.insertion(undefined, 0)).toBe(source.indexOf(end));
    },
  );

  it("keeps dynamic content out of the live frame's tree and handles malformed custom tags", () => {
    const page = inspectHtml(
      '<x-! onclick="no()"><style>.card{display:block}</style><p>Text</p><script>no()</script></x-!>',
    );
    expect(page.previewNodes()).toMatchObject([
      { tag: "div", children: [{ tag: "style" }, { tag: "p", children: ["Text"] }] },
    ]);
    expect(JSON.stringify(page.previewNodes())).not.toContain("no()");
  });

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
    expect(preview()).toContain(`data-app-block="${prefix.length}"`);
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
    expect(frame).toHaveAttribute("sandbox", "allow-scripts");
    expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(preview()).toContain(
      "default-src 'none'; img-src data: blob:; media-src blob:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
    );
    expect(preview()).toContain(":where(:root){color-scheme:light dark}");
    expect(preview()).toContain("<style>p {font-weight: bold}</style>");
    expect(preview()).toContain("data:image/png;base64,AA==");
    expect(preview()?.match(/<script/g)).toHaveLength(1);
    expect(preview()).toMatch(
      /script-src 'nonce-([a-f0-9]+)'">[\s\S]*<script nonce="\1" data-channel="[\da-f-]+">/,
    );
    expect(preview()).not.toMatch(
      /https:|javascript:|<base|refresh|<iframe|onerror|show\(\)|fake/i,
    );
  });

  it("keeps custom elements and graphics when selecting a different slide", async () => {
    const user = userEvent.setup();
    const prefix =
      '<section data-slide><note-box>One</note-box></section><section class="slide" hidden><svg><rect width="8"/></svg><h2>';
    const suffix = "</h2></section><script>custom()</script>";
    const { current } = edit(prefix + "Two" + suffix);
    expect(screen.getByRole("textbox")).toHaveValue("One");
    await user.click(screen.getByRole("button", { name: "Slide 2" }));
    expect(screen.getByRole("textbox")).toHaveValue("Two");
    expect(preview()).toContain('<rect width="8">');
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Second" } });
    expect(current()).toBe(prefix + "Second" + suffix);
  });

  it("clears the text selection for slides that contain only graphics", async () => {
    edit(
      "<section data-slide><h2>First</h2></section><section data-slide><svg><rect/></svg></section>",
    );
    await userEvent.click(screen.getByRole("button", { name: "Slide 2" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(preview()).toContain("<rect");
  });

  it("uses the host CSP nonce solely on the trusted preview script", () => {
    const script = document.createElement("script");
    script.nonce = "c3JjZG9jLXByZXZpZXc=";
    document.head.append(script);
    try {
      edit('<p>Text</p><script nonce="unsafe">run()</script>');
      expect(preview()).toContain('nonce="' + script.nonce + '"');

      expect(preview()).not.toContain("run()");
    } finally {
      script.remove();
    }
  });

  it("keeps a read-only preview when no safe text range exists", () => {
    const source = "<p>Mixed <br> text</p><p>Unclosed";
    const { current } = edit(source);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(preview()).toContain("Mixed <br> text");
    expect(current()).toBe(source);
  });
});

it("shows a read-only HTML slide projection with the same page selected on return", () => {
  const change = vi.fn();
  const view = (previewing: boolean) => (
    <HtmlEditor
      value="<section data-slide><h1>One</h1></section><section data-slide><h1>Two</h1></section>"
      previewing={previewing}
      onChange={change}
      onSelectText={vi.fn()}
    />
  );
  const { rerender } = render(view(false));
  fireEvent.click(screen.getByRole("button", { name: "Slide 2" }));
  rerender(view(true));
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getByRole("button", { name: "Slide 2" })).toHaveAttribute("aria-pressed", "true");
  rerender(view(false));
  expect(screen.getByRole("textbox")).toHaveValue("Two");
  expect(change).not.toHaveBeenCalled();
});
