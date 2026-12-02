import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { AgentSpec } from "@/types/agents";
import { ArchivedBindingsNote, ArchivedReferences, archivedBindings } from "./archived-references";

const state = vi.hoisted(() => ({ canRestore: true, restore: vi.fn(), pending: false }));
vi.mock("@/hooks/use-kb-archive", () => ({
  useKBCanRestore: () => state.canRestore,
  useKBArchive: () => ({ restore: { mutate: state.restore, isPending: state.pending } }),
}));

const live = { id: "kb-live", name: "Handbook", archived_at: null };
const old = { id: "kb-old", name: "Old policies", archived_at: "2026-11-30T00:00:00Z" };
const spec = { collection_ids: ["kb-old", "kb-live", "kb-gone"] } as AgentSpec;

beforeEach(() => {
  state.canRestore = true;
  state.restore.mockReset();
});

it("finds the bound bases that are archived, and only those", () => {
  expect(archivedBindings(spec, [live, old])).toEqual([old]);
  expect(archivedBindings({ collection_ids: ["kb-live"] }, [live, old])).toEqual([]);
});

it("says nothing when no bound base is archived", () => {
  const { container } = render(
    <ArchivedReferences
      spec={{ collection_ids: ["kb-live"] } as AgentSpec}
      collections={[live, old]}
      onUnbind={vi.fn()}
      canUnbind
    />,
  );
  expect(container).toBeEmptyDOMElement();
});

it("restores the base or takes it out of the draft", async () => {
  const onUnbind = vi.fn();
  render(
    <ArchivedReferences spec={spec} collections={[live, old]} onUnbind={onUnbind} canUnbind />,
  );

  expect(
    screen.getByText("Knowledge base »Old policies« is archived — the agent doesn't use it"),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Restore" }));
  await userEvent.click(screen.getByRole("button", { name: "Unbind" }));

  expect(state.restore).toHaveBeenCalledWith("kb-old");
  expect(onUnbind).toHaveBeenCalledWith({ collection_ids: ["kb-live", "kb-gone"] });
});

it("offers neither action to someone who may do neither", () => {
  state.canRestore = false;
  render(
    <ArchivedReferences spec={spec} collections={[old]} onUnbind={vi.fn()} canUnbind={false} />,
  );
  expect(screen.queryByRole("button")).toBeNull();
});

it("tells the publisher which archived bases stay bound", () => {
  const { container, rerender } = render(
    <ArchivedBindingsNote spec={{ collection_ids: ["kb-live"] }} collections={[live, old]} />,
  );
  expect(container).toBeEmptyDOMElement();

  rerender(<ArchivedBindingsNote spec={spec} collections={[live, old]} />);

  expect(
    screen.getByText(
      "The archived knowledge base Old policies stays bound, and the agent will not search it.",
    ),
  ).toBeVisible();
});
