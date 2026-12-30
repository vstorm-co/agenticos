import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { ActionRequest, PendingApproval } from "@/types";
import { Perm } from "@/types/permissions";

import { ApprovalDock } from "./approval-dock";

vi.mock("@/hooks", () => ({
  usePermissions: () => ({ can: (permission: string) => permission === Perm.approvalsDecide }),
}));
vi.mock("@/hooks/use-organizations", () => ({ useOrganizationList: () => ({ data: [] }) }));

const approval = (over: Partial<PendingApproval> = {}): PendingApproval =>
  ({
    actionRequests: [{ id: "a-1", tool_name: "send_email", args: {} } as ActionRequest],
    reviewConfigs: [],
    runId: "r-1",
    messageId: null,
    ...over,
  }) as PendingApproval;

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it.each([
  ["Send email", "Approved: Send email"],
  ["Reject", "Rejected: Send email"],
])("folds the card into one line after %s, and lets it go", (button, said) => {
  const onDecisions = vi.fn();
  const view = render(<ApprovalDock approval={approval()} onDecisions={onDecisions} />);
  fireEvent.click(screen.getByRole("button", { name: button }));
  expect(onDecisions).toHaveBeenCalledOnce();

  view.rerender(<ApprovalDock approval={null} onDecisions={onDecisions} />);
  expect(screen.getByRole("status")).toHaveTextContent(said);
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.queryByRole("status")).toBeNull();
});

it("has nothing to say after only continuing the run", () => {
  const props = { onDecisions: vi.fn() };
  const view = render(<ApprovalDock {...props} approval={approval({ actionRequests: [] })} />);
  fireEvent.click(screen.getByRole("button", { name: "Retry resume" }));
  view.rerender(<ApprovalDock {...props} approval={null} />);
  expect(screen.queryByRole("status")).toBeNull();
});
