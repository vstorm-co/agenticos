import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { checkExpression } from "@/lib/workflows/workflows-api";
import {
  DEBUG_ECHO,
  echo,
  graph,
  makeCatalog,
  port,
  objectSchema,
  STRING,
} from "../validation/fixtures";
import { seenPaths } from "./output-sample";
import { ExpressionInput, expressionPath, expressionFields } from "./expression-input";

vi.mock("@/lib/workflows/workflows-api", () => ({
  checkExpression: vi.fn().mockResolvedValue({ error: null }),
}));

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
  it("limits declared suggestions to the selected part of a step output", () => {
    const child = objectSchema("Child", { name: STRING }, []);
    const rows = objectSchema("Output", { book: child, author: child }, []);
    const catalog = makeCatalog([{ ...DEBUG_ECHO, ports: [port("out", "output", rows)] }]);
    const ref = { ...source, field_path: ["book"] };
    const fields = expressionFields(context.graph, catalog, ref, undefined, "source");
    expect(Array.from(fields.keys())).toEqual(["source", "source.name"]);
    expect(fields.has("source.author")).toBe(false);
  });
  it("uses value when the condition is bound to another step", async () => {
    const bound = {
      ...context,
      bindings: [{ target_node_id: "B", target_field: "value", source }],
    };
    render(<ExpressionInput root="value" context={bound} value="value.r" onChange={vi.fn()} />);
    await userEvent.click(screen.getByRole("textbox"));
    expect(screen.getByRole("button", { name: "value.records" })).toBeVisible();
  });
  it("bounds suggestions for large outputs", () => {
    const sample = Object.fromEntries(Array.from({ length: 400 }, (_, i) => ["field" + i, i]));
    expect(seenPaths(sample)).toHaveLength(300);
  });
  it("uses the last run if no pinned output is available and tolerates missing sources", () => {
    const ref = { ...source, node_id: "B" };
    const fields = expressionFields(context.graph, context.catalog, ref, {
      echoed: "hello",
      other: null,
    });
    expect(fields.get("echoed")).toBe("hello");
    expect(fields.get("other")).toBe("null");
    expect(
      expressionFields(context.graph, context.catalog, { ...source, node_id: "gone" }, undefined)
        .size,
    ).toBe(0);
  });
  it("completes item fields from the bound list on click", async () => {
    const user = userEvent.setup();
    const bound = {
      ...context,
      bindings: [
        {
          target_node_id: "B",
          target_field: "items",
          source: { ...source, field_path: ["records"] },
        },
      ],
    };
    const onChange = vi.fn();
    render(
      <ExpressionInput root="item" context={bound} value="index + item.f" onChange={onChange} />,
    );
    await user.click(screen.getByRole("textbox"));
    await user.click(screen.getByRole("button", { name: "item.fields.number" }));
    expect(onChange).toHaveBeenCalledWith("index + item.fields.number");
    await user.click(document.body);
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("reports a check that could not reach the server", async () => {
    vi.mocked(checkExpression).mockRejectedValueOnce(new Error("offline"));
    render(<ExpressionInput context={context} value="value + 1" root="value" onChange={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not check the expression.");
  });
  it("checks a valid expression after the pause and shows no error", async () => {
    render(<ExpressionInput context={context} value="value + 2" root="value" onChange={vi.fn()} />);
    await waitFor(() => expect(checkExpression).toHaveBeenCalledWith("value + 2"));
    await act(async () => {});
    expect(screen.queryByRole("alert")).toBeNull();
  });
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
