import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MarkdownContent } from "./markdown-content.impl";
import { MarkdownContent as LoadedMarkdown } from "./markdown-content";

const card = "<details open>\n<summary>Alfama</summary>\nSpacer · 45 min\n</details>";
const example = "~~~html\n" + card + "\n~~~";
const allocation = {
  type: "allocation",
  label: "Spacer",
  unit: "min",
  value: 45,
  total: 90,
  remainder: "Pozostało",
};
const interactive = (spec: object) => "~~~ui\n" + JSON.stringify(spec) + "\n~~~";

describe("conversation answer previews", () => {
  it("propagates unexpected parser failures instead of treating them as invalid input", () => {
    const parse = JSON.parse;
    const spy = vi.spyOn(JSON, "parse").mockImplementation((source, reviver) => {
      if (source.includes("test-parser-error")) throw new RangeError("test-parser-error");
      return parse(source, reviver);
    });
    try {
      expect(() =>
        render(
          <MarkdownContent
            conversationAnswer
            content={interactive({ ...allocation, label: "test-parser-error" })}
          />,
        ),
      ).toThrow("test-parser-error");
    } finally {
      spy.mockRestore();
    }
  });
  it("passes the answer marker through the lazy renderer in a saved conversation", async () => {
    render(
      <LoadedMarkdown
        conversationAnswer
        content={"A walk.\n\n" + interactive(allocation) + "\n\n" + example}
      />,
    );
    expect(await screen.findByRole("slider", { name: "Spacer" })).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Preview" })).toHaveLength(2);
  });
  it("leaves unfinished fences as code and keeps a chosen preview when more text arrives", () => {
    const { rerender, container } = render(
      <MarkdownContent conversationAnswer streaming content={example.slice(0, -1)} />,
    );
    expect(container.querySelector("details")).toBeNull();
    rerender(<MarkdownContent conversationAnswer streaming content={example} />);
    fireEvent.click(screen.getByRole("button", { name: /preview/i }));
    expect(screen.getByText("Alfama")).toBeVisible();
    rerender(<MarkdownContent conversationAnswer content={example + "\n\nMore text"} />);
    expect(screen.getByText("Alfama")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Code" }));
    expect(screen.getByText("Alfama")).not.toBeVisible();
  });
  it("shows an icon switcher and formats the original input without a nested code header", () => {
    const { container } = render(
      <MarkdownContent conversationAnswer content={interactive(allocation)} />,
    );
    const code = screen.getByRole("button", { name: "Code" });
    expect(code.textContent).toBe("");
    expect(container.querySelector("pre")).toBeNull();
    fireEvent.click(code);
    expect(container.querySelector("pre")?.textContent).toBe(JSON.stringify(allocation, null, 2));
    expect(screen.queryByRole("slider")).toBeNull();
  });
  it("keeps a local value across later streamed text", () => {
    const content = interactive(allocation);
    const { rerender } = render(<MarkdownContent conversationAnswer streaming content={content} />);
    const slider = screen.getByRole("slider", { name: "Spacer" });
    fireEvent.change(slider, { target: { value: "31" } });
    rerender(<MarkdownContent conversationAnswer streaming content={content + "\n\nContinue"} />);
    expect(screen.getByText("59 min")).toBeVisible();
    expect(screen.getByRole("slider")).toBe(slider);
  });
  it.each([
    interactive({ ...allocation, value: 205 }),
    interactive({ ...allocation, url: "https://example.test/" }),
    "~~~ui\n{\n~~~",
    example.replace("~~~html", "~~~~html"),
    example.replace(card, '<div style="background:red">Text</div>'),
    example.replace(card, "<script>alert(1)</script>"),
    example.replace(card, "<!doctype html><p>Hi</p>"),
    example.replace(card, '<img src="https://example.test/">'),
    example.replace(card, "<div>".repeat(14) + "X" + "</div>".repeat(14)),
  ])("falls back to source for unsupported input %s", (content) => {
    const { container } = render(<MarkdownContent conversationAnswer content={content} />);
    expect(container.querySelector("pre")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /preview/i })).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
  });
  it("restricts previews to main chat and respects inert references", () => {
    const content = interactive(allocation) + "\n\n![Lisbon](https://example.test/image.png)";
    const { rerender, container } = render(<MarkdownContent content={content} />);
    expect(screen.queryByRole("slider")).toBeNull();
    rerender(<MarkdownContent conversationAnswer inertImages content={content} />);
    expect(container.querySelector("img,input")).toBeNull();
    rerender(<MarkdownContent conversationAnswer content={content} />);
    fireEvent.click(screen.getByRole("button", { name: "Lisbon" }));
    expect(screen.getByRole("dialog")).toBeVisible();
  });
  it("names the host of a named link on hover and shortens bare destinations", () => {
    render(
      <MarkdownContent
        conversationAnswer
        content={
          "See [the walk](https://walking.example.com/guide) or https://example.net/schedules/long-name."
        }
      />,
    );
    const named = screen.getByRole("link", { name: /the walk/ });
    expect(named).toHaveAttribute("href", "https://walking.example.com/guide");
    expect(named).toHaveAttribute("title", "walking.example.com");
    expect(screen.getByText("example.net").closest("a")).toHaveAttribute(
      "href",
      "https://example.net/schedules/long-name",
    );
  });
  it("keeps marked-up links intact and decorates only new prose", () => {
    const { container } = render(
      <MarkdownContent
        conversationAnswer
        streaming
        content={
          "Hello `Moon` [![Moon](https://example.test/x)](https://example.test/)\n\n~~~ts\nconst y=1"
        }
      />,
    );
    expect(container.querySelector("a img")).toBeInTheDocument();
    expect(container.querySelector("p code")).toHaveTextContent("Moon");
    expect(container.querySelector("a button,code .stream-word,pre .stream-word")).toBeNull();
    expect(container.querySelector(".stream-word")).toHaveTextContent("Hello");
  });
});
