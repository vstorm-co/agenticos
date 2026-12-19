import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MAX_UPDATE_CALLERS, PublishDialog } from "./publish-dialog";
import type { AgentCallerList, AgentEnvironment } from "@/types/agents";

/**
 * Publish saying what it moves before it does it (#519).
 *
 * Publishing repoints exactly one environment - the default - and the first
 * publish creates it. A pinned environment stays where somebody put it, which
 * is the fact this dialog exists to surface: the agent with a client held back
 * on v9 is exactly the one where "Publish" hides the most.
 */

function environment(
  name: string,
  versionNumber: number,
  isDefault: boolean,
  tracksLatest = false,
): AgentEnvironment {
  return {
    id: `${name}-id`,
    agent_id: "a-1",
    name,
    version_id: `v${versionNumber}-id`,
    version: versionNumber,
    is_default: isDefault,
    tracks_latest: tracksLatest,
    behind_by: 0,
    logfire_token_secret_id: null,
    service_name: null,
    connections: [],
    guard_suite_ids: [],
    created_at: "2026-07-30T10:00:00Z",
  };
}

describe("the publish dialog", () => {
  it("says the first publish creates production and goes live at once", () => {
    render(
      <PublishDialog open onOpenChange={vi.fn()} version={1} environments={[]} onConfirm={vi.fn()}>
        <p>what the evals said</p>
      </PublishDialog>,
    );

    expect(screen.getByRole("heading", { name: "Publish v1?" })).toBeInTheDocument();
    expect(screen.getByText("what the evals said")).toBeInTheDocument();
    expect(
      screen.getByText(
        "This is the first publish, so it creates production on v1 - the agent has to have somewhere to run.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing of environments for an agent none reaches, like a judge", () => {
    render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={2}
        environments={null}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getByRole("heading", { name: "Publish v2?" })).toBeInTheDocument();
    expect(screen.queryByText(/production/)).toBeNull();
  });

  it("names what moves and what does not, the default included", () => {
    // Publishing mints a version and moves only what asked to be moved. The
    // question worth answering before the click is what changes for the people
    // using this agent - and for most agents the answer is nothing.
    render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={13}
        environments={[
          environment("production", 12, true),
          environment("dev", 12, false, true),
          environment("client-a", 9, false),
        ]}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getByText("production stays on v12 until you promote.")).toBeInTheDocument();
    expect(screen.getByText("dev follows every publish, so it moves to v13.")).toBeInTheDocument();
    expect(screen.getByText("client-a stays on v9 until you promote.")).toBeInTheDocument();
  });

  it("publishes on confirm and closes on cancel", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <PublishDialog
        open
        onOpenChange={onOpenChange}
        version={2}
        environments={[environment("production", 1, true)]}
        onConfirm={onConfirm}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Publish" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("disables both buttons while the publish is in flight", () => {
    render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={2}
        environments={[]}
        publishing
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  });
});

it("says guarded followers wait for their suites, while unguarded followers move", () => {
  render(
    <PublishDialog
      open
      onOpenChange={vi.fn()}
      version={3}
      environments={[
        { ...environment("production", 2, true, true), guard_suite_ids: ["suite-1"] },
        environment("dev", 2, false, true),
      ]}
      guardNames={{ "suite-1": "Smoke" }}
      onConfirm={vi.fn()}
    />,
  );
  expect(
    screen.getByText("production is guarded by Smoke: it moves to v3 only after all guards pass."),
  ).toBeVisible();
  expect(screen.getByText("dev follows every publish, so it moves to v3.")).toBeVisible();
});

it("offers testing as the primary action when the last draft test broke cases", async () => {
  const onTest = vi.fn();
  const onConfirm = vi.fn();
  render(
    <PublishDialog
      open
      onOpenChange={vi.fn()}
      version={3}
      environments={null}
      draftBreaks
      onTest={onTest}
      onConfirm={onConfirm}
    />,
  );
  expect(screen.getByRole("button", { name: "Publish anyway" })).not.toHaveClass("bg-action");
  expect(screen.getByRole("button", { name: "Test draft" })).toHaveClass("bg-action");
  await userEvent.click(screen.getByRole("button", { name: "Test draft" }));
  expect(onTest).toHaveBeenCalledOnce();
  expect(onConfirm).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Publish anyway" }));
  expect(onConfirm).toHaveBeenCalledOnce();
});

it("states the guard count when suite names are unavailable", () => {
  render(
    <PublishDialog
      open
      onOpenChange={vi.fn()}
      version={3}
      environments={[
        { ...environment("production", 2, true, true), guard_suite_ids: ["one", "two"] },
      ]}
      onConfirm={vi.fn()}
    />,
  );
  expect(
    screen.getByText(
      "production is guarded by 2 guard suites: it moves to v3 only after all guards pass.",
    ),
  ).toBeVisible();
});

