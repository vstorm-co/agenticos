import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { checkExpression } from "@/lib/workflows/workflows-api";
import { DEBUG_ECHO, echo, graph, makeCatalog } from "../validation/fixtures";
import { ExpressionInput, expressionPath } from "./expression-input";

vi.mock("@/lib/workflows/workflows-api", () => ({ checkExpression: vi.fn() }));

const context = {
  graph: graph({
    entry: "A",
    nodes: [{ ...echo("A"), pinned_output: { records: [{ fields: { number: 4 } }] } }, echo("B")],
    edges: [],
  }),
  nodeId: "B",
  catalog: makeCatalog([DEBUG_ECHO]),
  bindings: [],
};
const source = { kind: "node_output" as const, node_id: "A", port: "out", field_path: [] };

describe("Expression input", () => {
  it("uses bracket indices and quotes non-identifiers", () => {
    expect(expressionPath(["records", "0", "fields", "unit price"])).toBe(
      'records[0].fields."unit price"',
    );
  });
  it("completes the first record with a keyboard and previews the sample", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <ExpressionInput
        context={context}
        refSource={source}
        root="source"
        value="source.records[0].fields."
        onChange={onChange}
      />,
    );
    await user.click(screen.getByRole("textbox"));
    const choice = screen.getByRole("button", { name: "source.records[0].fields.number" });
    expect(choice).toHaveAttribute("title", "4");
    await user.tab();
    expect(choice).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(onChange).toHaveBeenCalledWith("source.records[0].fields.number");
  });
  it("shows a wrapper warning and checks the expression against the runtime parser", async () => {
    vi.mocked(checkExpression).mockResolvedValueOnce({ error: "Expected operand" });
    render(
      <ExpressionInput
        context={context}
        refSource={source}
        root="item"
        value="length(@) + item.fields.missing +"
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByText(/refers to the wrapper/)).toBeVisible();
    expect(screen.getByText("item.fields.missing")).toHaveAttribute(
      "title",
      "Path not found in the available data",
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("Expected operand");
  });
});
