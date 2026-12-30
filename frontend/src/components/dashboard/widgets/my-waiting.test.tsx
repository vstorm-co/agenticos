import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { MyWaitingWidget } from "./my-waiting";

const waiting = vi.hoisted(() => ({ tools: [] as { id: string }[] }));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks/use-pending-approvals", () => ({
  usePendingApprovals: () => ({ count: waiting.tools.length, steps: [], tools: waiting.tools }),
}));
vi.mock("@/hooks/use-waiting-chat-questions", () => ({
  useWaitingChatQuestions: () => ({ count: 0, items: [] }),
}));
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => ({ count: 0, items: [] }),
}));
vi.mock("@/hooks/use-suggestions", () => ({ useSuggestions: () => ({ suggestions: [] }) }));
vi.mock("@/components/inbox/workflow-questions-waiting", () => ({
  useStackedWorkflowQuestions: () => [],
}));
vi.mock("../waiting-rows", () => ({ WaitingRows: () => <p>rows</p> }));
vi.mock("../widget-frame", () => ({
  WidgetFrame: ({ children }: { children: React.ReactNode }) => <section>{children}</section>,
}));
vi.mock("../widget-states", () => ({
  WidgetEmpty: () => <p>empty</p>,
  WidgetSkeleton: () => <p>reading</p>,
}));

const PROPS = { title: "Waiting for you" } as Parameters<typeof MyWaitingWidget>[0];

beforeEach(() => {
  waiting.tools = [];
});

it("smiles once the last thing that waited is answered", () => {
  waiting.tools = [{ id: "t" }];
  const { container, rerender } = render(<MyWaitingWidget {...PROPS} />);
  expect(screen.getByText("rows")).toBeVisible();
  expect(container.querySelector("[data-all-done]")).toBeNull();

  waiting.tools = [];
  rerender(<MyWaitingWidget {...PROPS} title="Waiting" />);
  expect(container.querySelector("[data-all-done]")).toBeInTheDocument();
  expect(screen.getByText("Nothing is waiting for you")).toBeVisible();
});

it("only says there is nothing when nothing waited", () => {
  render(<MyWaitingWidget {...PROPS} />);
  expect(screen.getByText("empty")).toBeVisible();
});
