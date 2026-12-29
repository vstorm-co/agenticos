import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { trackingProject } from "@/test-utils/project-tracking";
import { ProjectHome } from "./project-home";

const state = vi.hoisted(() => ({
  apps: [] as unknown[],
  boards: {} as Record<string, unknown>,
  records: {} as Record<string, unknown>,
  chats: {} as Record<string, unknown>,
  files: undefined as unknown,
}));
vi.mock("@/hooks/use-artifacts", () => ({ useArtifacts: () => ({ artifacts: state.apps }) }));
vi.mock("@/hooks/use-durable-tasks", () => ({
  useDurableTasks: () => ({ boards: state.boards, records: state.records }),
}));
vi.mock("@/hooks/use-projects", () => ({
  useProjectChats: () => state.chats,
  useProjectFiles: () => ({ files: state.files }),
}));
vi.mock("@/components/artifacts/artifact-card", () => ({
  ArtifactCard: ({ artifact }: { artifact: { id: string } }) => <p>{`app ${artifact.id}`}</p>,
}));
vi.mock("@/components/agents/conversation-agents", () => ({ ConversationAgents: () => null }));
vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => <i>agent</i> }));

const project = { ...trackingProject, can_use: true, task_count: 0, tasks_done: 0 };
const task = (id: string, status: string, extra = {}) => ({
  id,
  table_id: "t1",
  title: `Task ${id}`,
  status,
  due_at: null,
  assignee_agent_id: null,
  ...extra,
});
const chat = (id: string, extra = {}) => ({
  id,
  title: `Chat ${id}`,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: null,
  owner: { name: "Anna" },
  ...extra,
});

beforeEach(() => {
  state.apps = [];
  state.boards = { data: [{ scope_kind: "project", scope_id: project.id, table_id: "t1" }] };
  state.records = { data: { items: [] } };
  state.chats = { chats: [], total: 0 };
  state.files = { items: [] };
});

it("brings together what was made, what is left, what was said and what is read", async () => {
  state.apps = [{ id: "a1" }];
  state.records = {
    data: {
      items: [
        task("1", "todo", { due_at: "2026-12-30T00:00:00Z", assignee_agent_id: "agent" }),
        task("2", "done"),
        task("3", "in_progress"),
      ],
    },
  };
  state.chats = {
    chats: [
      chat("1", { unread: true, working: { name: "Support" } }),
      chat("2", { title: null, agents: [], updated_at: "2026-12-02T00:00:00Z" }),
    ],
    total: 2,
  };
  state.files = {
    items: [
      { path: "docs", is_dir: true },
      { path: "docs/offer.pdf", is_dir: false },
    ],
  };
  const onOpen = vi.fn();
  render(<ProjectHome project={{ ...project, task_count: 3, tasks_done: 1 }} onOpen={onOpen} />);
  expect(screen.getByText("app a1")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Task 1/ })).toHaveTextContent("agent");
  expect(screen.queryByText("Task 2")).toBeNull();
  expect(screen.getByRole("link", { name: /Chat 1/ })).toHaveTextContent("Support");
  // Its halo fills the nearest positioned box, which without this is the whole page.
  expect(document.querySelector(".unread-dot")).toHaveClass("relative");
  expect(screen.getByText("offer.pdf")).toHaveAttribute("title", "docs/offer.pdf");
  for (const [region, section] of [
    ["Tasks", "tasks"],
    ["Chats", "chats"],
    ["Files", "files"],
  ] as const) {
    await userEvent.click(within(screen.getByRole("region", { name: region })).getByRole("button"));
    expect(onOpen).toHaveBeenLastCalledWith(section);
  }
});

it("leads to the first item of every part with nothing in it, instead of boxes saying so", async () => {
  const onOpen = vi.fn();
  const { rerender } = render(<ProjectHome project={project} onOpen={onOpen} />);
  expect(screen.queryByRole("region")).toBeNull();
  expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute(
    "href",
    expect.stringContaining(project.id),
  );
  await userEvent.click(screen.getByRole("button", { name: "New task" }));
  expect(onOpen).toHaveBeenLastCalledWith("tasks");
  await userEvent.click(screen.getByRole("button", { name: "Add file" }));
  expect(onOpen).toHaveBeenLastCalledWith("files");

  state.chats = { chats: [chat("1")], total: 1 };
  rerender(<ProjectHome project={{ ...project, task_count: 2, tasks_done: 2 }} onOpen={onOpen} />);
  expect(screen.getByRole("region", { name: "Tasks" })).toHaveTextContent("Every task is done");
  expect(screen.getByRole("region", { name: "Chats" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "New task" })).toBeNull();
  expect(screen.getByRole("button", { name: "Add file" })).toBeInTheDocument();
});

it("tells a reader who cannot add anything that the project is empty, once", () => {
  const reader = { ...project, can_use: false };
  const { rerender } = render(<ProjectHome project={reader} onOpen={vi.fn()} />);
  expect(screen.getByText("Nothing in this project yet")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
  state.chats = { chats: [chat("1")], total: 1 };
  rerender(<ProjectHome project={{ ...reader }} onOpen={vi.fn()} />);
  expect(screen.queryByText("Nothing in this project yet")).toBeNull();
});

it("offers a reader the files without a way to add one", () => {
  state.files = { items: [{ path: "a.txt", is_dir: false }] };
  render(<ProjectHome project={{ ...project, can_use: false }} onOpen={vi.fn()} />);
  expect(
    within(screen.getByRole("region", { name: "Files" })).getByRole("button"),
  ).toHaveTextContent("Open files");
});

it("shows what is loading and what could not be read in its own panel", () => {
  state.boards = { isLoading: true };
  state.chats = { chats: [], total: 0, isLoading: true };
  const { rerender } = render(<ProjectHome project={project} onOpen={vi.fn()} />);
  expect(screen.queryByText("No tasks yet")).toBeNull();
  state.boards = { error: new Error("tasks down") };
  state.chats = { chats: [], total: 0, error: new Error("chats down") };
  rerender(<ProjectHome project={{ ...project }} onOpen={vi.fn()} />);
  expect(within(screen.getByRole("region", { name: "Tasks" })).getByRole("alert")).toBeVisible();
  expect(within(screen.getByRole("region", { name: "Chats" })).getByRole("alert")).toBeVisible();
});
