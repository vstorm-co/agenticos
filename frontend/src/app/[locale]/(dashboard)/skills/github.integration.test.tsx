import { Suspense, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import type { ResourceUsage } from "@/lib/housekeeping-api";
import type {
  GitHubFileDiff,
  GitHubSkillsPreview,
  SkillGitHub,
  SkillGitHubStatus,
} from "@/types/skill-github";
import SkillPage from "./[id]/page";
import SkillsPage from "./page";

/**
 * Skills from a public GitHub repository, on the pages people use them on.
 *
 * Finding and importing them on the list; and on a skill's own page what it follows, the
 * update waiting with its diffs, approving exactly that commit, what is locked while it
 * is linked, and unlinking it. The API is a small in-memory one.
 */

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));
const scope = vi.hoisted(() => ({
  permissions: true,
  tenant: "org-a",
  show: null as string | null,
  phone: false,
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => scope.permissions, isLoading: false }),
}));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => scope.phone }));
vi.mock("@/hooks/use-organizations", async (original) => ({
  ...(await original<typeof import("@/hooks/use-organizations")>()),
  useOrganizationList: () => ({ data: [] }),
  useTenantId: () => scope.tenant,
  useTenantGuard: () => (start: string) => scope.tenant === start,
}));
vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(scope.show === null ? {} : { show: scope.show }),
  usePathname: () => "/skills",
}));
vi.mock("@/components/agents/add-to-agent", () => ({ AddToAgent: () => null }));
vi.mock("@/components/skills/proposed-changes", () => ({ ProposedChanges: () => null }));
vi.mock("@/components/skills/skill-detail-dialog", () => ({ SkillDetailDialog: () => null }));

const PUBLISHED = "a".repeat(40);
const WAITING = "b".repeat(40);
const NEWER = "c".repeat(40);

const FOUND: GitHubSkillsPreview = {
  repository: "octo/skills",
  branch: "main",
  commit_sha: PUBLISHED,
  total: 4,
  skills: [
    {
      path: "",
      name: "whole",
      description: "The repository itself.",
      files: [{ name: "SKILL.md", size_bytes: 40 }],
      problem: null,
    },
    {
      path: "review",
      name: "review",
      description: "Reviews code.",
      files: [
        { name: "SKILL.md", size_bytes: 40 },
        { name: "scripts/run.sh", size_bytes: 20 },
      ],
      problem: null,
    },
    { path: "mine", name: "mine", description: "Taken.", files: [], problem: "name_taken" },
    { path: "broken", name: null, description: null, files: [], problem: "invalid_skill" },
  ],
};

const LINKED: SkillGitHub = {
  repository: "octo/skills",
  branch: "main",
  path: "review",
  published_commit_sha: PUBLISHED,
  last_checked_at: "2026-12-22T08:00:00Z",
  problem: null,
  auto_publish: "off",
  can_enable_auto_publish: true,
  update: null,
};
const UPDATE: SkillGitHub["update"] = {
  commit_sha: WAITING,
  found_at: "2026-12-23T08:00:00Z",
  text_only: false,
  files: [
    { name: "SKILL.md", change: "changed", size_bytes: 20, previous_size_bytes: 10 },
    { name: "run.sh", change: "added", size_bytes: 30, previous_size_bytes: null },
    { name: "old/logo.png", change: "removed", size_bytes: null, previous_size_bytes: 50 },
    { name: "empty.md", change: "added", size_bytes: 0, previous_size_bytes: null },
    { name: "old.md", change: "removed", size_bytes: null, previous_size_bytes: 9 },
  ],
};
const DIFFS: Record<string, Partial<GitHubFileDiff>> = {
  "SKILL.md": { before: "Do it.", after: "Do it better." },
  "run.sh": { after: "echo hi" },
  "old/logo.png": { comparable: false },
  "empty.md": { after: "" },
  "old.md": { before: "Old rules" },
  " notes.md": { before: "", after: "spaced" },
  "notes.md": { before: "", after: "plain" },
};

const USAGE: ResourceUsage = {
  resource_type: "skill",
  resource_id: "s1",
  last_used_at: null,
  last_used_by_user_id: null,
  unused_since: null,
  as_of: null,
  keep: null,
  cost_30d_usd: null,
  fires_30d: null,
  read_days_60d: null,
  syncs_30d: null,
  dependants: [],
  hidden_dependants: 0,
};

/** What the server holds; each test sets it up and the page changes it. */
const server = {
  github: null as SkillGitHub | null,
  canEdit: true,
  refuse: null as ApiError | null,
};

