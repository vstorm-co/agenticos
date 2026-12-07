import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AnswerContext, AnswerSendContext } from "./answer-context";
import { MarkdownContent } from "./markdown-content.impl";

const fence = (language: string, body: string) => `\`\`\`${language}\n${body}\n\`\`\``;

function answer(content: string, send: ((text: string) => void) | null = null) {
  return render(
    <AnswerSendContext value={send}>
      <MarkdownContent content={content} />
    </AnswerSendContext>,
  );
}

/**
 * What an answer can hold beyond prose: blocks the agent writes as a fenced
 * JSON body, a diff drawn as a redline, display math, and a table the reader
 * can sort. Each one has to degrade to something readable when it is wrong.
 */
describe("blocks in an answer", () => {
  it("draws a block the agent wrote instead of its JSON", () => {
    answer(
      fence(
        "block",
        '{"type":"metrics","items":[{"label":"Renewal","value":"$48,000","delta":"+12%"}]}',
      ),
    );
    expect(screen.getByText("$48,000")).toBeInTheDocument();
    expect(screen.getByText("Renewal")).toBeInTheDocument();
    expect(screen.queryByText(/"type"/)).not.toBeInTheDocument();
  });

  it("shows a block it cannot read as the code it is", () => {
    answer(fence("block", '{"type":"metrics"}'));
    expect(screen.getByText('{"type":"metrics"}')).toBeInTheDocument();
  });

  it("sends the option picked in a question as the reader's message", async () => {
    const send = vi.fn();
    answer(
      fence(
        "block",
        '{"type":"choice","question":"Which way?","options":[{"label":"Sign as is"},{"label":"Counter on term"}]}',
      ),
      send,
    );
    await userEvent.click(screen.getByRole("button", { name: /Counter on term/ }));
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(send).toHaveBeenCalledWith("Counter on term");
    expect(screen.getByRole("button", { name: "Sent" })).toBeDisabled();
  });

  it("offers no send where nobody can answer", () => {
    answer(
      fence(
        "block",
        '{"type":"choice","question":"Which way?","options":[{"label":"A"},{"label":"B"}]}',
      ),
    );
    expect(screen.queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
  });

  it("draws a diff as removed and added lines", () => {
    const { container } = answer(fence("diff", "- 24 months\n+ 12 months"));
    expect(container.querySelector(".text-destructive-ink")?.textContent).toBe("- 24 months");
    expect(container.querySelector(".text-success-ink")?.textContent).toBe("+ 12 months");
  });

  it("sets display math, and leaves a dollar amount as text", () => {
    const { container } = answer("It costs $40 or $48.\n\n$$\\frac{48}{40} = 1.2$$");
    expect(container.querySelector(".katex")).not.toBeNull();
    expect(screen.getByText(/It costs \$40 or \$48\./)).toBeInTheDocument();
  });

  it("sorts a table by the header clicked, and back to the written order", async () => {
    answer("| Vendor | Price |\n| - | - |\n| Acme | 48 |\n| Birch | 9 |\n| Cobalt | 120 |");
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

  it("marks a citation inside a block, and leaves one in code as written", async () => {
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
          content={`${fence(
            "block",
            '{"type":"callout","tone":"info","text":"Cheaper below 40 users [4]."}',
          )}\n\n${fence("py", "xs[4] = 1")}`}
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
