vi.mock("@/components/projects/project-tracking-control", () => ({
  ProjectTrackingControl: () => null,
}));
import { Suspense, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { qk } from "@/lib/query-keys";
import type { InfiniteData } from "@tanstack/react-query";
import type { ProjectChatList } from "@/lib/projects-api";
import type { Project } from "@/types/projects";
import { ApiError } from "@/lib/api-error";
import ProjectPage from "./page";

let project: Project | null = null;
let projectError: Error | null = null;
let tab = "files";
vi.mock("@/hooks/use-organizations", async () => ({
  ...(await vi.importActual<typeof import("@/hooks/use-organizations")>(
    "@/hooks/use-organizations",
  )),
  useOrganizationList: () => ({ data: [] }),
}));
vi.mock("@/hooks/use-url-state", () => ({ useUrlState: () => [tab, vi.fn()] }));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks/use-projects", async () => {
  const actual =
    await vi.importActual<typeof import("@/hooks/use-projects")>("@/hooks/use-projects");
  return {
    ...actual,
    useProject: () => ({
      project,
      isLoading: project === null && !projectError,
      error: projectError,
    }),
    useProjectChats: () => ({
      chats: [],
      total: 0,
      isLoading: false,
      error: null,
      hasMore: false,
      loadingMore: false,
      loadMore: vi.fn(),
    }),
    useProjectFiles: () => ({
      files: null,
      isLoading: true,
      error: null,
      uploads: [],
      upload: { isPending: false },
      addFolder: {},
      remove: {},
    }),
  };
});
let client: QueryClient;
function wrapper({ children }: { children: ReactNode }) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}
type MountedPage = Pick<ReturnType<typeof render>, "container" | "rerender">;

async function mount(page: ReactNode): Promise<MountedPage> {
  let view: MountedPage | undefined;
  await act(async () => {
    view = render(page, { wrapper });
  });
  if (view === undefined) throw new Error("Project page did not mount");
  return view;
}

beforeEach(() => {
  project = null;
  projectError = null;
  tab = "files";
});

describe("project loading layout", () => {
  it.each(["files", "chats", "tasks", "apps", "runs", "settings"])(
    "keeps the selected %s tab while the project loads",
    async (selected) => {
      tab = selected;
      await mount(<ProjectPage params={Promise.resolve({ id: "p-1" })} />);
      const active = await screen.findByRole("tab", { selected: true });
      expect(active).toBeDisabled();
      expect(active).toHaveAttribute("data-state", "active");
      expect(screen.getAllByRole("tab")).toHaveLength(7);
    },
  );

  it("reserves the task toolbar and lanes on a direct link before project data arrives", async () => {
    tab = "tasks";
    await mount(<ProjectPage params={Promise.resolve({ id: "p-1" })} />);
    const panel = await screen.findByRole("tabpanel", { name: "Tasks" });
    expect(panel.querySelector(".border-b .h-9")).toBeInTheDocument();
    expect(panel.querySelectorAll(".grid-flow-col .w-80")).toHaveLength(6);
  });

  it("preserves the header and tabs while the files fill the same two-pane grid", async () => {
    const params = Promise.resolve({ id: "p-1" });
    const { container, rerender } = await mount(<ProjectPage params={params} />);
    const tabs = await screen.findByRole("tablist");
    const header = container.querySelector("h1");
    const files = screen.getByRole("tabpanel", { name: "Files" });
    const gridClasses = Array.from(files.querySelectorAll(".grid")).map((node) => node.className);
    project = {
      id: "p-1",
      name: "Launch",
      description: null,
      instructions: "",
      default_agent_id: null,
      default_agent_name: null,
      owner_user_id: "me",
      visibility: "private",
      backend: "state",
      runtime: null,
      chat_count: 0,
      last_active_at: null,
      shared_groups: [],
      can_use: false,
      can_edit: false,
      created_at: null,
      updated_at: null,
    };
    rerender(<ProjectPage params={params} />);
    expect(await screen.findByRole("heading", { name: "Launch" })).toBe(header);
    expect(screen.getByText("L")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByRole("tablist")).toBe(tabs);
    expect(screen.getByRole("tabpanel", { name: "Files" })).toBe(files);
    expect(Array.from(files.querySelectorAll(".grid")).map((node) => node.className)).toEqual(
      gridClasses,
    );
  });
});