function status(): SkillGitHubStatus | null {
  return (
    server.github && {
      repository: server.github.repository,
      update_available: server.github.update !== null,
      problem: server.github.problem,
      auto_publish_paused: server.github.auto_publish === "paused",
    }
  );
}

function gone(): ApiError {
  return new ApiError(404, "This skill does not follow a GitHub repository");
}

async function read(path: string): Promise<unknown> {
  const { pathname, searchParams } = new URL(path, "http://test");
  if (pathname === "/skills")
    return {
      items: [
        {
          id: "s1",
          name: "review",
          description: "Reviews code.",
          category: null,
          visibility: "private",
          file_count: 0,
          built_in: false,
          excerpt: "",
          github: status(),
        },
      ],
      total: 1,
      categories: [],
      suggested_categories: [],
    };
  if (pathname === "/skills/s1")
    return {
      id: "s1",
      name: "review",
      description: "Reviews code.",
      content: "Do it.",
      category: null,
      version: 2,
      latest_version_id: "m2",
      forks: 1,
      can_edit: server.canEdit,
      visibility: "private",
      owner_user_id: null,
      resources: [{ id: "r1", name: "notes.md", description: null, size_bytes: 3 }],
      github: status(),
    };
  if (pathname === "/skills/s1/github") {
    if (server.github === null) throw gone();
    return server.github;
  }
  if (pathname === "/skills/s1/github/update/file") {
    if (searchParams.get("commit_sha") !== server.github?.update?.commit_sha)
      throw new ApiError(409, "This update was replaced by a newer one.");
    const name = searchParams.get("name")!;
    return { name, comparable: true, before: null, after: null, ...DIFFS[name] };
  }
  if (pathname === "/skills/s1/forks")
    return {
      items: [
        {
          id: "f1",
          skill_id: "s1",
          name: "Ours",
          base: { id: "m1", number: 1 },
          started_from: { id: "m1", number: 1 },
          latest: { id: "f1v1", number: 1 },
          changes: 1,
          behind_main: 1,
          agents: 0,
          archive_candidate: false,
          archived_at: null,
          created_at: "2026-12-01T08:00:00Z",
        },
      ],
      total: 1,
    };
  if (pathname === "/skills/s1/agents")
    return { main_latest: { id: "m2", number: 2 }, items: [], hidden: 0 };
  if (pathname === "/skills/s1/versions")
    return {
      items: [2, 1].map((number) => ({
        id: `m${number}`,
        skill_id: "s1",
        fork_id: null,
        number,
        source: "github",
        origin: {
          repository: "octo/skills",
          branch: "main",
          path: "review",
          commit_sha: number === 2 ? PUBLISHED : NEWER,
        },
        previous: null,
        restored_from: null,
        proposal_id: null,
        created_by: { id: "u1", name: "Sam" },
        created_at: "2026-12-01T08:00:00Z",
        agents: 0,
      })),
      total: 2,
    };
  if (pathname === "/skills/s1/improvements") return [];
  if (pathname === "/housekeeping/resources/skill/s1/usage") return USAGE;
  if (pathname === "/skills/s1/usage")
    return { days: 30, since: "", loads: 0, agents: [], hidden_agents: 0, hidden_loads: 0 };
  return { items: [], total: 0, categories: [], suggested_categories: [] };
}

function refusing(answer: (body: unknown) => unknown) {
  return async (_path: string, body?: unknown) => {
    if (server.refuse) throw server.refuse;
    return answer(body);
  };
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

async function openSkill() {
  await act(async () => {
    render(
      <Suspense>
        <SkillPage params={Promise.resolve({ id: "s1" })} />
      </Suspense>,
      { wrapper },
    );
  });
  await screen.findByRole("tab", { name: "History" });
}

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/skills");
  Object.assign(scope, { permissions: true, tenant: "org-a", show: null, phone: false });
  Object.assign(server, { github: LINKED, canEdit: true, refuse: null });
  vi.mocked(apiClient.get).mockImplementation(read as typeof apiClient.get);
});

