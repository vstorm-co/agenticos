import { ChatCostContext } from "@/components/settings/console-experience-provider";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DelegationPanels } from "./delegation-panel";
import type { Delegation } from "@/types";

// The renderer is tested on its own; here the delegate's answer only has to be
// identifiable, and the real one is loaded through `next/dynamic`.
vi.mock("./markdown-content", () => ({
  MarkdownContent: ({ content }: { content: string }) => (
    <div data-testid="markdown">{content}</div>
  ),
}));
// Panels are what this file is about, not who may open a run. The link that
// permission gates is proved through the real hook in
// `delegation-panel.integration.test.tsx`.
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));

const SPECIALIST = {
  description: "Checks refunds",
  instructions: "Read the handbook.",
  model: "Claude",
};

function delegation(overrides: Partial<Delegation> = {}): Delegation {
  return {
    taskId: "t1",
    subagent: "researcher",
    depth: 0,
    mode: "sync",
    prompt: "find three papers on retrieval",
    parentTaskId: null,
    status: "running",
    specialist: null,
    harness: null,
    text: "",
    thinking: "",
    steps: [],
    runId: null,
    costUsd: null,
    inputTokens: null,
    outputTokens: null,
    error: null,
    ...overrides,
  };
}

describe("DelegationPanels - one panel per delegation", () => {
  it("draws nothing when the turn delegated nothing", () => {
    const { container } = render(<DelegationPanels delegations={[]} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("gives three concurrent specialists three panels, not one paragraph", () => {
    render(
      <DelegationPanels
        delegations={[
          delegation({ taskId: "t1", subagent: "researcher", text: "found three" }),
          delegation({ taskId: "t2", subagent: "writer", text: "once upon a time" }),
          delegation({ taskId: "t3", subagent: "critic", text: "too long" }),
        ]}
      />,
    );

    // Closed while they work - three streams at once is a wall - and each opens.
    const headers = screen.getAllByRole("button", { expanded: false });
    expect(headers).toHaveLength(3);
    headers.forEach((header) => fireEvent.click(header));
    expect(screen.getAllByTestId("markdown").map((node) => node.textContent)).toEqual([
      "found three",
      "once upon a time",
      "too long",
    ]);
  });

  it("shows who is working and what they were asked", () => {
    // A delegation whose brief nobody can see is a black box that costs money.
    render(<DelegationPanels delegations={[delegation()]} />);

    expect(screen.getByText("Researcher")).toBeInTheDocument();
    expect(screen.getByText("working…")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText("find three papers on retrieval")).toBeInTheDocument();
  });

  it("says when a delegation runs in the background", () => {
    // Its frames arrive after the parent has answered, so a panel that did not say
    // so would read as an answer that never came.
    render(<DelegationPanels delegations={[delegation({ mode: "async" })]} />);

    expect(screen.getByText("Background")).toBeInTheDocument();
  });
});

describe("DelegationPanels - a line until it is opened", () => {
  it("keeps a running delegation closed, counting what it has done", () => {
    render(
      <DelegationPanels
        delegations={[
          delegation({
            text: "half an answ",
            steps: [
              { id: "c1", name: "search_documents", ok: true, title: null },
              { id: "c2", name: "search_documents", ok: null, title: null },
            ],
          }),
        ]}
      />,
    );

    expect(screen.getByText("2 actions")).toBeInTheDocument();
    expect(screen.queryByTestId("markdown")).toBeNull();
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByTestId("markdown")).toBeInTheDocument();
  });

  it("closes the panel when the delegation reports, keeping the header", () => {
    const { rerender } = render(<DelegationPanels delegations={[delegation({ text: "done" })]} />);
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByTestId("markdown")).toBeInTheDocument();

    rerender(
      <DelegationPanels
        delegations={[
          delegation({ status: "completed", text: "done", costUsd: 0.0042, inputTokens: 1200 }),
        ]}
      />,
    );

    expect(screen.queryByTestId("markdown")).toBeNull();
    expect(screen.getByText("Researcher")).toBeInTheDocument();
    expect(screen.getByText("finished")).toBeInTheDocument();
    expect(screen.getByText("$0.0042")).toBeInTheDocument();
  });

  it("mounts an already-finished delegation closed", () => {
    // A conversation reopened after a turn that delegated: nobody is watching it
    // happen, so it is a line rather than a wall of somebody else's transcript.
    render(<DelegationPanels delegations={[delegation({ status: "completed", text: "done" })]} />);

    expect(screen.getByRole("button", { expanded: false })).toBeInTheDocument();
    expect(screen.queryByTestId("markdown")).toBeNull();
  });

  it("opens on click and closes again", async () => {
    render(<DelegationPanels delegations={[delegation({ status: "completed", text: "done" })]} />);
    const header = screen.getByRole("button");

    await userEvent.click(header);
    expect(screen.getByTestId("markdown")).toBeInTheDocument();

    await userEvent.click(header);
    expect(screen.queryByTestId("markdown")).toBeNull();
  });

  it("leaves a panel alone while it is still running", () => {
    // The status-transition check must not close a panel on every re-render, which
    // is what a streaming delegation produces one of per delta.
    const { rerender } = render(<DelegationPanels delegations={[delegation({ text: "a" })]} />);
    fireEvent.click(screen.getByRole("button", { expanded: false }));
    rerender(<DelegationPanels delegations={[delegation({ text: "ab" })]} />);

    expect(screen.getByRole("button", { expanded: true })).toBeInTheDocument();
    expect(screen.getByTestId("markdown")).toHaveTextContent("ab");
  });
});

describe("DelegationPanels - how a delegation ended", () => {
  it("says why a delegation failed instead of showing an empty panel", async () => {
    render(
      <DelegationPanels
        delegations={[delegation({ status: "failed", error: "the provider refused" })]}
      />,
    );

    expect(screen.getByText("failed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button"));
    expect(screen.getByText("the provider refused")).toBeInTheDocument();
  });

  it("marks a delegation the run never got to finish", () => {
    render(<DelegationPanels delegations={[delegation({ status: "cancelled" })]} />);

    expect(screen.getByText("stopped")).toBeInTheDocument();
  });

  it("shows a delegate that stopped for a person as waiting, not working", () => {
    // The bug this state exists to fix: a parked delegate must not read "working…"
    // for the length of the wait. The panel mounts closed, like any non-running one.
    render(<DelegationPanels delegations={[delegation({ status: "awaiting_approval" })]} />);

    expect(screen.getByText("waiting for approval")).toBeInTheDocument();
    expect(screen.queryByText("working…")).toBeNull();
    expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "false");
  });

  it("reports the tokens behind the cost, and zero for a run that measured none", () => {
    render(
      <DelegationPanels
        delegations={[
          delegation({ taskId: "t1", status: "completed", costUsd: 0.5, inputTokens: 10 }),
          delegation({ taskId: "t2", status: "completed", costUsd: 0.25 }),
        ]}
      />,
    );

    expect(screen.getByText("$0.50")).toHaveAttribute("title", "10 input · 0 output tokens");
    expect(screen.getByText("$0.25")).toHaveAttribute("title", "0 input · 0 output tokens");
  });

  it("says nothing about cost when nothing was measured", () => {
    render(<DelegationPanels delegations={[delegation({ status: "completed" })]} />);

    expect(screen.queryByTitle(/tokens/)).toBeNull();
  });
});

