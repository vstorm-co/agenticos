import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { RunWaitsFor } from "./run-waits-for";

const state = vi.hoisted(() => ({
  decides: true,
  calls: { approvals: [] as object[], isLoading: false, error: null as Error | null },
}));
vi.mock("@/hooks", () => ({ usePermissions: () => ({ can: () => state.decides }) }));
vi.mock("@/hooks/use-runs", () => ({ useParkedCalls: () => state.calls }));

function show() {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <RunWaitsFor runId="run-1" />
    </NextIntlClientProvider>,
  );
}

const CALL = { id: "ap-1", run_id: "run-1", tool_id: "notion_notion-search" };

describe("RunWaitsFor", () => {
  beforeEach(() => {
    state.decides = true;
    state.calls = { approvals: [], isLoading: false, error: null };
  });

  it("names the action a run waits on and links to that request", () => {
    state.calls.approvals = [CALL];
    show();

    expect(screen.getByText("Waiting for approval: Search in Notion")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the request" })).toHaveAttribute(
      "href",
      "/runs?tab=approvals&approval=ap-1&approvalRun=run-1",
    );
  });

  it("sends somebody who answers only their own calls to their inbox", () => {
    state.decides = false;
    state.calls.approvals = [CALL];
    show();

    expect(screen.getByRole("link")).toHaveAttribute("href", "/inbox");
  });

  it("tells a decider that everything is decided, and anybody else whom it waits for", () => {
    const { unmount } = show();
    expect(screen.getByText(/Every request is decided/)).toBeVisible();
    unmount();

    state.decides = false;
    show();
    expect(screen.getByText(/someone who may decide approvals/)).toBeVisible();
  });

  it("says nothing while it reads, and says so when it could not", () => {
    state.calls.isLoading = true;
    const { container, unmount } = show();
    expect(container).toBeEmptyDOMElement();
    unmount();

    state.calls = { approvals: [], isLoading: false, error: new Error("502") };
    show();
    expect(screen.getByText("What this run waits for could not be read.")).toBeVisible();
  });
});
