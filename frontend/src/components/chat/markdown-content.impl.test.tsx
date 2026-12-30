import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as shell from "@/hooks/use-shell";
import { AnswerContext } from "./answer-context";
import { MediaSurfaceContext } from "@/lib/generated-media";
import { useOrgStore } from "@/stores/org-store";
import { MarkdownContent, pictureAddress } from "./markdown-content.impl";
import { MarkdownFences } from "./markdown-fences";

function markdown(content: string, onCiteClick?: (index: number) => void) {
  return render(<MarkdownContent content={content} onCiteClick={onCiteClick} />);
}

/**
 * The renderer an answer is drawn with.
 *
 * Two things here are more than styling. Citations arrive in the text as bare
 * `[3]` markers, and turning them into something clickable happens *before* the
 * Markdown is parsed - so the substitution has to leave alone the three shapes
 * that already mean something in Markdown: `[3](url)` is a link, `[3]:` is a link
 * definition, and `[text][3]` is a use of one. The third was being rewritten,
 * which turned `See [the docs][1].` into a stray bracket followed by a link.
 *
 * And the code block is where the copy button lives, because a code block is the
 * one thing in a chat answer people take away with them - which is why its text
 * is read out of the highlighter's token tree rather than assumed to be a string.
 */
describe("rendering an answer", () => {
  it("draws a preformatted block that holds plain text rather than code", () => {
    const { container } = markdown("<pre>one\n  two</pre>");
    expect(container).toHaveTextContent(/one\s+two/);
  });

  it("uses the document's renderer only for its registered fence language", () => {
    const { container } = render(
      <MarkdownFences value={{ "table-view": (source) => <output>{source}</output> }}>
        <MarkdownContent content={"~~~table-view\nOrders\n~~~\n\n~~~text\nInventory\n~~~"} />
      </MarkdownFences>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Orders");
    expect(container.querySelectorAll("pre")).toHaveLength(1);
    expect(container.querySelector("pre")).toHaveTextContent("Inventory");
  });

  it("preserves inline code in an inert link and spells out the destination", () => {
    const { container } = render(
      <MarkdownContent content="[Read `file`](https://example.test/guide)" inertLinks />,
    );
    expect(container.querySelector("a, img")).toBeNull();
    expect(container.querySelector("code")).toHaveTextContent("file");
    expect(container.querySelector("bdi")).toHaveTextContent("https://example.test/guide");
  });

  it("puts no syntax-tree node on the page as an attribute", () => {
    const { container } = markdown(
      "## Heading\n\nText with `code` and [a link](https://example.com).\n\n- item\n\n> quote\n\n| a | b |\n| - | - |\n| 1 | 2 |\n\n```py\nx = 1\n```\n\n---",
    );
    expect(container.querySelectorAll("[node]")).toHaveLength(0);
  });

  it("renders the usual Markdown furniture", () => {
    markdown(
      [
        "# Title",
        "## Section",
        "### Detail",
        "",
        "A paragraph with **bold** text.",
        "",
        "- first",
        "- second",
        "",
        "1. one",
        "2. two",
        "",
        "> a quotation",
        "",
        "---",
      ].join("\n"),
    );

    expect(screen.getByRole("heading", { level: 1, name: "Title" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Section" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Detail" })).toBeInTheDocument();
    expect(screen.getAllByRole("list")).toHaveLength(2);
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
    expect(screen.getByText("a quotation")).toBeInTheDocument();
    expect(screen.getByRole("separator")).toBeInTheDocument();
  });

  it("renders a GitHub-flavoured table, which is how an agent tabulates", () => {
    markdown(["| name | total |", "| --- | --- |", "| Acme | 42 |"].join("\n"));

    expect(screen.getByRole("columnheader", { name: "name" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Acme" })).toBeInTheDocument();
  });

  it("breaks a table cell's lines where a parser wrote <br>, and shows other HTML as text", () => {
    markdown(
      [
        "| Date of<br>change | Ver-<br/>sion | Note |",
        "| --- | --- | --- |",
        "| 27 Feb | 2 | <b>bold</b> <br > |",
      ].join("\n"),
    );

    const header = screen.getByRole("columnheader", { name: /^Date of\s*change$/ });
    expect(header.querySelector("br")).not.toBeNull();
    expect(header).not.toHaveTextContent("<br>");
    expect(
      screen.getByRole("columnheader", { name: /^Ver-\s*sion$/ }).querySelector("br"),
    ).not.toBeNull();
    const note = screen.getAllByRole("cell")[2]!;
    expect(note).toHaveTextContent("<b>bold</b>");
    expect(note.querySelector("b")).toBeNull();
    expect(note.querySelector("br")).not.toBeNull();
  });

  it("keeps a figure on one line and a sentence free to wrap", () => {
    // `148 420` broken after its thousands separator reads as two numbers.
    markdown(
      [
        "| repo | downloads: yesterday / 7 days / 30 days, from PyPI |",
        "| --- | --- |",
        "| full-stack-ai-agent-template | 7 630 / 36 924 / 148 420 |",
      ].join("\n"),
    );

    expect(screen.getByRole("cell", { name: "7 630 / 36 924 / 148 420" }).className).toContain(
      "whitespace-nowrap",
    );
    expect(
      screen.getByRole("cell", { name: "full-stack-ai-agent-template" }).className,
    ).not.toContain("whitespace-nowrap");
    expect(screen.getByRole("columnheader", { name: "repo" }).className).toContain(
      "whitespace-nowrap",
    );
    expect(
      screen.getByRole("columnheader", { name: /downloads: yesterday/ }).className,
    ).not.toContain("whitespace-nowrap");
  });

  it("draws headers in sentence case rather than mono capitals", () => {
    markdown(["| Stars |", "| --- |", "| 1 922 |"].join("\n"));

    const header = screen.getByRole("columnheader", { name: "Stars" });
    expect(header.className).not.toContain("uppercase");
    expect(header.className).not.toContain("font-mono");
  });

  it("copies a table as a table and as markdown, for whichever the paste wants", async () => {
    // A spreadsheet reads the HTML; a text field reads the markdown.
    const write = vi.fn().mockResolvedValue(undefined);
    const received: Record<string, Blob>[] = [];
    class FakeClipboardItem {
      constructor(items: Record<string, Blob>) {
        received.push(items);
      }
    }
    vi.stubGlobal("navigator", { clipboard: { write, writeText: vi.fn() } });
    vi.stubGlobal("ClipboardItem", FakeClipboardItem);
    markdown(["| name | note |", "| --- | --- |", "| Acme | a <b> \\| c |"].join("\n"));

    await userEvent.click(screen.getByRole("button", { name: "Copy table" }));

    expect(write).toHaveBeenCalledTimes(1);
    const texts = await Promise.all(
      received.flatMap((items) => [items["text/plain"]?.text(), items["text/html"]?.text()]),
    );
    expect(texts).toEqual([
      ["| name | note |", "| --- | --- |", "| Acme | a <b> \\| c |"].join("\n"),
      "<table><thead><tr><th>name</th><th>note</th></tr></thead>" +
        "<tbody><tr><td>Acme</td><td>a &lt;b&gt; | c</td></tr></tbody></table>",
    ]);
    expect(screen.getByRole("button", { name: "Copied to clipboard" })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("copies the markdown alone where the browser has no rich clipboard", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    vi.stubGlobal("ClipboardItem", undefined);
    markdown(["| name |", "| --- |", "| Acme |"].join("\n"));

    await userEvent.click(screen.getByRole("button", { name: "Copy table" }));

    expect(writeText).toHaveBeenCalledWith("| name |\n| --- |\n| Acme |");
    vi.unstubAllGlobals();
  });

  it("copies a quote as its paragraphs, a suggested reply ready to paste", async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    const received: Record<string, Blob>[] = [];
    class FakeClipboardItem {
      constructor(items: Record<string, Blob>) {
        received.push(items);
      }
    }
    vi.stubGlobal("navigator", { clipboard: { write, writeText: vi.fn() } });
    vi.stubGlobal("ClipboardItem", FakeClipboardItem);
    markdown("> Thanks for asking. **Payment links** are not ready yet.\n>\n> The Ledgerly team");

    await userEvent.click(screen.getByRole("button", { name: "Copy quote" }));

    expect(await received[0]?.["text/plain"]?.text()).toBe(
      "Thanks for asking. Payment links are not ready yet.\n\nThe Ledgerly team",
    );
    expect(screen.getByRole("button", { name: "Copied to clipboard" })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("leads a link to a known service with that service's logo, in place of the arrow", () => {
    const { container } = markdown("See [the roadmap](https://www.notion.so/ledgerly/Q4-2b1f).");

    const link = screen.getByRole("link", { name: "the roadmap" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.querySelector("svg path")).not.toBeNull();
    expect(container.querySelector(".lucide-external-link")).toBeNull();
  });

  it("opens the phone's own published app locally and leaves unrelated URLs alone", () => {
    const phone = vi
      .spyOn(shell, "useShell")
      .mockReturnValue({ platform: "ios", version: "1", window: "main", vibrancy: false });
    const artifactId = "866b63c3-92b5-4ac7-82b9-8e97b6f09b9f";
    const app = "/apps/" + artifactId + "?org=o";
    const other = "http://localhost:3000/apps/966b63c3-92b5-4ac7-82b9-8e97b6f09b9f";
    try {
      render(
        <AnswerContext value={{ messageId: "1", sources: [], publishedApps: [{ artifactId }] }}>
          <MarkdownContent
            content={
              "[Plane](http://localhost:3000" +
              app +
              ") [Other](" +
              other +
              ") [Site](https://elsewhere.test" +
              app +
              ")"
            }
          />
        </AnswerContext>,
      );
      const link = screen.getByRole("link", { name: "Plane" });
      expect(link).toHaveAttribute("href", app);
      expect(link).not.toHaveAttribute("target");
      expect(screen.getByRole("link", { name: "Other" })).toHaveAttribute("href", other);
      expect(screen.getByRole("link", { name: "Site" })).toHaveAttribute("target", "_blank");
    } finally {
      phone.mockRestore();
    }
  });

  it("uses the current conversation as the return destination for a raw app link on a phone", () => {
    const phone = vi.spyOn(shell, "useShell").mockReturnValue({
      platform: "ios",
      version: "1",
      window: "main",
      vibrancy: false,
    });
    const original = window.location.href;
    const chat = "/pl/chat?id=866b63c3-92b5-4ac7-82b9-8e97b6f09b9f";
    const app = "/apps/7b41bada-7fb7-43ce-b175-f6375bbf0d7b?version=v2";
    const url = window.location.origin + app;
    try {
      window.history.replaceState(null, "", chat + "&draft=private");
      render(
        <MarkdownContent
          content={`<${url}>\n\n<https://docs.example/article>\n\nUse \`npm start\`.`}
          conversationAnswer
        />,
      );
      const link = screen.getByRole("link", { name: "Open the app" });
      expect(link).toHaveAttribute("href", app + "&returnTo=" + encodeURIComponent(chat));
      expect(link).not.toHaveAttribute("target");
      expect(screen.getByRole("link", { name: "docs.example" })).toHaveAttribute(
        "target",
        "_blank",
      );
      expect(screen.getByText("npm start").tagName).toBe("CODE");
    } finally {
      window.history.replaceState(null, "", original);
      phone.mockRestore();
    }
  });

  it("names an app link by what it is, and opens it here", () => {
    const href = `${window.location.origin}/apps/866b63c3-92b5-4ac7-82b9-8e97b6f09b9f?org=o`;
    markdown(`Link: [${href}](${href})`);

    const link = screen.getByRole("link", { name: "Open the app" });
    expect(link).not.toHaveAttribute("target");
    expect(link.querySelector(".lucide-panels-top-left")).not.toBeNull();
  });

  it("keeps an app link's own words when the agent gave it some", () => {
    const href = "/apps/866b63c3-92b5-4ac7-82b9-8e97b6f09b9f";
    markdown(`[Revenue dashboard](${href})`);

    expect(screen.getByRole("link", { name: "Revenue dashboard" })).toBeInTheDocument();
    // An app wears the app mark, not the Apps section's as well.
    expect(screen.getByRole("link").querySelectorAll("svg")).toHaveLength(1);
  });

  it("marks a console page the agent links to with its section's icon", () => {
    markdown("Here are your routines: [Routines](/routines?highlight=routines-create)");

    const link = screen.getByRole("link", { name: "Routines" });
    expect(link.querySelector(".lucide-calendar-clock")).not.toBeNull();
    expect(link).not.toHaveAttribute("target");
  });

  it("shows a fenced block's language, and offers it for copying", () => {
    // The one thing people take out of a chat answer.
    markdown("```python\nprint(1)\n```");

    expect(screen.getByText("python")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /copy/i })).toBeInTheDocument();
  });

  it("copies the whole block, tokens and all", async () => {
    // The highlighter replaces the code's text with a tree of spans, so reading it
    // as a string found nothing and the button was missing from every highlighted
    // block - which is nearly all of them.
    vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
    markdown("```python\nfor i in range(3):\n    print(i)\n```");

    await userEvent.click(screen.getByRole("button", { name: /copy/i }));

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
      "for i in range(3):\n    print(i)\n",
    );
    vi.unstubAllGlobals();
  });

  it("offers no copy for a block with nothing in it", () => {
    // An empty fence is what a half-streamed answer looks like for a moment.
    markdown("```\n```");

    expect(screen.queryByRole("button", { name: /copy/i })).toBeNull();
  });

  it("gives a caller with its own chrome the code and nothing else", () => {
    // `run_python` pairs the code with the output it produced, in a block it heads
    // itself; a second header inside the first is chrome around chrome.
    const { container } = render(<MarkdownContent content={"```python\nprint(1)\n```"} bareCode />);

    expect(screen.queryByText("python")).toBeNull();
    expect(screen.queryByRole("button", { name: /copy/i })).toBeNull();
    expect(container.querySelector("pre")).toHaveTextContent("print(1)");
  });

  it("keeps live text in one node without restarting animations on replay", () => {
    const text = "A series of tool results. ".repeat(100);
    const { container, rerender } = render(<MarkdownContent content={text} streaming />);
    const paragraph = container.querySelector("p")!;
    expect(paragraph.childNodes).toHaveLength(1);
    expect(container.querySelector(".stream-word")).toBeNull();
    rerender(<MarkdownContent content={text + "done"} />);
    expect(container.querySelector("p")).toBe(paragraph);
    expect(paragraph).toHaveTextContent("done");
    rerender(<MarkdownContent content="Setup" streaming="replay" />);
    expect(container.querySelector(".stream-word")).toHaveTextContent("Setup");
  });

  it("calls an unlabelled block text rather than leaving the header blank", () => {
    markdown("```\nsome output\n```");

    expect(screen.getByText("text")).toBeInTheDocument();
  });

  it.each(["", "text", "plaintext"])("keeps a %s fence on one grid as it streams", (lang) => {
    const diagram = "  Etap 1 ───┐\n            │\n  Etap 2 ◀──┘";
    const start = "```" + lang + "\n" + diagram;
    const { container, rerender } = render(<MarkdownContent content={start} streaming />);
    const block = container.querySelector("pre");
    const code = block?.querySelector("code");
    expect(block).toHaveClass("overflow-x-auto", "whitespace-pre", "markdown-text-diagram");
    expect(code).toHaveClass("block");
    expect(code).not.toHaveClass("bg-foreground/8");
    expect(code).not.toHaveClass("box-decoration-clone");
    expect(code?.textContent).toBe(diagram + "\n");
    rerender(<MarkdownContent content={start + "\n```"} />);
    expect(container.querySelector("pre code")?.textContent).toBe(diagram + "\n");
  });

  it("keeps indented text unboxed and copies its exact whitespace", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      const { container } = markdown("    heading\n      one   two\n\n      three");
      const block = container.querySelector("pre code");
      expect(block).not.toHaveClass("rounded");
      expect(block?.parentElement).not.toHaveClass("markdown-text-diagram");
      await userEvent.click(screen.getByRole("button", { name: /copy/i }));
      expect(writeText).toHaveBeenCalledWith("heading\n  one   two\n\n  three\n");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("styles an inline code span differently from a block", () => {
    markdown("Use `npm install` first.");

    expect(screen.getByText("npm install")).toHaveClass("bg-foreground/8");
  });

  it("indents a list with padding, never margin", () => {
    // An outside marker is painted left of the content box, and the turn wrapper
    // clips whatever leaves it - so a margin indent cut the numbers off.
    const { container } = markdown(["- one", "", "1. one"].join("\n"));

    const ul = container.querySelector("ul");
    const ol = container.querySelector("ol");
    expect(ul?.className).toContain("pl-6");
    expect(`${ul?.className} ${ol?.className}`).not.toMatch(/\bml-/);
  });

  it("widens an ordered list's indent to fit the widest number it draws", () => {
    // The 120-item list that found this: two digits fit 32px, three did not.
    const short = markdown(["1. one", "2. two"].join("\n"));
    expect(short.container.querySelector("ol")).toHaveClass("pl-6");
    short.unmount();

    // The two-digit band: covered here deterministically so it does not depend on
    // some other suite happening to render a 10-99 item list (#1264).
    const tens = markdown(Array.from({ length: 15 }, (_, i) => `${i + 1}. item`).join("\n"));
    expect(tens.container.querySelector("ol")).toHaveClass("pl-8");
    tens.unmount();

    const long = markdown(Array.from({ length: 120 }, (_, i) => `${i + 1}. item`).join("\n"));
    expect(long.container.querySelector("ol")).toHaveClass("pl-10");
    long.unmount();

    // A list that starts high is as wide as one that runs there.
    const offset = markdown(["99. ninety-nine", "100. one hundred"].join("\n"));
    expect(offset.container.querySelector("ol")).toHaveClass("pl-10");
    offset.unmount();

    const thousands = markdown("1000. item");
    expect(thousands.container.querySelector("ol")).toHaveClass("pl-12");
  });

  it("opens an external link in a new tab that cannot reach back", () => {
    markdown("See [the docs](https://docs.example/guide).");

    const link = screen.getByRole("link", { name: /the docs/ });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).not.toHaveAttribute("data-console-link");
  });

  it("names the site behind a link's words on hover, not beside them", () => {
    render(
      <MarkdownContent
        conversationAnswer
        content="See [the notes](https://docs.example/notes) and [docs.example](https://docs.example/)."
      />,
    );
    expect(screen.getByRole("link", { name: "the notes" })).toHaveAttribute(
      "title",
      "docs.example",
    );
    expect(screen.getByRole("link", { name: "docs.example" })).not.toHaveAttribute("title");
  });

  it.each([
    ["a protocol-relative address", "//evil.example/login"],
    ["another scheme with no slashes", "https:evil.example/login"],
    ["an upper-case scheme with one slash", "HTTPS:/evil.example/login"],
  ])("opens %s, which leaves the console, in a new tab (#2550)", (_, href) => {
    // The test console is on http://localhost:3000; each of these resolves to
    // evil.example, and a click without a target would take this tab there.
    expect(new URL(href, window.location.origin).host).toBe("evil.example");
    markdown(`Sign in [here](${href}).`);

    const link = screen.getByRole("link", { name: /here/ });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("keeps a backslash from naming another host", () => {
    // The parser reads `/\host` as `//host`, but Markdown percent-encodes the
    // backslash first, so the link is a path on this console.
    markdown("Sign in [here](/\\evil.example/login).");

    const link = screen.getByRole("link", { name: "here" });
    expect(link).toHaveAttribute("href", "/%5Cevil.example/login");
    expect(link).not.toHaveAttribute("target");
  });

  it("knows the service behind an address written without its scheme", () => {
    const { container } = markdown("See [the repo](//github.com/acme/ledgerly).");

    const link = screen.getByRole("link", { name: "the repo" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(container.querySelector(".lucide-external-link")).toBeNull();
  });

  it("still opens an absolute address on this console in a new tab", () => {
    markdown(`[settings](${window.location.origin}/settings/profile)`);

    const link = screen.getByRole("link", { name: /settings/ });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).toHaveAttribute("data-console-link");
  });

  it("leaves an in-app link in this tab", () => {
    markdown("See [settings](/settings/profile).");

    const link = screen.getByRole("link", { name: "settings" });
    expect(link).not.toHaveAttribute("target");
    expect(link).toHaveAttribute("data-console-link");
  });
});

describe("citations", () => {
  it("turns a bare marker into something clickable", () => {
    // The panel opens on the passage that was cited, which is only possible if
    // the marker is a control rather than text.
    const onCiteClick = vi.fn();
    markdown("Refunds run thirty days [1].", onCiteClick);

    expect(screen.getByRole("button", { name: "1" })).toHaveAttribute("title", "Source [1]");
  });

  it("hands the citation's number to the caller", async () => {
    const onCiteClick = vi.fn();
    markdown("As documented [7].", onCiteClick);

    await userEvent.click(screen.getByRole("button", { name: "7" }));

    expect(onCiteClick).toHaveBeenCalledWith(7);
  });

  it("leaves the markers as text when nothing handles them", () => {
    // Rendering an unclickable badge would be an affordance that does nothing.
    markdown("Refunds run thirty days [1].");

    expect(screen.queryByRole("button", { name: "1" })).toBeNull();
    expect(screen.getByText(/\[1\]/)).toBeInTheDocument();
  });

  it("never rewrites a real Markdown link", () => {
    // `[1](https://…)` is a link somebody wrote; turning it into a citation would
    // lose the URL.
    const onCiteClick = vi.fn();
    markdown("See [1](https://docs.example/one).", onCiteClick);

    expect(screen.getByRole("link", { name: /1/ })).toHaveAttribute(
      "href",
      "https://docs.example/one",
    );
  });

  it("never rewrites a reference-style link, or its definition", () => {
    const onCiteClick = vi.fn();
    markdown(["See [the docs][1].", "", "[1]: https://docs.example/one"].join("\n"), onCiteClick);

    expect(screen.getByRole("link", { name: /the docs/ })).toHaveAttribute(
      "href",
      "https://docs.example/one",
    );
  });

  it("marks several citations in one sentence", () => {
    const onCiteClick = vi.fn();
    markdown("Both sources agree [1][2].", onCiteClick);

    expect(screen.getByRole("button", { name: "1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2" })).toBeInTheDocument();
  });

  it("takes a three-digit citation and leaves a four-digit one alone", () => {
    // The bound is what keeps a year or an amount in square brackets from being
    // read as a source.
    const onCiteClick = vi.fn();
    markdown("Cited [123] but not [1234].", onCiteClick);

    expect(screen.getByRole("button", { name: "123" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "1234" })).toBeNull();
  });

  it("leaves a bracketed word alone", () => {
    const onCiteClick = vi.fn();
    markdown("A [note] in brackets.", onCiteClick);

    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText(/\[note\]/)).toBeInTheDocument();
  });

  it("renders an anchor that only looks like a citation as a link", () => {
    // A `#cite-x` href nobody generated: the parse fails, so it stays a link
    // rather than becoming a badge for `NaN`.
    const onCiteClick = vi.fn();
    markdown("See [this](#cite-x).", onCiteClick);

    expect(screen.getByRole("link", { name: "this" })).toHaveAttribute("href", "#cite-x");
    expect(onCiteClick).not.toHaveBeenCalled();
  });

  it("renders a citation-shaped anchor as a link when nothing handles citations", () => {
    markdown("See [this](#cite-1).");

    expect(screen.getByRole("link", { name: "this" })).toHaveAttribute("href", "#cite-1");
  });

  it("does not cite inside a table cell by accident", () => {
    // The substitution runs over the whole document, so a marker in a cell has to
    // survive the table's own parsing.
    const onCiteClick = vi.fn();
    markdown(["| source | note |", "| --- | --- |", "| [1] | fine |"].join("\n"), onCiteClick);

    const cell = screen.getAllByRole("cell")[0]!;
    expect(within(cell).getByRole("button", { name: "1" })).toBeInTheDocument();
  });
});

describe("images, and who is reading them", () => {
  it("loads an image in a thread the reader wrote", () => {
    const { container } = render(<MarkdownContent content="![a chart](https://cdn.test/c.png)" />);

    const image = container.querySelector("img");
    expect(image).toHaveAttribute("src", "https://cdn.test/c.png");
  });

  it("draws it as a link where the reader is not the author", () => {
    // A remote image in somebody else's text is a tracking pixel: reviewing a
    // colleague's run would otherwise hand its host the reviewer's address,
    // their agent and the fact that the run was read.
    const { container } = render(
      <MarkdownContent content="![a chart](https://attacker.test/px.png)" inertImages />,
    );

    expect(container.querySelector("img")).toBeNull();
    const link = screen.getByRole("link", { name: /a chart/ });
    expect(link).toHaveAttribute("href", "https://attacker.test/px.png");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
  });

  it("names an inert image that carries no alt text", () => {
    render(<MarkdownContent content="![](https://attacker.test/px.png)" inertImages />);

    expect(screen.getByRole("link", { name: /not loaded/i })).toBeInTheDocument();
  });
});

describe("document pictures", () => {
  const id = "0b9c3a52-6f0e-4c1d-9a7b-2f1e0d3c4b5a";

  it("draws a picture reference from the organization's knowledge base", () => {
    useOrgStore.setState({ activeOrgId: "org-1" });
    const { container } = render(<MarkdownContent content={`![The pump](picture:${id})`} />);

    expect(container.querySelector("img")).toHaveAttribute(
      "src",
      `/api/rag/pictures/${id}?organization_id=org-1`,
    );
  });

  it("shows a hosted visitor the caption, since they cannot read the knowledge base", () => {
    const { container } = render(
      <MediaSurfaceContext.Provider value={{ kind: "hosted", publicKey: "pk" }}>
        <MarkdownContent content={`![The pump](picture:${id})`} />
      </MediaSurfaceContext.Provider>,
    );

    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("The pump")).toBeInTheDocument();
  });

  it("names an uncaptioned picture to a hosted visitor as an image not loaded", () => {
    const { container } = render(
      <MediaSurfaceContext.Provider value={{ kind: "hosted", publicKey: "pk" }}>
        <MarkdownContent content={`![](picture:${id})`} />
      </MediaSurfaceContext.Provider>,
    );

    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).not.toContain("picture:");
  });

  it("writes an image out as its caption and address where links are inert", () => {
    const { container } = render(
      <MarkdownContent content="![a chart](https://example.test/chart.png)" inertLinks />,
    );

    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("a chart (https://example.test/chart.png)");
  });

  it("leaves other addresses and a missing organization alone", () => {
    expect(pictureAddress("https://example.test/a.png", "org-1")).toBe(
      "https://example.test/a.png",
    );
    expect(pictureAddress(`picture:${id}`, null)).toBe(`/api/rag/pictures/${id}`);
  });

  it("still sanitizes a script address", () => {
    const { container } = render(<MarkdownContent content="[x](javascript:alert(1))" />);

    expect(container.querySelector("a")?.getAttribute("href") ?? "").not.toContain("javascript");
  });
});

it("renders direct video links in documents without autoplay and leaves chat links alone", () => {
  const content = "[Demo](https://cdn.example.com/demo.mp4)";
  const { container, rerender } = render(<MarkdownContent content={content} documentMedia />);
  expect(container.querySelector("video")).toHaveAttribute("controls");
  expect(container.querySelector("video")).not.toHaveAttribute("autoplay");
  expect(container.querySelector("video")).toHaveAttribute("preload", "none");
  rerender(<MarkdownContent content="[](https://cdn.example.com/demo.mp4)" documentMedia />);
  expect(container.querySelector("video")).toHaveAccessibleName("https://cdn.example.com/demo.mp4");
  rerender(<MarkdownContent content={content} />);
  expect(container.querySelector("video")).toBeNull();
  expect(screen.getByRole("link", { name: "Demo" })).toHaveAttribute(
    "href",
    "https://cdn.example.com/demo.mp4",
  );
});

it("shows an unknown site's own favicon without any MCP connection", () => {
  const { container } = markdown("Read [the article](https://independent.example/post).");
  const icon = container.querySelector("img");
  expect(icon).toHaveAttribute("src", "/api/link-icon?host=independent.example");
  expect(icon).toHaveAttribute("referrerpolicy", "no-referrer");
  expect(icon).toHaveAttribute("alt", "");
  expect(screen.getByRole("link", { name: "the article" })).toHaveAttribute(
    "rel",
    "noopener noreferrer",
  );
});

it("does not fetch unknown-site favicons in an inert shared transcript", () => {
  const { container } = render(
    <MarkdownContent content="[the article](https://independent.example/post)" inertImages />,
  );
  expect(container.querySelector("img")).toBeNull();
  expect(screen.getByRole("link", { name: "the article" })).toHaveAttribute(
    "href",
    "https://independent.example/post",
  );
});

it("highlights prompt variables only when requested and preserves code and URLs", () => {
  const content =
    "Hello {{agent_name}} and **{{ user_name }}**. `{{literal}}` [source](https://example.com/{{path}})";
  const { container, rerender } = render(<MarkdownContent content={content} highlightVariables />);
  expect(Array.from(container.querySelectorAll("mark"), (node) => node.textContent)).toEqual([
    "{{agent_name}}",
    "{{ user_name }}",
  ]);
  expect(container.querySelector("code")?.textContent).toBe("{{literal}}");
  expect(screen.getByRole("link", { name: /source/ })).toHaveAttribute(
    "href",
    "https://example.com/%7B%7Bpath%7D%7D",
  );
  rerender(<MarkdownContent content={content} />);
  expect(container.querySelector("mark")).toBeNull();
});