describe("importing from GitHub", () => {
  async function openImport() {
    render(<SkillsPage />, { wrapper });
    const [button] = await screen.findAllByRole("button", { name: "Import from GitHub" });
    await userEvent.click(button!);
    return screen.findByRole("dialog", { name: "Import from GitHub" });
  }

  async function find(dialog: HTMLElement, repository = "octo/skills", branch = "") {
    await userEvent.type(within(dialog).getByLabelText("Repository"), repository);
    if (branch) await userEvent.type(within(dialog).getByLabelText("Branch"), branch);
    await userEvent.click(within(dialog).getByRole("button", { name: "Find skills" }));
  }

  beforeEach(() => {
    vi.mocked(apiClient.post).mockImplementation(
      refusing((body) => {
        const paths = (body as { paths?: string[] }).paths;
        if (paths === undefined) return FOUND;
        return { skills: paths.map((path) => ({ id: `new-${path}`, name: path })) };
      }) as typeof apiClient.post,
    );
  });

  it("imports only what was chosen, at the commit that was shown", async () => {
    const dialog = await openImport();
    expect(within(dialog).getByRole("button", { name: "Import" })).toBeDisabled();
    await find(dialog, "https://github.com/octo/skills", "main");

    expect(await within(dialog).findByText("4 skills found")).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenLastCalledWith("/skills/github/preview", {
      repository: "https://github.com/octo/skills",
      branch: "main",
    });
    expect(within(dialog).getByRole("link", { name: "aaaaaaa" })).toHaveAttribute(
      "href",
      `https://github.com/octo/skills/tree/${PUBLISHED}`,
    );
    // Nothing is chosen for the person, and what cannot be imported says why.
    for (const box of within(dialog).getAllByRole("checkbox")) expect(box).not.toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "mine" })).toBeDisabled();
    expect(within(dialog).getByRole("checkbox", { name: "mine" })).toHaveAccessibleDescription(
      /already has a skill by this name/,
    );
    expect(within(dialog).getByRole("checkbox", { name: "broken" })).toBeDisabled();
    expect(within(dialog).getByText("scripts/run.sh")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Import" })).toBeDisabled();

    await userEvent.click(within(dialog).getByRole("checkbox", { name: "review" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "whole" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Import 2 skills" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(apiClient.post).toHaveBeenLastCalledWith("/skills/github/import", {
      repository: "octo/skills",
      branch: "main",
      commit_sha: PUBLISHED,
      paths: ["review", ""],
    });
  });

  it("tells two folders apart by a space, and imports the one that was chosen", async () => {
    const [, review] = FOUND.skills;
    const spaced = { ...review!, path: "review ", name: "other", files: [] };
    vi.mocked(apiClient.post).mockResolvedValueOnce({ ...FOUND, skills: [review, spaced] });
    const dialog = await openImport();
    await find(dialog);
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "other" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Import 1 skill" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(apiClient.post).toHaveBeenLastCalledWith(
      "/skills/github/import",
      expect.objectContaining({ paths: ["review "] }),
    );
  });

  it("opens the skill when it was one", async () => {
    const dialog = await openImport();
    await find(dialog);
    const review = await within(dialog).findByRole("checkbox", { name: "review" });
    await userEvent.click(review);
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "whole" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "whole" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Import 1 skill" }));

    await waitFor(() => expect(window.location.search).toContain("skill=new-review"));
  });

  it("names the input GitHub could not be read for, until it is changed", async () => {
    server.refuse = new ApiError(400, "Refused", {
      error: {
        code: "BAD_REQUEST",
        message: "Refused",
        details: { fields: [{ field: "repository", message: "No public repository there." }] },
      },
    });
    const dialog = await openImport();
    await find(dialog, "octo/nothing");

    expect(await within(dialog).findByText("No public repository there.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Repository")).toBeInvalid();
    await userEvent.type(within(dialog).getByLabelText("Repository"), "x");
    expect(within(dialog).queryByText("No public repository there.")).not.toBeInTheDocument();
  });

  it("keeps the choice when the import is refused, and forgets it with the address", async () => {
    const dialog = await openImport();
    await find(dialog);
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "review" }));
    server.refuse = new ApiError(409, "The branch has a newer commit.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Import 1 skill" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "The branch has a newer commit.",
    );
    expect(within(dialog).getByRole("checkbox", { name: "review" })).toBeChecked();
    await userEvent.type(within(dialog).getByLabelText("Branch"), "x");
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("names an unreadable skill at the root, and closes without importing", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      ...FOUND,
      total: 1,
      skills: [{ path: "", name: null, description: null, files: [], problem: "invalid_skill" }],
    });
    const dialog = await openImport();
    await find(dialog);

    expect(await within(dialog).findByRole("checkbox", { name: "Repository root" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledTimes(1);
  });

  it("says that a large repository is listed in part", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ ...FOUND, total: 900 });
    const dialog = await openImport();
    await find(dialog);

    expect(await within(dialog).findByText("900 skills found")).toBeInTheDocument();
    expect(within(dialog).getByText("Only the first 4 are listed.")).toBeInTheDocument();
  });

  it.each(["answer", "refusal", "import", "refresh"])(
    "shows nothing of another organization after a switch during the %s",
    async (moment) => {
      const dialog = await openImport();
      let settle!: () => void;
      const held = (value: unknown) =>
        new Promise<never>((resolve, reject) => {
          settle = () =>
            value instanceof Error ? reject(value) : (resolve as (value: unknown) => void)(value);
        });
      if (moment === "import" || moment === "refresh") {
        await find(dialog);
        await userEvent.click(await within(dialog).findByRole("checkbox", { name: "review" }));
        if (moment === "import")
          vi.mocked(apiClient.post).mockReturnValue(held({ skills: [{ id: "x", name: "x" }] }));
        else vi.mocked(apiClient.get).mockReturnValue(held({ items: [], total: 0 }));
        await userEvent.click(within(dialog).getByRole("button", { name: "Import 1 skill" }));
      } else {
        vi.mocked(apiClient.post).mockReturnValue(
          held(moment === "answer" ? FOUND : new ApiError(503, "GitHub is away")),
        );
        await find(dialog);
      }
      await waitFor(() => expect(settle).toBeDefined());
      scope.tenant = "org-b";
      await act(async () => settle());

      if (moment === "answer") expect(screen.queryByText("4 skills found")).toBeNull();
      expect(screen.queryByText("GitHub is away")).not.toBeInTheDocument();
      expect(window.location.search).not.toContain("skill=");
    },
  );

  it("is not offered to somebody who may not create skills", async () => {
    scope.permissions = false;
    render(<SkillsPage />, { wrapper });

    await screen.findByText("You cannot see this organization's skills");
    expect(screen.queryByRole("button", { name: "Import from GitHub" })).not.toBeInTheDocument();
  });
});

