import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AnswerContext } from "./answer-context";
import { MarkdownContent } from "./markdown-content.impl";

const fence = (language: string, body: string) => `\`\`\`${language}\n${body}\n\`\`\``;

/**
 * What an answer's markdown draws beyond prose: a diff as a redline, display
 * math, a table the reader can sort and a citation that previews its source.
 */
describe("markdown an agent writes", () => {
  it("draws a diff as removed and added lines", () => {
    const { container } = render(
      <MarkdownContent content={fence("diff", "- 24 months\n+ 12 months")} />,
    );
    expect(container.querySelector(".text-destructive-ink")?.textContent).toBe("- 24 months");
    expect(container.querySelector(".text-success-ink")?.textContent).toBe("+ 12 months");
  });

  it("sets display math, and leaves a dollar amount as text", () => {
    const { container } = render(
      <MarkdownContent content={"It costs $40 or $48.\n\n$$\\frac{48}{40} = 1.2$$"} />,
    );
    expect(container.querySelector(".katex")).not.toBeNull();
    expect(screen.getByText(/It costs \$40 or \$48\./)).toBeInTheDocument();
  });

  it("sorts a table by the header clicked, and back to the written order", async () => {
    render(
      <MarkdownContent
        content={"| Vendor | Price |\n| - | - |\n| Acme | 48 |\n| Birch | 9 |\n| Cobalt | 120 |"}
      />,
    );
    const table = screen.getByRole("table");
    const column = () =>
      within(table)
        .getAllByRole("row")
        .slice(1)
        .map((row) => within(row).getAllByRole("cell")[1]?.textContent);
    const header = within(table).getByRole("columnheader", { name: "Price" });

    await userEvent.click(header);
    expect(column()).toEqual(["9", "48", "120"]);
    expect(header).toHaveAttribute("aria-sort", "ascending");
    await userEvent.click(header);
    expect(column()).toEqual(["120", "48", "9"]);
    await userEvent.click(header);
    expect(column()).toEqual(["48", "9", "120"]);
    expect(header).not.toHaveAttribute("aria-sort");
  });

  it("sends a complete diagram only to the isolated renderer", () => {
    const source = "graph TD; Plan-->Ship";
    const content = fence("mermaid", source);
    const { container, rerender } = render(<MarkdownContent content={content} streaming />);
    expect(container.querySelector("iframe")).toBeNull();

    rerender(<MarkdownContent content={content} streaming={false} />);

    const frame = container.querySelector("iframe")!;
    expect(frame).toHaveAttribute("sandbox", "allow-scripts");
    expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(frame.src).toMatch(/artifact-content\/visual-frame\?diagram=true$/);
    expect(container.querySelector("figure svg")).toBeNull();
    const post = vi.spyOn(frame.contentWindow!, "postMessage");
    act(() => {
      window.dispatchEvent(
        new MessageEvent("message", {
          data: { type: "agenticos:visual-ready" },
          source: frame.contentWindow,
        }),
      );
    });
    expect(post).toHaveBeenCalledWith(
      expect.objectContaining({ phase: "final", kind: "mermaid", content: `${source}\n` }),
      "*",
    );
  });

  it("offers the diagram source if the isolated renderer refuses it", async () => {
    const source = "invalid diagram source";
    const { container } = render(<MarkdownContent content={fence("mermaid", source)} />);
    const frame = container.querySelector("iframe")!;
    act(() => {
      window.dispatchEvent(
        new MessageEvent("message", {
          data: { type: "agenticos:visual-error", message: "Invalid source" },
          source: frame.contentWindow,
        }),
      );
    });
    expect(container.querySelector("iframe")).toBeNull();
    await userEvent.click(screen.getByText("mermaid"));
    expect(screen.getByText(source)).toBeInTheDocument();
  });

  it("marks a citation in prose, and leaves one in code as written", async () => {
    const cite = vi.fn();
    const { container } = render(
      <AnswerContext
        value={{
          messageId: "m-1",
          cite,
          sources: [{ index: 4, type: "web", title: "SaaSBench", content: "Usage is cheaper." }],
        }}
      >
        <MarkdownContent
          onCiteClick={cite}
          content={`Cheaper below 40 users [4].\n\n${fence("py", "xs[4] = 1")}`}
        />
      </AnswerContext>,
    );
    expect(screen.queryByText(/#cite-4/)).not.toBeInTheDocument();
    await userEvent.click(container.querySelector('[data-cite="4"]')!);
    expect(cite).toHaveBeenCalledWith(4);
    expect(container.querySelector("pre code")?.textContent).toContain("xs[4] = 1");
    expect(container.querySelectorAll("[data-cite]")).toHaveLength(1);
  });
});
