import type { ReactNode } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PageMenuEntries } from "@/components/dashboard/page-menu";
import type { Skill } from "@/types/providers";
import { SkillPageHeader, type Merges } from "./skill-page-header";

const state = vi.hoisted(() => ({
  runsView: true,
  menu: undefined as PageMenuEntries | undefined,
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.runsView, isLoading: false }),
}));
vi.mock("@/components/dashboard/page-header", async () => {
  const { PageMenuDropdown, presentEntries } = await import("@/components/dashboard/page-menu");
  return {
    PageHeader: ({
      actions,
      secondaryActions,
      menu,
    }: {
      actions: ReactNode;
      secondaryActions?: ReactNode;
      menu?: PageMenuEntries;
    }) => {
      state.menu = menu;
      const entries = presentEntries(menu);
      return (
        <div>
          {secondaryActions}
          {actions}
          {entries.length > 0 && <PageMenuDropdown entries={entries} />}
        </div>
      );
    },
  };
});

const SKILL = { id: "k1", name: "refunds", version: 7, can_edit: true } as Skill;
const MERGES = {
  fork: "returns",
  catchUp: "/skills/k1/improve/new?fork=f1&merge=catch_up",
  toMain: "/skills/k1/improve/new?fork=f1&merge=to_main",
};

function mount(skill: Skill = SKILL, merges: Merges | null = MERGES) {
  render(
    <SkillPageHeader
      skill={skill}
      line="returns"
      improveHref="/skills/k1/improve/new?fork=f1"
      merges={merges}
      onEdit={vi.fn()}
      onFork={null}
    />,
  );
}

/** Open a fork's More menu, where its rare actions wait. */
async function more() {
  await userEvent.click(screen.getByRole("button", { name: "More actions" }));
}

beforeEach(() => {
  state.runsView = true;
});