it("opens a project on Chats while keeping explicit Files links", async () => {
  tab = "";
  const view = await mount(<ProjectPage params={Promise.resolve({ id: "p-1" })} />);
  expect(await screen.findByRole("tab", { selected: true })).toHaveTextContent("Chats");
  expect(screen.getAllByRole("tab")[0]).toHaveTextContent("Chats");
  view.rerender(<ProjectPage params={Promise.resolve({ id: "p-1" })} />);
  tab = "files";
  view.rerender(<ProjectPage params={Promise.resolve({ id: "p-1" })} />);
  expect(await screen.findByRole("tab", { selected: true })).toHaveTextContent("Files");
});

it.each([0, 12])("counts %s chats in the tab without a separate count toolbar", async (count) => {
  tab = "chats";
  project = {
    id: "p-1",
    name: "Launch",
    description: null,
    instructions: "",
    default_agent_id: null,
    default_agent_name: null,
    owner_user_id: "me",
    visibility: "private",
    backend: "state",
    runtime: null,
    chat_count: count,
    last_active_at: null,
    shared_groups: [],
    can_use: true,
    can_edit: false,
    created_at: null,
    updated_at: null,
  };
  await mount(<ProjectPage params={Promise.resolve({ id: "p-1" })} />);
  expect(await screen.findAllByRole("link", { name: "New chat" })).toHaveLength(1);
  const chatsTab = screen.getByRole("tab", { name: "Chats" });
  for (const trigger of screen.getAllByRole("tab")) {
    expect(trigger).toHaveClass("gap-2");
    expect(trigger.querySelector("svg")).toHaveClass("size-4", "shrink-0");
    expect(trigger.querySelector("svg")).not.toHaveClass("mr-1.5");
  }
  if (count > 0) expect(chatsTab.querySelector("span[aria-hidden]")).not.toHaveClass("ml-1.5");
  expect(chatsTab).toHaveAccessibleName("Chats");
  // No count over no chats: the tab's empty state says it once.
  if (count === 0) expect(chatsTab).not.toHaveAccessibleDescription();
  else expect(chatsTab).toHaveAccessibleDescription(`${count} chats`);
  act(() =>
    client.setQueryData<InfiniteData<ProjectChatList>>(qk.conversations.inProject("p-1"), {
      pages: [{ items: [], total: count + 1 }],
      pageParams: [0],
    }),
  );
  await waitFor(() =>
    expect(chatsTab).toHaveAccessibleDescription(`${count + 1} ${count === 0 ? "chat" : "chats"}`),
  );
  expect(chatsTab).toHaveAccessibleName("Chats");
  expect(chatsTab.querySelector("[aria-hidden] + .sr-only")).toHaveTextContent(String(count + 1));
  expect(screen.getByRole("tabpanel").querySelector("[hidden]")).toHaveAttribute("hidden");
  expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute(
    "href",
    "/chat?project=p-1",
  );
  expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute(
    "data-tour",
    "project-new-chat",
  );
});

describe("a project that is gone or private", () => {
  it("offers the way back to the project list instead of a bare error", async () => {
    projectError = new ApiError(404, "Project not found");
    await mount(<ProjectPage params={Promise.resolve({ id: "p-gone" })} />);
    expect(await screen.findByRole("link", { name: "All projects" })).toHaveAttribute(
      "href",
      expect.stringMatching(/\/projects$/),
    );
    expect(screen.queryByText("Something went wrong")).not.toBeInTheDocument();
  });
});