describe("DelegationPanels - the delegate's own work", () => {
  it("narrates the delegate's tool calls, which the parent's transcript cannot", () => {
    render(
      <DelegationPanels
        delegations={[
          delegation({
            steps: [
              { id: "c1", name: "search_documents", ok: true, title: null },
              { id: "c2", name: "search_documents", ok: null, title: null },
              { id: "c3", name: "fetch_url", ok: false, title: null },
            ],
          }),
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { expanded: false }));

    expect(screen.getByText("Knowledge Base Search")).toBeInTheDocument();
    expect(screen.getByText("Searching the documents")).toBeInTheDocument();
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByLabelText("Failed")).toBeInTheDocument();
  });

  it("shows the delegate's reasoning apart from its answer", () => {
    render(
      <DelegationPanels
        delegations={[delegation({ thinking: "three sources should do", text: "found three" })]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { expanded: false }));

    expect(screen.getByText("three sources should do")).toBeInTheDocument();
    expect(screen.getByTestId("markdown")).toHaveTextContent("found three");
  });
});

describe("DelegationPanels - nesting", () => {
  it("draws a specialist's own delegation inside it, not beside it", () => {
    render(
      <DelegationPanels
        delegations={[
          delegation({ taskId: "t1", subagent: "researcher" }),
          delegation({ taskId: "t2", subagent: "assistant", depth: 1, parentTaskId: "t1" }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /Researcher/ }));
    const parent = screen.getByText("Researcher").closest("div.border-l");
    expect(parent).not.toBeNull();
    expect(parent!).toContainElement(screen.getByText("Assistant"));
  });

  it("hides a nested delegation with its parent", () => {
    // Folding the parent away has to fold what it delegated away too, or a closed
    // researcher leaves its assistant floating at the top level.
    render(
      <DelegationPanels
        delegations={[
          delegation({ taskId: "t1", subagent: "researcher", status: "completed" }),
          delegation({ taskId: "t2", subagent: "assistant", depth: 1, parentTaskId: "t1" }),
        ]}
      />,
    );

    expect(screen.queryByText("Assistant")).toBeNull();
  });
});

describe("DelegationPanels - once the turn is over", () => {
  it("leaves a finished exchange to the answer's byline rather than repeating it beneath", () => {
    // The answer carries "Talked it through with…", which opens the same
    // exchange; drawing it again under the transcript repeated it (2026-11-06).
    const { container } = render(
      <DelegationPanels
        settled
        delegations={[
          delegation({ taskId: "t1", subagent: "researcher", status: "completed" }),
          delegation({ taskId: "t2", subagent: "writer", status: "failed", error: "refused" }),
          delegation({ taskId: "t3", subagent: "critic", status: "cancelled" }),
        ]}
      />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("keeps a background exchange, which reports after the turn", () => {
    render(
      <DelegationPanels
        settled
        delegations={[
          delegation({ taskId: "t1", subagent: "researcher", status: "completed" }),
          delegation({ taskId: "t3", subagent: "critic", status: "completed", mode: "async" }),
        ]}
      />,
    );

    expect(screen.getByRole("log").textContent).toMatch(/critic/i);
    expect(screen.getByRole("log").textContent).not.toMatch(/researcher/i);
  });

  it("keeps an exchange still at work after the answer", () => {
    render(<DelegationPanels settled delegations={[delegation({ status: "running" })]} />);

    expect(screen.getByRole("log")).toBeInTheDocument();
  });

  it("keeps a stopped specialist that can still be kept", () => {
    render(
      <DelegationPanels
        settled
        delegations={[delegation({ status: "cancelled", specialist: SPECIALIST })]}
      />,
    );

    expect(screen.getByText("stopped")).toBeInTheDocument();
  });
});

describe("DelegationPanels - while the turn runs", () => {
  it("draws the team as a conversation rather than as panels", () => {
    render(
      <DelegationPanels
        conversation
        parent={{ id: "p", slug: "chief-of-staff", name: "Chief of Staff" }}
        delegations={[delegation()]}
      />,
    );

    expect(screen.getByText("Chief of Staff hands this to Researcher")).toBeInTheDocument();
    expect(screen.queryByRole("button", { expanded: false })).toBeNull();
  });
});

it.each(["completed", "failed", "cancelled"] as const)(
  "does not duplicate a settled %s coding task beneath the transcript",
  (status) => {
    const { container } = render(
      <DelegationPanels settled delegations={[delegation({ status, harness: "claude_code" })]} />,
    );
    expect(container).toBeEmptyDOMElement();
  },
);

it("keeps a nested specialist reachable after its synchronous parent is folded away", () => {
  render(
    <DelegationPanels
      settled
      delegations={[
        delegation({ taskId: "parent", status: "completed" }),
        delegation({
          taskId: "child",
          parentTaskId: "parent",
          depth: 1,
          subagent: "critic",
          status: "completed",
          specialist: SPECIALIST,
        }),
      ]}
    />,
  );
  expect(screen.getByText("Critic")).toBeInTheDocument();
});

it("hides a delegation's cached cost under the reader policy", () => {
  render(
    <ChatCostContext.Provider value={false}>
      <DelegationPanels
        delegations={[delegation({ status: "completed", costUsd: 0.0042, inputTokens: 1200 })]}
      />
    </ChatCostContext.Provider>,
  );
  expect(screen.queryByText(/\$0.0042/)).toBeNull();
  expect(screen.getByText("Researcher")).toBeVisible();
});
