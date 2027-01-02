import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { warmChart } from "./chart-message";
import { TurnParts } from "./turn-parts";

// The chunk that cannot be fetched, as it is offline.
vi.mock("./chart-message.impl", () => {
  throw new Error("offline");
});
vi.mock("./tool-call-card", () => ({ ToolCallCard: () => null }));

const drawing = (args: Record<string, unknown>) => (
  <TurnParts
    parts={[
      {
        id: "p-1",
        type: "tool",
        toolCall: { id: "tc-1", name: "create_chart", args, status: "running" },
      },
    ]}
    isStreaming
    isUser={false}
    mcpServers={[]}
  />
);

it("holds a chart's place while the agent draws it, named once it has a title", () => {
  const view = render(drawing({}));
  expect(view.container.querySelector("[aria-busy]")).toBeInTheDocument();
  expect(screen.queryByText("Sales by channel")).toBeNull();
  view.rerender(drawing({ title: "Sales by channel" }));
  expect(screen.getByText("Sales by channel")).toBeInTheDocument();
});

it("leaves a renderer it could not fetch ahead for the chart itself to report", async () => {
  const unhandled = vi.fn();
  process.on("unhandledRejection", unhandled);
  warmChart();
  await new Promise((resolve) => setTimeout(resolve, 50));
  process.off("unhandledRejection", unhandled);
  expect(unhandled).not.toHaveBeenCalled();
});
