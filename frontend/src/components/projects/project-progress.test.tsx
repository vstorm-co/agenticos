import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { ProjectProgress, ProjectStatus } from "@/components/projects/project-progress";
import type { Project } from "@/types/projects";

function project(overrides: Partial<Project>): Project {
  return {
    id: "p1",
    name: "Launch",
    description: null,
    instructions: "",
    default_agent_id: null,
    default_agent_name: null,
    owner_user_id: null,
    visibility: "private",
    backend: "state",
    runtime: null,
    chat_count: 2,
    last_active_at: null,
    shared_groups: [],
    can_use: true,
    can_edit: true,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

it("counts done tasks, and draws nothing for a project without any", () => {
  const { container, rerender } = render(
    <ProjectProgress project={project({ task_count: 4, tasks_done: 1 })} />,
  );
  expect(screen.getByRole("progressbar", { name: "1 of 4 done" })).toBeInTheDocument();
  rerender(<ProjectProgress project={project({})} />);
  expect(container).toBeEmptyDOMElement();
});

it("says the most pressing thing first: a waiting task, then an answer, then activity", () => {
  const busy = { has_unread_chats: true, last_active_at: new Date().toISOString() };
  const { rerender } = render(<ProjectStatus project={project({ ...busy, tasks_waiting: 2 })} />);
  expect(screen.getByText("2 tasks wait for a person")).toBeInTheDocument();
  rerender(<ProjectStatus project={project(busy)} />);
  expect(screen.getByText("New answers in chats")).toBeInTheDocument();
  rerender(<ProjectStatus project={project({ ...busy, has_unread_chats: false })} />);
  expect(screen.getByText(/^Active /)).toBeInTheDocument();
  rerender(<ProjectStatus project={project({})} />);
  expect(screen.getByText("2 chats")).toBeInTheDocument();
});