describe("SkillPageHeader", () => {
  it("lets a dialog reader open the skill's full page without improvement controls", () => {
    render(
      <SkillPageHeader
        skill={{ ...SKILL, can_edit: false }}
        inDialog
        fullViewHref="/skills/k1"
        line={null}
        improveHref="/skills/k1/improve/new"
        onEdit={vi.fn()}
        onFork={null}
      />,
    );
    expect(screen.getByRole("link", { name: "Open full view" })).toHaveAttribute(
      "href",
      "/skills/k1",
    );
    expect(screen.queryByRole("link", { name: /Improve/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
  });

  it("offers catching the fork shown up on the bar, and moving it to main under More", async () => {
    mount();

    expect(screen.getByRole("link", { name: "Catch “returns” up with main" })).toHaveAttribute(
      "href",
      MERGES.catchUp,
    );
    expect(screen.queryByRole("link", { name: "Move “returns” to main" })).toBeNull();
    await more();
    expect(screen.getByRole("menuitem", { name: "Move “returns” to main" })).toHaveAttribute(
      "href",
      MERGES.toMain,
    );
  });

  it("offers only what the fork has to merge, and nothing to a reader", async () => {
    mount(SKILL, { ...MERGES, catchUp: null });
    expect(screen.queryByRole("link", { name: /up with main/ })).not.toBeInTheDocument();
    await more();
    expect(screen.getByRole("menuitem", { name: "Move “returns” to main" })).toBeVisible();

    cleanup();
    mount({ ...SKILL, can_edit: false });
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
  });

  it("holds both merges of a fork with nothing of its own, and says why", async () => {
    mount(SKILL, { fork: "returns", catchUp: null, toMain: null, empty: true });
    const button = screen.getByRole("button", { name: "Catch “returns” up with main" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleDescription(
      "Make a change in the fork first; there's nothing to merge yet.",
    );
    await more();
    const toMain = screen.getByRole("menuitem", { name: "Move “returns” to main" });
    expect(toMain).toHaveAttribute("aria-disabled", "true");
    expect(toMain).toHaveAttribute(
      "title",
      "Make a change in the fork first; there's nothing to merge yet.",
    );
    expect(screen.queryByRole("link", { name: /main/ })).not.toBeInTheDocument();
  });

  it("does nothing when the held move to main is selected anyway", () => {
    const onEdit = vi.fn();
    const onDelete = vi.fn();
    render(
      <SkillPageHeader
        skill={SKILL}
        line="returns"
        improveHref="/skills/k1/improve/new?fork=f1"
        merges={{ fork: "returns", catchUp: null, toMain: null, empty: true }}
        onEdit={onEdit}
        onFork={null}
        onDelete={onDelete}
      />,
    );
    const held = (state.menu ?? []).find(
      (entry) => entry && entry.kind === "item" && entry.disabled === true,
    );
    if (!held || held.kind !== "item") throw new Error("no held entry in the menu");
    expect(held.label).toBe("Move “returns” to main");
    expect(held.onSelect()).toBeUndefined();
    expect(onEdit).not.toHaveBeenCalled();
    expect(onDelete).not.toHaveBeenCalled();
  });

  it("offers returning a fork with nothing of its own to main", async () => {
    const open = vi.fn();
    render(
      <SkillPageHeader
        skill={SKILL}
        line="returns"
        improveHref="/skills/k1/improve/new?fork=f1"
        onReturn={{ fork: "returns", open }}
        onEdit={vi.fn()}
        onFork={null}
      />,
    );

    await more();
    await userEvent.click(screen.getByRole("menuitem", { name: "Return “returns” to main" }));
    expect(open).toHaveBeenCalledOnce();
  });

  it("offers returning an empty fork to a reader who may not read runs", async () => {
    state.runsView = false;
    render(
      <SkillPageHeader
        skill={SKILL}
        line="returns"
        improveHref="/skills/k1/improve/new?fork=f1"
        merges={{ fork: "returns", catchUp: null, toMain: null, empty: true }}
        onReturn={{ fork: "returns", open: vi.fn() }}
        onEdit={vi.fn()}
        onFork={null}
      />,
    );

    await more();
    expect(screen.getByRole("menuitem", { name: "Return “returns” to main" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Move “returns” to main" })).toBeNull();
  });

  it("offers deleting the skill under More to an editor", async () => {
    const onDelete = vi.fn();
    render(
      <SkillPageHeader
        skill={SKILL}
        line={null}
        improveHref="/skills/k1/improve/new"
        onEdit={vi.fn()}
        onFork={null}
        onDelete={onDelete}
      />,
    );
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    await more();
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalled();
  });

  it("offers archiving a skill in use, and restoring an archived one", async () => {
    const onArchive = vi.fn();
    const onRestore = vi.fn();
    const { unmount } = render(
      <SkillPageHeader
        skill={SKILL}
        line={null}
        improveHref="/skills/k1/improve/new"
        onEdit={vi.fn()}
        onFork={null}
        onArchive={onArchive}
      />,
    );
    expect(screen.queryByRole("button", { name: "Archive" })).toBeNull();
    await more();
    await userEvent.click(screen.getByRole("menuitem", { name: "Archive" }));
    unmount();
    render(
      <SkillPageHeader
        skill={{ ...SKILL, archived_at: "2026-12-01T00:00:00Z" }}
        line={null}
        improveHref="/skills/k1/improve/new"
        onEdit={vi.fn()}
        onFork={null}
        onRestore={onRestore}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));

    expect(onArchive).toHaveBeenCalled();
    expect(onRestore).toHaveBeenCalled();
  });

  it("keeps a fork's new fork and delete under More", async () => {
    const onDelete = vi.fn();
    const onFork = vi.fn();
    render(
      <SkillPageHeader
        skill={SKILL}
        line="returns"
        improveHref="/skills/k1/improve/new?fork=f1"
        onEdit={vi.fn()}
        onFork={onFork}
        onDelete={onDelete}
      />,
    );
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New fork" })).toBeNull();

    await more();
    await userEvent.click(screen.getByRole("menuitem", { name: "New fork" }));
    expect(onFork).toHaveBeenCalled();
    await more();
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalled();
  });
});
