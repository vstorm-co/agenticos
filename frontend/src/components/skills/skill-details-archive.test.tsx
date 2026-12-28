import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { Skill } from "@/types/providers";
import { SkillDetails } from "./skill-details";

const state = vi.hoisted(() => ({
  skill: null as Skill | null,
  restore: vi.fn(),
}));
vi.mock("@/hooks/use-console-router", () => ({ useConsoleRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks", () => ({
  useSkill: () => ({ skill: state.skill, error: null, refetch: vi.fn(), remove: {} }),
}));
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => false }) }));
vi.mock("@/hooks/use-skill-archive", () => ({
  useSkillArchive: () => ({ restore: { mutate: state.restore } }),
}));
vi.mock("@/hooks/use-url-state", () => ({ useUrlState: () => [null, vi.fn()] }));
vi.mock("@/hooks/use-skill-versions", () => ({
  useSkillForks: () => ({ forks: [], isLoading: false, error: null, refetch: vi.fn() }),
  useSkillVersions: () => ({ versions: [], isLoading: false, error: null, refetch: vi.fn() }),
  useSkillAgents: () => ({ agents: { items: [] }, error: null }),
}));
vi.mock("@/components/skills/archive-skill-dialog", () => ({
  ArchiveSkillDialog: ({ open }: { open: boolean }) => (open ? <p>archive-dialog-open</p> : null),
}));
vi.mock("@/components/skills/skill-agents", () => ({ SkillAgents: () => null }));
vi.mock("@/components/skills/skill-test-questions", () => ({ SkillTestQuestions: () => null }));
vi.mock("@/components/skills/skill-content", () => ({ SkillContent: () => null }));
vi.mock("@/components/skills/skill-history", () => ({ SkillHistory: () => null }));
vi.mock("@/components/skills/skill-checks", () => ({ SkillChecks: () => null }));
vi.mock("@/components/skills/archived-forks", () => ({ ArchivedForks: () => null }));
vi.mock("@/components/skills/skill-github-panel", () => ({
  SkillGitHubPanel: ({ canEdit }: { canEdit: boolean }) => (
    <p>{canEdit ? "github-editable" : "github-read-only"}</p>
  ),
}));
vi.mock("@/components/skills/skills-review", () => ({
  SkillReview: ({ onArchive, onDelete }: { onArchive: () => void; onDelete: () => void }) => (
    <>
      <button onClick={onArchive}>review-archive</button>
      <button onClick={onDelete}>review-delete</button>
    </>
  ),
}));

const SKILL = {
  id: "s1",
  name: "tone",
  description: "How to write",
  content: "x",
  category: null,
  version: 2,
  latest_version_id: "v2",
  can_edit: true,
  visibility: "org",
  owner_user_id: null,
} as Skill;

beforeEach(() => {
  state.restore.mockReset();
});

it("asks before archiving a skill in use", async () => {
  state.skill = { ...SKILL, archived_at: null };
  render(<SkillDetails id="s1" />);

  expect(screen.queryByText("This skill is archived")).toBeNull();
  expect(screen.queryByRole("button", { name: "Archive" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));

  expect(screen.getByText("archive-dialog-open")).toBeVisible();
});

it("says an archived skill is read-only and restores it", async () => {
  state.skill = { ...SKILL, archived_at: "2026-12-01T00:00:00Z" };
  render(<SkillDetails id="s1" />);

  expect(screen.getByText("This skill is archived")).toBeVisible();
  expect(screen.queryByRole("button", { name: "New fork" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
  expect(screen.queryByRole("menuitem", { name: "Archive" })).toBeNull();
  await userEvent.keyboard("{Escape}");
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));

  expect(state.restore).toHaveBeenCalledWith("s1");
});

it("offers nothing to do with GitHub on an archived skill", () => {
  const github = {
    repository: "octo/skills",
    update_available: true,
    problem: null,
    auto_publish_paused: false,
  };
  state.skill = { ...SKILL, github, archived_at: null };
  const { rerender } = render(<SkillDetails id="s1" />);
  expect(screen.getByText("github-editable")).toBeVisible();

  state.skill = { ...SKILL, github, archived_at: "2026-12-01T00:00:00Z" };
  rerender(<SkillDetails id="s1" />);
  expect(screen.getByText("github-read-only")).toBeVisible();
});

it("archives or deletes from the Usage card's Review menu through the page's own dialogs", async () => {
  state.skill = { ...SKILL, archived_at: null };
  render(<SkillDetails id="s1" />);

  await userEvent.click(screen.getByRole("button", { name: "review-archive" }));
  expect(screen.getByText("archive-dialog-open")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "review-delete" }));
  expect(await screen.findByRole("dialog")).toBeVisible();
});
