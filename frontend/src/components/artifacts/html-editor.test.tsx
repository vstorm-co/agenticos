import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ComponentProps } from "react";
import { describe, it, expect, vi } from "vitest";

import { connectHtmlFrame } from "@/test-utils/html-frame";
import type { Comment } from "./app-discussion";
import { HtmlEditor } from "./html-editor";
import { inspectHtml, pageColours } from "./html-editor-source";

function edit(initial: string, props: Partial<ComponentProps<typeof HtmlEditor>> = {}) {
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
        {...props}
      />
    );
  }
  render(<Editor />);
  const frame = connectHtmlFrame();
  frame.connect();
  return { current: () => latest, onSelect, ...frame };
}

/** Opens the panel from the bar beside the chosen element. */
function editText() {
  fireEvent.click(screen.getByRole("button", { name: "Edit text" }));
  return within(screen.getByRole("complementary"));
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

  it("puts a new file after the chosen paragraph, never inside a cell", () => {
    const source = "<main><p>Text</p><table><tr><td>Cell</td></tr></table></main>";
    const { blocks, insertion } = inspectHtml(source);
    expect(insertion(blocks[0], 0)).toBe(source.indexOf("<table>"));
    expect(insertion(blocks[1], 0)).toBe(source.indexOf("</main>"));
  });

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
    const { current, onSelect, pick, sent } = edit("<!doctype html>\n<H1 class='intro'></H1>");
    const before = preview();
    pick(0, { size: 28 });
    const panel = editText();
    const field = panel.getByRole<HTMLTextAreaElement>("textbox", { name: "Title" });
    expect(field).toHaveValue("");
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "R&D </H1><script>" } });
    expect(current()).toBe(
      "<!doctype html>\n<H1 class='intro'>R&amp;D &lt;/H1&gt;&lt;script&gt;</H1>",
    );
    expect(field).toHaveValue("R&D </H1><script>");
    // The frame is told what changed; written anew it would lose its place.
    expect(sent).toHaveBeenLastCalledWith({ index: 0, text: "R&D </H1><script>", style: "" });
    expect(preview()).toBe(before);
    field.setSelectionRange(0, 0);
    fireEvent.select(field);
    expect(onSelect).not.toHaveBeenCalled();
    field.setSelectionRange(0, 3);
    fireEvent.select(field);
    expect(onSelect).toHaveBeenLastCalledWith("R&D");
    fireEvent.change(panel.getByLabelText("Another colour"), { target: { value: "#234567" } });
    expect(current()).toContain(`<H1 style="color:#234567" class='intro'>`);
  });

  it("targets a table cell without rewriting identical text, handlers or scripts", () => {
    const prefix = `<script>run("A & B")</script><p>A &amp; B</p>\r\n<table><tr>`;
    const suffix = "</td></tr></table>";
    const { current, pick, sent } = edit(prefix + "<td onclick='show()'>A &amp; B" + suffix);
    expect(preview()).not.toContain("show()");
    pick(1, { size: 14 });
    const panel = editText();
    fireEvent.click(panel.getByRole("button", { name: "Large" }));
    fireEvent.change(panel.getByLabelText("Another colour"), { target: { value: "#a0b0c0" } });
    fireEvent.change(panel.getByRole("textbox", { name: "Cell" }), {
      target: { value: "Revenue" },
    });
    expect(current()).toBe(
      prefix + `<td style="font-size:20px;color:#a0b0c0" onclick='show()'>Revenue` + suffix,
    );
    expect(sent).toHaveBeenLastCalledWith({
      index: 1,
      text: "Revenue",
      style: "font-size:20px;color:#a0b0c0",
    });
  });

  it("updates the winning inline declaration, and takes it out when the size is pressed again", () => {
    const { current, pick } = edit(
      `<p style='font-family:"A;B"; color: #abc !important; color: red; font-size: 15px !important' id="foo">Hello</p>`,
    );
    pick(0, { size: 15, color: "rgb(170, 187, 204)" });
    const panel = editText();
    expect(panel.getByLabelText("Another colour")).toHaveValue("#aabbcc");
    const medium = panel.getByRole("button", { name: "Medium" });
    expect(medium).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(medium);
    fireEvent.change(panel.getByLabelText("Another colour"), { target: { value: "#654321" } });
    expect(current()).toBe(
      `<p style="font-family:&quot;A;B&quot;; color: #654321 !important; color: red; font-size: 16px !important" id="foo">Hello</p>`,
    );
    pick(0, { size: 16 });
    expect(medium).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(medium);
    expect(current()).not.toContain("font-size");
    expect(current()).toContain("color: red");
  });

  it("preserves unsupported inline CSS when adding a font size", () => {
    const { current, pick } = edit('<p style="broken; padding: 4px;">Heading</p>');
    pick(0, { size: 14 });
    fireEvent.click(editText().getByRole("button", { name: "Medium" }));
    expect(current()).toBe('<p style="broken; padding: 4px;font-size:16px">Heading</p>');
  });

  it("leaves nothing behind once the only change is taken back", () => {
    const { current, pick } = edit('<p class="lead">Hello</p>');
    pick(0, { size: 18 });
    const large = editText().getByRole("button", { name: "Large" });
    fireEvent.click(large);
    expect(current()).toContain("font-size:20px");
    pick(0, { size: 20 });
    fireEvent.click(large);
    expect(current()).toBe('<p class="lead">Hello</p>');
  });

  it("offers a few tools beside the pressed element", async () => {
    const user = userEvent.setup();
    const { current, pick, sent } = edit(
      "<style>p{color:#0AF}h1{background:#112233;color:#00aaff}</style><p>Hello</p>",
    );
    expect(screen.queryByRole("toolbar")).toBeNull();
    pick(0, { size: 17, color: "" });
    const bar = within(screen.getByRole("toolbar", { name: "Change this element" }));
    await user.click(bar.getByRole("button", { name: "Font size" }));
    // A size of the page's own is among the choices.
    expect(screen.getByRole("menuitemradio", { name: "17 px" })).toBeChecked();
    await user.click(screen.getByRole("menuitemradio", { name: "24 px" }));
    expect(current()).toContain('<p style="font-size:24px">');
    await user.click(bar.getByRole("button", { name: "Color" }));
    await user.click(screen.getByRole("button", { name: "#00aaff" }));
    expect(current()).toContain('<p style="font-size:24px;color:#00aaff">');
    await user.keyboard("{Escape}");
    await user.click(bar.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("toolbar")).toBeNull();
    expect(sent).toHaveBeenCalledWith({ select: null });
  });

  it("puts the tools above an element at the foot, and away while it is scrolled off", () => {
    const { pick } = edit("<p>Hello</p>");
    pick(0, { top: 100 });
    expect(screen.getByRole("toolbar")).toHaveStyle({ top: "134px" });
    pick(0, { top: 560 });
    expect(screen.getByRole("toolbar")).toHaveStyle({ top: "506px" });
    pick(0, { top: 900 });
    expect(screen.queryByRole("toolbar")).toBeNull();
  });

  it("edits a whole card at once, with names anybody knows", () => {
    const { current, pick, sent } = edit(
      '<main><section><div class="card"><h2>Pro</h2><strong>99 zł</strong><p>One</p><p>Two</p><button>Buy</button><a href="#">More</a></div></section><ul><li>Alone</li></ul></main>',
    );
    pick(0, { size: 28 });
    const panel = editText();
    expect(screen.getByRole("complementary")).toHaveTextContent("Pro");
    for (const name of ["Title", "Price", "Text 1", "Text 2", "Button", "Link"])
      expect(panel.getByRole("textbox", { name })).toBeVisible();
    expect(panel.queryByDisplayValue("Alone")).toBeNull();
    fireEvent.focus(panel.getByRole("textbox", { name: "Price" }));
    expect(sent).toHaveBeenCalledWith({ select: 1 });
    pick(1);
    fireEvent.change(panel.getByRole("textbox", { name: "Price" }), {
      target: { value: "89 zł" },
    });
    expect(current()).toContain("<strong>89 zł</strong>");
    fireEvent.click(panel.getByRole("button", { name: "Close" }));
    expect(screen.getByRole("toolbar")).toBeVisible();
    pick(6);
    expect(editText().getByRole("textbox", { name: "List item" })).toHaveValue("Alone");
    pick(null);
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("asks the agent about one element and opens its answer there", async () => {
    const user = userEvent.setup();
    const asked = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce("thread");
    const thread = {
      id: "thread",
      quote: "Hello   there",
      author: "Marta",
      author_id: "u1",
      body: "Shorter",
    } as Comment;
    const { pick, sent } = edit("<p>Hello there</p><p>Twice</p><p>Twice</p>", {
      agent: { id: "a", slug: "maker", name: "Maker", has_avatar: false, avatar_color: null },
      onAsk: asked,
      threads: [thread, { ...thread, id: "unclear", quote: "Twice" }],
      renderThread: (id, _at, close) => <button onClick={close}>{"Thread " + id}</button>,
    });
    expect(sent).toHaveBeenCalledWith({ watch: [0] });
    pick(0);
    await user.click(screen.getByRole("button", { name: "Ask Maker" }));
    const wish = screen.getByPlaceholderText("Or say what to change…");
    expect(wish).toHaveFocus();
    await user.type(wish, "{Enter}");
    expect(asked).not.toHaveBeenCalled();
    await user.type(wish, "Shorter{Shift>}{Enter}{/Shift}please{Enter}");
    expect(asked).toHaveBeenCalledWith("Shorter\nplease", "Hello there");
    // Not sent: what was typed stays.
    await waitFor(() => expect(wish).toBeEnabled());
    expect(wish).toHaveValue("Shorter\nplease");
    await user.click(
      within(screen.getByRole("complementary")).getByRole("button", { name: "Ask Maker" }),
    );
    expect(await screen.findByText("Thread thread")).toBeVisible();
    expect(screen.queryByRole("complementary")).toBeNull();
    await user.click(screen.getByText("Thread thread"));
    expect(screen.queryByText("Thread thread")).toBeNull();
    expect(screen.getAllByRole("button", { name: /^Comments/ })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: /Comments · Marta/ }));
    expect(screen.getByText("Thread thread")).toBeVisible();
    await user.click(screen.getByRole("button", { name: /Comments · Marta/ }));
    expect(screen.queryByText("Thread thread")).toBeNull();
  });

  it("offers the page's own colours, the most used first", () => {
    expect(
      pageColours("a{color:#fff}b{background:#FFFFFF;border:1px solid #123}c{fill:#abcdef}", 5),
    ).toEqual(["#ffffff", "#abcdef"]);
    expect(pageColours("a{color:#fff}b{color:#000}", 1)).toHaveLength(1);
  });

  it("offers only text leaves and isolates the preview from navigation, scripts and remote assets", () => {
    const { pick } = edit(`<!doctype html><base href="https://example.com/">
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
    expect(preview()?.match(/data-app-block="/g)).toHaveLength(2);
    pick(0);
    expect(editText().getByRole("textbox", { name: "Text" })).toHaveValue("Editable");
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
    const { current, pick, connect } = edit(prefix + "Two" + suffix);
    pick(0);
    expect(editText().getByRole("textbox")).toHaveValue("One");
    await user.click(screen.getByRole("button", { name: "Slide 2" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(preview()).toContain('<rect width="8">');
    connect();
    // The first slide is no longer on screen, whatever the frame says.
    pick(0);
    expect(screen.queryByRole("toolbar")).toBeNull();
    pick(1);
    fireEvent.change(editText().getByRole("textbox"), { target: { value: "Second" } });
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
  const { connect, pick, sent } = connectHtmlFrame();
  connect();
  fireEvent.click(screen.getByRole("button", { name: "Slide 2" }));
  pick(1);
  rerender(view(true));
  expect(sent).toHaveBeenLastCalledWith({ preview: true });
  expect(screen.queryByRole("toolbar")).toBeNull();
  expect(screen.queryByRole("button", { name: "Insert file" })).toBeNull();
  expect(screen.getByRole("button", { name: "Slide 2" })).toHaveAttribute("aria-pressed", "true");
  rerender(view(false));
  pick(1);
  expect(editText().getByRole("textbox")).toHaveValue("Two");
  expect(change).not.toHaveBeenCalled();
});