describe("the list", () => {
  it.each([
    [{}, "GitHub"],
    [{ update: UPDATE }, "Update to review"],
    [{ auto_publish: "paused", update: UPDATE }, "Automatic publishing paused"],
    [{ problem: "skill_missing", auto_publish: "paused" }, "GitHub check failed"],
  ] as [Partial<SkillGitHub>, string][])("says what waits: %o", async (state, said) => {
    server.github = { ...LINKED, ...state };
    render(<SkillsPage />, { wrapper });

    expect(await screen.findByText(said)).toHaveAttribute("title", "octo/skills");
  });

  it("says it on a phone too, and nothing of a skill written here", async () => {
    scope.phone = true;
    server.github = { ...LINKED, update: UPDATE };
    const { unmount } = render(<SkillsPage />, { wrapper });
    expect(await screen.findByText("Update to review")).toBeInTheDocument();
    unmount();

    server.github = null;
    render(<SkillsPage />, { wrapper });
    await screen.findByRole("link", { name: "review" });
    expect(screen.queryByText("GitHub")).not.toBeInTheDocument();
  });
});

describe("a skill that follows GitHub", () => {
  it("shows what it follows, and checks on demand", async () => {
    vi.mocked(apiClient.post).mockImplementation(
      refusing(() => {
        server.github = { ...LINKED, update: UPDATE };
        return server.github;
      }) as typeof apiClient.post,
    );
    await openSkill();

    expect(await screen.findByText("octo/skills")).toBeInTheDocument();
    expect(screen.getByText("No update is waiting.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "aaaaaaa" })).toHaveAttribute(
      "href",
      `https://github.com/octo/skills/tree/${PUBLISHED}/review`,
    );
    await userEvent.click(screen.getByRole("button", { name: "Check now" }));

    expect(await screen.findByText("An update waits for approval")).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/github/check");
  });

  it("shows each change and publishes exactly the commit that was read", async () => {
    server.github = { ...LINKED, update: UPDATE };
    vi.mocked(apiClient.post).mockImplementation(
      refusing(() => {
        server.github = { ...LINKED, published_commit_sha: WAITING };
        return server.github;
      }) as typeof apiClient.post,
    );
    await openSkill();
    const update = await screen.findByRole("region", { name: "An update waits for approval" });

    const file = (name: RegExp) => within(update).getByRole("button", { name });
    expect(file(/^SKILL\.md/)).toHaveAccessibleName(/changed · 10 B → 20 B/);
    expect(file(/^run\.sh/)).toHaveAccessibleName(/added · 30 B/);
    await userEvent.click(file(/^SKILL\.md/));
    expect(await within(update).findByText("better")).toBeInTheDocument();
    await userEvent.click(file(/^run\.sh/));
    expect(await within(update).findByText("echo hi")).toBeInTheDocument();
    await userEvent.click(file(/^empty\.md/));
    expect(await within(update).findByText("The file is empty.")).toBeInTheDocument();
    await userEvent.click(file(/^old\.md/));
    expect(await within(update).findByText("Old rules")).toBeInTheDocument();
    await userEvent.click(file(/^old\/logo\.png/));
    // A removed file is only to be seen in the commit published now.
    expect(await within(update).findByRole("link", { name: "Open it on GitHub" })).toHaveAttribute(
      "href",
      `https://github.com/octo/skills/blob/${PUBLISHED}/review/old/logo.png`,
    );
    await userEvent.click(within(update).getByRole("button", { name: "Approve and publish" }));

    expect(await screen.findByText("No update is waiting.")).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledWith("/skills/s1/github/publish", {
      commit_sha: WAITING,
    });
  });

  it("shows a name as it is, and compares that file", async () => {
    const files = [" notes.md", "notes.md"].map((name) => ({
      name,
      change: "changed" as const,
      size_bytes: 3,
      previous_size_bytes: 3,
    }));
    server.github = { ...LINKED, update: { ...UPDATE!, files } };
    await openSkill();
    const update = await screen.findByRole("region", { name: "An update waits for approval" });
    const [spaced, plain] = within(update).getAllByRole("button", { name: /notes\.md/ });

    // The space is drawn, or two files would look like one listed twice.
    expect(within(spaced!).getByText("notes.md")).toHaveClass("whitespace-pre-wrap");
    expect([spaced!.textContent, plain!.textContent]).toEqual([
      " notes.mdchanged · 3 B → 3 B",
      "notes.mdchanged · 3 B → 3 B",
    ]);
    await userEvent.click(spaced!);
    expect(await within(update).findByText("spaced")).toBeInTheDocument();
    await userEvent.click(plain!);
    expect(await within(update).findByText("plain")).toBeInTheDocument();
  });

  it("does not publish an update that was replaced, and shows the one that waits now", async () => {
    server.github = { ...LINKED, path: "", update: UPDATE };
    await openSkill();
    await screen.findByText("An update waits for approval");
    server.github = { ...LINKED, path: "", update: { ...UPDATE!, commit_sha: NEWER } };
    server.refuse = new ApiError(409, "This update was replaced by a newer one.");
    vi.mocked(apiClient.post).mockImplementation(refusing(() => null) as typeof apiClient.post);

    await userEvent.click(screen.getByRole("button", { name: /^SKILL\.md/ }));
    expect(await screen.findByText("This update was replaced by a newer one.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve and publish" }));

    expect(await screen.findByRole("link", { name: "ccccccc" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "bbbbbbb" })).not.toBeInTheDocument();
  });

  it("says why GitHub could not be read, and that the skill stays as it was", async () => {
    server.github = { ...LINKED, problem: "not_found" };
    await openSkill();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The repository is not there, or it is private.");
    expect(alert).toHaveTextContent("The published version stays as it is.");
    expect(screen.queryByText("No update is waiting.")).not.toBeInTheDocument();
  });

  it("offers to read it again when the status itself did not arrive", async () => {
    let away = true;
    vi.mocked(apiClient.get).mockImplementation((async (path: string) => {
      if (path === "/skills/s1/github" && away) throw new ApiError(500, "Away");
      return read(path);
    }) as typeof apiClient.get);
    await openSkill();
    const retry = await screen.findByRole("button", { name: "Retry" });
    away = false;
    await userEvent.click(retry);

    expect(await screen.findByText("No update is waiting.")).toBeInTheDocument();
  });

  it("cannot be edited, improved or restored here, while its fork can", async () => {
    await openSkill();
    await screen.findByText("octo/skills");

    expect(screen.queryByRole("link", { name: "Improve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "History" }));
    const origins = await screen.findAllByRole("link", { name: /^octo\/skills@/ });
    expect(origins[0]).toHaveAttribute(
      "href",
      `https://github.com/octo/skills/tree/${PUBLISHED}/review`,
    );
    expect(screen.queryByRole("button", { name: /^Restore/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    const editor = await screen.findByRole("dialog");
    expect(within(editor).getByRole("note")).toHaveTextContent(
      "follow octo/skills on GitHub, so they are read-only here",
    );
    expect(within(editor).getByLabelText("Description")).toHaveAttribute("readonly");
    expect(within(editor).queryByRole("button", { name: "New" })).not.toBeInTheDocument();
    // The shelf it is on is the organization's, and changing it makes no version.
    await userEvent.click(within(editor).getByLabelText("Category"));
    await userEvent.click(await screen.findByRole("option", { name: "New category…" }));
    await userEvent.type(within(editor).getByLabelText("Category"), "ours");
    expect(within(editor).queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(within(editor).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(apiClient.patch).toHaveBeenCalledWith("/skills/s1", { category: "ours" }),
    );
  });

  it("leaves a fork of it editable, without a way back into main", async () => {
    scope.show = "fork:f1";
    await openSkill();

    expect(await screen.findByRole("button", { name: /^Edit/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Improve/ })).toBeInTheDocument();
    expect(screen.queryByText("octo/skills")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(screen.getByRole("menuitem", { name: "New fork" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /to main/ })).not.toBeInTheDocument();
  });

  it("is editable here again once unlinked", async () => {
    vi.mocked(apiClient.delete).mockImplementation(
      refusing(() => {
        server.github = null;
      }) as typeof apiClient.delete,
    );
    await openSkill();
    server.refuse = new ApiError(500, "Not now");
    await userEvent.click(await screen.findByRole("button", { name: "Unlink" }));
    const confirm = () => screen.getByRole("dialog", { name: "Unlink from GitHub?" });
    await userEvent.click(within(confirm()).getByRole("button", { name: "Unlink" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByText("octo/skills")).toBeInTheDocument();

    server.refuse = null;
    await userEvent.click(screen.getByRole("button", { name: "Unlink" }));
    await userEvent.click(within(confirm()).getByRole("button", { name: "Unlink" }));

    expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.queryByText("octo/skills")).not.toBeInTheDocument();
    expect(apiClient.delete).toHaveBeenCalledWith("/skills/s1/github");
    expect(screen.getByRole("link", { name: "Improve" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(await screen.findByRole("button", { name: /^Restore/ })).toBeInTheDocument();
    // Where its versions came from stays known.
    expect(screen.getAllByRole("link", { name: /^octo\/skills@/ })).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const editor = await screen.findByRole("dialog");
    expect(within(editor).getByLabelText("Description")).not.toHaveAttribute("readonly");
    expect(within(editor).getByRole("button", { name: "New" })).toBeInTheDocument();
  });

  it("lets a reader see the update and decide nothing", async () => {
    server.canEdit = false;
    server.github = { ...LINKED, can_enable_auto_publish: false, update: UPDATE };
    await openSkill();

    expect(await screen.findByText("An update waits for approval")).toBeInTheDocument();
    for (const name of ["Approve and publish", "Check now", "Unlink"])
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });
});

describe("publishing by itself", () => {
  const name = "Publish text updates automatically";

  it("is turned on by whoever may, and says why an update waited all the same", async () => {
    vi.mocked(apiClient.put).mockImplementation(
      refusing((body) => {
        const { enabled } = body as { enabled: boolean };
        server.github = { ...LINKED, auto_publish: enabled ? "on" : "off", update: UPDATE };
        return server.github;
      }) as typeof apiClient.put,
    );
    await openSkill();
    await userEvent.click(await screen.findByRole("switch", { name }));

    expect(await screen.findByText(/It was not published automatically/)).toBeInTheDocument();
    expect(apiClient.put).toHaveBeenCalledWith("/skills/s1/github/auto-publish", { enabled: true });
    expect(screen.getByRole("switch", { name })).toBeChecked();
    await userEvent.click(screen.getByRole("switch", { name }));
    await waitFor(() => expect(screen.getByRole("switch", { name })).not.toBeChecked());
  });

  it("says that it paused, and only an owner or administrator starts it again", async () => {
    server.github = { ...LINKED, auto_publish: "paused", can_enable_auto_publish: false };
    await openSkill();

    const control = await screen.findByRole("switch", { name });
    expect(control).toBeDisabled();
    expect(control).toHaveAccessibleDescription(/may no longer publish the skill/);
  });

  it("can be stopped by anybody who may edit the skill", async () => {
    server.github = { ...LINKED, auto_publish: "on", can_enable_auto_publish: false };
    await openSkill();

    expect(await screen.findByRole("switch", { name })).toBeEnabled();
  });
});
