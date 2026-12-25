import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api-client";
import type { EditionFile } from "@/types/editions";
import {
  addedFile,
  addFiles,
  canMove,
  currentFiles,
  draftChange,
  draftGroups,
  fetchEditions,
  givenLabel,
  moveFile,
  previewedDraft,
  previewGrouping,
  putBack,
  relabelFile,
  relateFiles,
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
    is_duplicate: false,
    added_at: "2026-12-01T10:00:00Z",
    chunk_count: 3,
    indexed: true,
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
  it("lists the newest version first and sends the places the server answered", () => {
    expect(draft().groups.map((group) => group.key)).toEqual(["g", "m"]);
    expect(draft().groups[0]?.files.map((each) => each.document_id)).toEqual(["b", "b2", "a"]);
    expect(order(draft())).toEqual([
      ["b", 2],
      ["b2", 2],
      ["a", 1],
    ]);
    expect(draftGroups([{ id: null, name: "Empty", files: [] }])[0]?.key).toBe("Empty");
  });

  it("moves a file a version up or down, where it stands alone, and not past the ends", () => {
    expect(order(moveFile(draft(), "g", "b2", -1))).toEqual([
      ["b2", 3],
      ["b", 2],
      ["a", 1],
    ]);
    // What shared a version with it keeps it, rather than joining the one above.
    expect(order(moveFile(draft(), "g", "b", 1))).toEqual([
      ["b2", 3],
      ["b", 2],
      ["a", 1],
    ]);
    expect(order(moveFile(draft(), "g", "a", -1))).toEqual([
      ["a", 2],
      ["b", 1],
      ["b2", 1],
    ]);
    expect(moveFile(draft(), "g", "a", 1)).toEqual(draft());
    expect(moveFile(draft(), "g", "missing", 1)).toEqual(draft());
  });

  it("makes files duplicates or the same version of the first, and their own again", () => {
    const twin = relateFiles(draft(), "g", ["b", "a"], "duplicate");
    expect(order(twin)).toEqual([
      ["b", 1],
      ["b2", 1],
      ["a", 1],
    ]);
    const sent = (from: GroupingDraft) =>
      draftChange(from).groups[0]?.files.map((each) => each.is_duplicate);
    expect(sent(twin)).toEqual([false, false, true]);
    expect(sent(relateFiles(twin, "g", ["b", "a"], "same"))).toEqual([false, false, false]);
    const own = relateFiles(twin, "g", ["a"], "own");
    expect(order(own)?.at(-1)).toEqual(["a", 1]);
    expect(sent(own)).toEqual([false, false, false]);
    expect(relateFiles(draft(), "g", ["a"], "own")).toEqual(draft());
    expect(relateFiles(draft(), "g", ["missing"], "own")).toEqual(draft());
    expect(relateFiles(draft(), "g", [], "duplicate")).toEqual(draft());
  });

  it("leaves the other versions alone when files are related, and moves no file it has not", () => {
    const files = [file("a", 1), file("b", 2), file("c", 3)];
    const three = { groups: draftGroups([{ id: "g", name: "x", files }]), takenOut: [] };
    expect(order(relateFiles(three, "g", ["c", "a"], "duplicate"))).toEqual([
      ["c", 2],
      ["a", 2],
      ["b", 1],
    ]);
    expect(canMove(files.map(addedFile), "missing", 1)).toBe(false);
  });

  it("knows at once which files a search will read", () => {
    const read = (files: EditionFile[]) => [
      ...currentFiles(draftGroups([{ id: "g", name: "x", files }])[0]?.files ?? []),
    ];
    expect(read([file("a", 1), file("b", 2), file("b2", 2)])).toEqual(["b", "b2"]);
    expect(read([file("a", 1), { ...file("b", 2), indexed: false }])).toEqual(["a"]);
    expect(read([{ ...file("a", 1), indexed: false }])).toEqual([]);
    expect(read([file("b", 2), { ...file("c", 2), is_duplicate: true }])).toEqual(["b"]);
    const again = { ...file("c", 2), filename: "b.pdf", added_at: "2026-12-02T10:00:00Z" };
    expect(read([file("b", 2), again])).toEqual(["c"]);
    // A duplicate is read where nothing else of its version can be.
    expect(
      read([
        { ...file("b", 2), indexed: false },
        { ...file("c", 2), is_duplicate: true },
      ]),
    ).toEqual(["c"]);
  });

  it("names a document and labels a file, and leaves the others", () => {
    const changed = draftChange(relabelFile(renameGroup(draft(), "g", "Rules"), "g", "a", "2024"));
    expect(changed.groups.map((group) => group.name)).toEqual(["Rules", "Menu"]);
    expect(changed.groups[0]?.files.map((each) => each.label)).toEqual(["B", "B2", "2024"]);
  });

  it("leaves a label blank that somebody has just emptied", () => {
    const emptied = relabelFile(draft(), "g", "a", "");
    const answered = previewedDraft(emptied, [
      { id: "g", name: "House rules", files: [file("a", 1), file("b", 2)] },
    ]);
    expect(answered.groups[0]?.files.map((each) => each.label)).toEqual(["B", ""]);
  });

  it("keeps a file taken out as a decision and puts it back where it stood", () => {
    const out = takeOut(draft(), "g", "a");
    expect(draftChange(out).not_editions).toEqual(["a"]);
    expect(order(out)).toEqual([
      ["b", 1],
      ["b2", 1],
    ]);
    const back = putBack(out, "a");
    expect(draftChange(back).not_editions).toEqual([]);
    expect(order(back)).toEqual(order(draft()));
    expect(takeOut(draft(), "g", "missing")).toEqual(draft());
    expect(takeOut(draft(), "missing", "a")).toEqual(draft());
    expect(putBack(draft(), "a")).toEqual(draft());
  });

  it("does not keep a file out that is added again", () => {
    const again = addFiles(takeOut(draft(), "g", "a"), "g", [addedFile(file("a", 1))]);
    expect(again.takenOut).toEqual([]);
    expect(draftChange(again).not_editions).toEqual([]);
    expect(order(again)?.[0]).toEqual(["a", 2]);
  });

  it("forgets a file that was only added here, and adds none twice", () => {
    const more = addFiles(draft(), "g", [added, addedFile(file("a", 1))]);
    expect(order(more)?.[0]).toEqual(["n", 3]);
    expect(more.groups[0]?.files).toHaveLength(4);
    expect(draftChange(more).groups[0]?.files[0]?.label).toBe("");
    expect(takeOut(more, "g", "n")).toEqual(draft());
    const again = draftGroups([{ id: "g", name: "x", files: [file("n", 1)] }], new Set(["n"]));
    expect(again[0]?.files[0]?.added).toBe(true);
  });

  it("leaves out a document with no file left, and sends patterns only when they are changed", () => {
    const change = draftChange(takeOut(draft(), "m", "m"));
    expect(change.groups.map((group) => group.name)).toEqual(["House rules"]);
    expect("patterns" in change).toBe(false);
    expect(draftChange(draft(), []).patterns).toEqual([]);
  });

  it("tells a label somebody gave from the file's own name", () => {
    expect(givenLabel("C", "Rules C.pdf")).toBe("C");
    expect(givenLabel("Rules C", "Rules C.pdf")).toBeNull();
    expect(givenLabel("", "Rules C.pdf")).toBeNull();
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
      preview_token: "signed",
    });
  });
});
