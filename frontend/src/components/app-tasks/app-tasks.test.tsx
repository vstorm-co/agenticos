import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppTaskBar } from "./app-task-bar";
import { NewAppTaskDialog } from "./new-app-task-dialog";
import { ProjectWorkflowRuns } from "@/components/projects/project-workflow-runs";
import { apiClient } from "@/lib/api-client";
import { appTaskFileFixture, appTaskFixture } from "@/test-utils/app-task";
import type { AppTask } from "@/types/app-task";
import type { Project } from "@/types/projects";

/**
 * Where a person sees the work done through an App (#3712): the task bar above
 * the page, the dialog that starts a task, and the Project's Workflow runs tab.
 */

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

function wrapped(node: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

/** Answers each GET by the start of its path. */
function serve(routes: Record<string, unknown>) {
  return vi.spyOn(apiClient, "get").mockImplementation(async (path: string) => {
    const match = Object.keys(routes)
      .sort((a, b) => b.length - a.length)
      .find((prefix) => path.startsWith(prefix));
    if (match === undefined) throw new Error(`unexpected GET ${path}`);
    return routes[match];
  });
}

const PROJECTS = {
  items: [
    { id: "p1", name: "Legal", can_use: true },
    { id: "p2", name: "Board", can_use: false },
  ],
  total: 2,
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the task bar", () => {
  const task = appTaskFixture({
    status: "completed",
    deliverables: [
      appTaskFileFixture({
        id: "r1",
        role: "deliverable",
        field: null,
        filename: "summary.md",
        presented: {
          origin: { kind: "project", project_id: "p1" },
          path: "Contract review/Q3/results/summary.md",
          name: "summary.md",
          size: 12,
        },
      }),
    ],
  });

  it("names the open task, where its files are kept and how it stands", async () => {
    serve({ "/apps/a1/tasks": { items: [task], total: 1 } });
    wrapped(
      <AppTaskBar
        artifactId="a1"
        appTitle="Contract review"
        taskId="t1"
        open={{ task, projectName: "Legal" }}
        missing={false}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByText("Completed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Legal \/ Contract review\/Q3/ })).toHaveAttribute(
      "href",
      "/projects/p1?tab=runs",
    );
    await userEvent.click(screen.getByRole("button", { name: "1 result" }));
    expect(await screen.findByText("summary.md")).toBeInTheDocument();
  });

  it("marks a task the person may only read, and a personal one", () => {
    serve({ "/apps/a1/tasks": { items: [], total: 0 } });
    const personal = { ...task, project_id: null, folder: null, can_continue: false };
    wrapped(
      <AppTaskBar
        artifactId="a1"
        appTitle="Contract review"
        taskId="t1"
        open={{ task: personal, projectName: null }}
        missing={false}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByText("Personal")).toBeInTheDocument();
    expect(screen.getByText("Read only")).toBeInTheDocument();
  });

  it("finds any of the App's tasks by name, and says how many it does not show", async () => {
    const older = appTaskFixture({ id: "t2", title: "Q2" });
    const get = vi
      .spyOn(apiClient, "get")
      .mockImplementation(async (path: string) =>
        path.includes("q=Q1") ? { items: [], total: 0 } : { items: [task, older], total: 45 },
      );
    const onSelect = vi.fn();
    wrapped(
      <AppTaskBar
        artifactId="a1"
        appTitle="Contract review"
        taskId="t1"
        open={{ task, projectName: "Legal" }}
        missing={false}
        onSelect={onSelect}
      />,
    );
    // Nothing is listed until the person looks.
    expect(get).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Task" }));
    expect(await screen.findByRole("button", { name: "Q2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Q3" })).toHaveAttribute("aria-current", "true");
    expect(screen.getByText("43 more tasks. Search to find them.")).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("/apps/a1/tasks?limit=20");

    await userEvent.type(screen.getByLabelText("Find a task"), "Q1");
    expect(await screen.findByText("No task has that name")).toBeInTheDocument();
    expect(get).toHaveBeenLastCalledWith("/apps/a1/tasks?limit=20&q=Q1");
    expect(screen.queryByRole("button", { name: "No task" })).toBeNull();

    await userEvent.clear(screen.getByLabelText("Find a task"));
    await userEvent.click(await screen.findByRole("button", { name: "Q2" }));
    expect(onSelect).toHaveBeenLastCalledWith("t2");
    await userEvent.click(screen.getByRole("button", { name: "Task" }));
    await userEvent.click(await screen.findByRole("button", { name: "No task" }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it("says a task in the address cannot be opened", () => {
    serve({ "/apps/a1/tasks": { items: [], total: 0 } });
    wrapped(
      <AppTaskBar
        artifactId="a1"
        appTitle="Contract review"
        taskId="gone"
        open={null}
        missing
        onSelect={vi.fn()}
      />,
    );
    expect(
      screen.getByText("It was deleted, or you no longer have access to it."),
    ).toBeInTheDocument();
  });
});

describe("starting a task", () => {
  function dialog(onCreated = vi.fn()) {
    serve({ "/projects": PROJECTS });
    wrapped(
      <NewAppTaskDialog
        open
        onOpenChange={vi.fn()}
        artifactId="a1"
        appTitle="Contract review"
        onCreated={onCreated}
      />,
    );
    return onCreated;
  }

  it("never assumes where its files go: personal is chosen, not defaulted", async () => {
    dialog();
    await userEvent.type(screen.getByLabelText("Name"), "Q3");
    expect(screen.getByRole("button", { name: "Start task" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /In a Project/ })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(screen.getByRole("radio", { name: /Personal/ })).toHaveAttribute(
      "aria-checked",
      "false",
    );
  });

  it("keeps a Project task in a folder named after the App and the task", async () => {
    const created = { ...appTaskFixture(), id: "t9" } satisfies AppTask;
    const post = vi.spyOn(apiClient, "post").mockResolvedValue(created);
    const onCreated = dialog();
    await userEvent.type(screen.getByLabelText("Name"), "Q3 / suppliers");
    await userEvent.click(screen.getByRole("radio", { name: /In a Project/ }));
    expect(screen.getByLabelText("Folder")).toHaveValue("Contract review/Q3 suppliers");
    await userEvent.click(screen.getByRole("combobox", { name: "Project" }));
    // Only a Project the person may add work to is offered.
    expect(screen.queryByRole("option", { name: "Board" })).toBeNull();
    await userEvent.click(await screen.findByRole("option", { name: "Legal" }));
    await userEvent.click(screen.getByRole("button", { name: "Start task" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(created));
    expect(post).toHaveBeenCalledWith("/apps/a1/tasks", {
      title: "Q3 / suppliers",
      destination: { kind: "project", project_id: "p1", folder: "Contract review/Q3 suppliers" },
    });
  });

  it("starts a personal task when the person chooses one", async () => {
    const post = vi.spyOn(apiClient, "post").mockResolvedValue(appTaskFixture());
    dialog();
    await userEvent.type(screen.getByLabelText("Name"), "Mine");
    await userEvent.click(screen.getByRole("radio", { name: /Personal/ }));
    await userEvent.click(screen.getByRole("button", { name: "Start task" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/apps/a1/tasks", {
        title: "Mine",
        destination: { kind: "personal" },
      }),
    );
  });
});

describe("a Project's Workflow runs", () => {
  const project = { id: "p1", name: "Legal" } as Project;
  const summary = appTaskFixture({
    status: "failed",
    run_count: 2,
    workflow_ids: ["w1"],
    workflow_names: ["Review contract"],
  });
  const detail = appTaskFixture({
    ...summary,
    inputs: [appTaskFileFixture()],
    state: { step: 2 },
    runs: [
      {
        id: "run1",
        workflow_id: "w1",
        workflow_name: "Review contract",
        status: "failed",
        revision: 1,
        started_by_user_id: "u1",
        started_by_name: "Ada",
        retry_of_run_id: null,
        created_at: "2026-12-01T10:00:00Z",
        ended_at: "2026-12-01T10:01:00Z",
        error_message: "The PDF could not be read",
      },
    ],
  });

  it("lists the Project's tasks and opens one to its runs, inputs and results", async () => {
    serve({ "/projects/p1/tasks": { items: [summary], total: 1 }, "/app-tasks/t1": detail });
    wrapped(<ProjectWorkflowRuns project={project} />);
    const row = await screen.findByRole("button", { name: /Q3/ });
    expect(within(row).getByText("Failed")).toBeInTheDocument();
    await userEvent.click(row);
    expect(await screen.findByText("The PDF could not be read")).toBeInTheDocument();
    expect(screen.getByText("contract.pdf")).toBeInTheDocument();
    expect(screen.getByText("1 saved answer.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Contract review" })).toHaveAttribute(
      "href",
      "/apps/a1?task=t1",
    );
  });

  it("narrows by status, workflow and dates, the last day included", async () => {
    const get = serve({ "/projects/p1/tasks": { items: [summary], total: 1 } });
    wrapped(<ProjectWorkflowRuns project={project} />);
    await screen.findByRole("button", { name: /Q3/ });
    await userEvent.selectOptions(screen.getByLabelText("Status"), "failed");
    await userEvent.selectOptions(screen.getByLabelText("Workflow"), "w1");
    await userEvent.type(screen.getByLabelText("To"), "2026-12-01");
    await waitFor(() => {
      const last = String(get.mock.calls.at(-1)?.[0]);
      expect(last).toContain("status=failed");
      expect(last).toContain("workflow_id=w1");
      expect(last).toContain(`until=${encodeURIComponent("2026-12-02T00:00:00.000Z")}`);
    });
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(String(get.mock.calls.at(-1)?.[0])).not.toContain("status="));
  });

  it("says when nothing has run, and when nothing matches", async () => {
    serve({ "/projects/p1/tasks": { items: [], total: 0 } });
    wrapped(<ProjectWorkflowRuns project={project} />);
    expect(await screen.findByText("No workflow runs yet")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Status"), "running");
    expect(await screen.findByText("No runs match")).toBeInTheDocument();
  });
});