describe("the callers a publish can move", () => {
  const callers: AgentCallerList = {
    items: [
      { agent_id: "lead", name: "Lead", pinned_version: 2, stale: true, can_publish: true },
      { agent_id: "qa", name: "QA", pinned_version: null, stale: true, can_publish: true },
      { agent_id: "ops", name: "Ops", pinned_version: 1, stale: true, can_publish: false },
    ],
    hidden: 2,
  };

  it("moves only the callers the publisher selects", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "ready", list: callers }}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByRole("group", { name: "Agents that delegate to this one" })).toBeVisible();
    const lead = screen.getByRole("checkbox", { name: "Move Lead from v2 to v3" });
    const qa = screen.getByRole("checkbox", {
      name: "Move QA to v3 - the version it pins no longer exists",
    });
    expect(lead).not.toBeChecked();
    expect(qa).not.toBeChecked();
    expect(screen.getByText("You may not republish Ops, so it keeps its pin.")).toBeVisible();
    expect(
      screen.getByText(
        "2 more agents you cannot see also delegate to this one and keep their pins.",
      ),
    ).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Publish" }));
    expect(onConfirm).toHaveBeenLastCalledWith([]);

    await user.click(lead);
    await user.click(screen.getByRole("button", { name: "Publish" }));
    expect(onConfirm).toHaveBeenCalledWith(["lead"]);

    await user.click(qa);
    await user.click(screen.getByRole("button", { name: "Publish" }));
    expect(onConfirm).toHaveBeenLastCalledWith(["lead", "qa"]);
  });

  it("explains nothing it cannot move, and says nothing when nobody pins the agent", () => {
    const { rerender } = render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "ready", list: { items: callers.items.slice(2), hidden: 0 } }}
        onConfirm={vi.fn()}
      />,
    );
    expect(screen.queryByText(/republished with v3 pinned/)).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();

    rerender(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "ready", list: { items: [], hidden: 0 } }}
        onConfirm={vi.fn()}
      />,
    );
    expect(screen.queryByText("Agents that delegate to this one")).not.toBeInTheDocument();
  });

  it("names a single hidden caller in the singular", () => {
    render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "ready", list: { items: [], hidden: 1 } }}
        onConfirm={vi.fn()}
      />,
    );
    expect(
      screen.getByText("1 more agent you cannot see also delegates to this one and keeps its pin."),
    ).toBeVisible();
  });

  it("clears the selection when the dialog reopens", async () => {
    const user = userEvent.setup();
    const props = {
      onOpenChange: vi.fn(),
      version: 3,
      environments: null,
      callers: { status: "ready", list: callers } as const,
      onConfirm: vi.fn(),
    };
    const { rerender } = render(<PublishDialog open {...props} />);
    await user.click(screen.getByRole("checkbox", { name: "Move Lead from v2 to v3" }));

    rerender(<PublishDialog open={false} {...props} />);
    rerender(<PublishDialog open {...props} />);

    expect(screen.getByRole("checkbox", { name: "Move Lead from v2 to v3" })).not.toBeChecked();
  });

  it("holds the publish until the callers are known, and says when they could not be", () => {
    const { rerender } = render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "loading" }}
        onConfirm={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();

    rerender(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "failed" }}
        onConfirm={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: "Publish" })).toBeEnabled();
    expect(
      screen.getByText(
        "Could not check which agents delegate to this one. Publishing now moves none of them.",
      ),
    ).toBeVisible();
  });

  it("limits the selection to the number of callers one publish may move", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const many = Array.from({ length: MAX_UPDATE_CALLERS + 1 }, (_, index) => ({
      agent_id: `a${index}`,
      name: `Agent ${index}`,
      pinned_version: 1,
      stale: true,
      can_publish: true,
    }));
    render(
      <PublishDialog
        open
        onOpenChange={vi.fn()}
        version={3}
        environments={null}
        callers={{ status: "ready", list: { items: many, hidden: 0 } }}
        onConfirm={onConfirm}
      />,
    );
    const last = screen.getByRole("checkbox", {
      name: `Move Agent ${MAX_UPDATE_CALLERS} from v1 to v3`,
    });
    expect(last).not.toBeChecked();
    expect(last).toBeEnabled();
    for (let index = 0; index < MAX_UPDATE_CALLERS; index++) {
      await user.click(screen.getByRole("checkbox", { name: `Move Agent ${index} from v1 to v3` }));
    }
    expect(last).toBeDisabled();
    expect(
      screen.getByText(
        `Only ${MAX_UPDATE_CALLERS} agents can move in one publish. Untick some to choose others.`,
      ),
    ).toBeVisible();

    await user.click(screen.getByRole("checkbox", { name: "Move Agent 0 from v1 to v3" }));
    expect(last).toBeEnabled();
    await user.click(last);
    await user.click(screen.getByRole("button", { name: "Publish" }));
    const sent = onConfirm.mock.calls[0]?.[0] as string[];
    expect(sent).toHaveLength(MAX_UPDATE_CALLERS);
    expect(sent).toContain(`a${MAX_UPDATE_CALLERS}`);
    expect(sent).not.toContain("a0");
  });
});
