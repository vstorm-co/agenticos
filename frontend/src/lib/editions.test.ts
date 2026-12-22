import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { EditionFile } from "@/types/editions";
import {
  addedFile,
  addFiles,
  changeFile,
  draftChange,
  draftGroups,
  fetchEditions,
  moveFile,
  previewGrouping,
  putBack,
  renameGroup,
  saveGrouping,
  takeOut,
  type GroupingDraft,
} from "./editions";

vi.mock("@/lib/api-client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));

function file(id: string, position: number): EditionFile {
  return {
    document_id: id,
    filename: `${id}.pdf`,
    label: id.toUpperCase(),
    position,
    added_at: "2026-12-01T10:00:00Z",
    chunk_count: 3,
    decided_by: "person",
    searched_now: true,
    searched_after: true,
    notes: [],
  };
}

const added = addedFile({ ...file("n", 1), searched_now: true });

function draft(): GroupingDraft {
  const groups = [
    { id: "g", name: "House rules", files: [file("a", 1), file("b", 2), file("b2", 2)] },
    { id: null, name: "Menu", files: [file("m", 1)] },
  ];
  return { groups: draftGroups(groups), takenOut: [] };
}

const order = (from: GroupingDraft) =>
  draftChange(from).groups[0]?.files.map((each) => [each.document_id, each.position]);

beforeEach(() => vi.clearAllMocks());

describe("a grouping on screen", () => {
  it("sends the places the server answered, files at one place included", () => {
    expect(draft().groups.map((group) => group.key)).toEqual(["g", "m"]);
    expect(order(draft())).toEqual([
      ["a", 1],
      ["b", 2],
      ["b2", 2],
    ]);
    expect(draftGroups([{ id: null, name: "Empty", files: [] }])[0]?.key).toBe("Empty");
  });

  it("moves a file one place, where it stands alone, and not past the ends", () => {
    expect(order(moveFile(draft(), "g", "b2", -1))).toEqual([
      ["a", 1],
      ["b2", 2],
      ["b", 3],
    ]);
    expect(order(moveFile(draft(), "g", "a", 1))).toEqual([
      ["b", 1],
      ["a", 2],
      ["b2", 2],
    ]);
    expect(moveFile(draft(), "g", "a", -1)).toEqual(draft());
    expect(moveFile(draft(), "g", "missing", 1)).toEqual(draft());
  });

  it("puts two files at one place, but the first beside nothing", () => {
    expect(order(changeFile(draft(), "g", "b", { joined: true }))).toEqual([
      ["a", 1],
      ["b", 1],
      ["b2", 1],
    ]);
    expect(changeFile(draft(), "g", "a", { joined: true })).toEqual(draft());
  });

  it("names a document and labels a file, and leaves the others", () => {
    const changed = draftChange(
      changeFile(renameGroup(draft(), "g", "Rules"), "g", "a", { label: "2024" }),
    );
    expect(changed.groups.map((group) => group.name)).toEqual(["Rules", "Menu"]);
    expect(changed.groups[0]?.files.map((each) => each.label)).toEqual(["2024", "B", "B2"]);
  });

  it("keeps a file taken out as a decision until it is put back", () => {
    const out = takeOut(draft(), "g", "a");
    expect(draftChange(out).not_editions).toEqual(["a"]);
    expect(order(out)).toEqual([
      ["b", 1],
      ["b2", 1],
    ]);
    const back = putBack(out, "a");
    expect(draftChange(back).not_editions).toEqual([]);
    expect(order(back)?.at(-1)).toEqual(["a", 2]);
    expect(takeOut(draft(), "g", "missing")).toEqual(draft());
    expect(takeOut(draft(), "missing", "a")).toEqual(draft());
    expect(putBack(draft(), "a")).toEqual(draft());
  });

  it("forgets a file that was only added here, and adds none twice", () => {
    const more = addFiles(draft(), "g", [added, addedFile({ ...file("a", 1) })]);
    expect(order(more)?.at(-1)).toEqual(["n", 3]);
    expect(more.groups[0]?.files).toHaveLength(4);
    expect(draftChange(more).groups[0]?.files.at(-1)?.label).toBe("");
    expect(takeOut(more, "g", "n")).toEqual(draft());
    const again = draftGroups([{ id: "g", name: "x", files: [file("n", 1)] }], new Set(["n"]));
    expect(again[0]?.files[0]?.added).toBe(true);
  });

  it("leaves out a document with no file left, and sends a pattern only when there is one", () => {
    const change = draftChange(takeOut(draft(), "m", "m"));
    expect(change.groups.map((group) => group.name)).toEqual(["House rules"]);
    expect("pattern" in change).toBe(false);
    expect(draftChange(draft(), null).pattern).toBeNull();
  });
});

describe("the requests", () => {
  it("reads a page, without what was not asked", async () => {
    await fetchEditions("kb", {
      limit: 1,
      waiting_limit: 0,
      name_contains: "",
      group_id: undefined,
    });
    expect(apiClient.get).toHaveBeenCalledWith("/kb/kb/editions?limit=1&waiting_limit=0");
  });

  it("previews a change, and saves it with its token", async () => {
    const change = draftChange(draft());
    await previewGrouping("kb", change);
    expect(apiClient.post).toHaveBeenLastCalledWith("/kb/kb/editions/preview", change);
    await saveGrouping("kb", change, "signed");
    expect(apiClient.post).toHaveBeenLastCalledWith("/kb/kb/editions", {
      ...change,
      token: "signed",
    });
  });
});
