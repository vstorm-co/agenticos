import { describe, expect, it } from "vitest";

import { candidateKey, type SourceCandidate } from "./bindings";
import { buildSourceTree, filterSourceTree, type SourceRow } from "./source-tree";

function candidate(
  nodeId: string,
  fieldPath: string[] = [],
  patch: Partial<SourceCandidate> = {},
): SourceCandidate {
  return {
    key: candidateKey(nodeId, patch.port ?? "out", fieldPath),
    nodeId,
    port: "out",
    fieldPath,
    nodeLabel: nodeId,
    portLabel: "Output",
    typeToken: "string",
    dynamic: false,
    ...patch,
  };
}

const NAMES = new Map([
  ["a", "Fetch lead"],
  ["b", "Ask the agent"],
]);

function ids(rows: readonly SourceRow[]): string[] {
  return rows.flatMap((row) => [row.id, ...ids(row.children)]);
}

describe("buildSourceTree", () => {
  it("makes a step of each node, with the whole output first and its fields under it", () => {
    const tree = buildSourceTree(
      [
        candidate("a"),
        candidate("a", ["payload"]),
        candidate("a", ["payload", "email"]),
        candidate("a", ["status"]),
      ],
      NAMES,
    );
    expect(tree).toHaveLength(1);
    const [step] = tree;
    expect(step).toMatchObject({ kind: "step", label: "Fetch lead", candidate: null });
    expect(step!.children.map((row) => [row.kind, row.label])).toEqual([
      ["whole", ""],
      ["field", "payload"],
      ["field", "status"],
    ]);
    expect(step!.children[1]!.children.map((row) => [row.kind, row.label, row.path])).toEqual([
      ["field", "email", "payload.email"],
    ]);
  });

  it("adds a level for the port only when a step has several", () => {
    const tree = buildSourceTree(
      [
        candidate("a", [], { port: "yes", portLabel: "Yes" }),
        candidate("a", ["n"], { port: "yes", portLabel: "Yes" }),
        candidate("a", [], { port: "no", portLabel: "No" }),
      ],
      NAMES,
    );
    expect(tree[0]!.children.map((row) => [row.kind, row.label])).toEqual([
      ["port", "Yes"],
      ["port", "No"],
    ]);
    expect(tree[0]!.children[0]!.children.map((row) => row.kind)).toEqual(["whole", "field"]);
  });

  it("keeps a row that is not a candidate, under which one is, as a group nobody can pick", () => {
    const tree = buildSourceTree([candidate("a", ["address", "city"])], NAMES);
    const group = tree[0]!.children[0]!;
    expect(group).toMatchObject({ kind: "group", label: "address", candidate: null });
    expect(group.children[0]).toMatchObject({ kind: "field", candidate: expect.anything() });
  });

  it("makes a group a field once its own candidate comes after one below it", () => {
    const parent = candidate("a", ["address"], { typeToken: "object" });
    const tree = buildSourceTree([candidate("a", ["address", "city"]), parent], NAMES);
    expect(tree[0]!.children).toHaveLength(1);
    expect(tree[0]!.children[0]).toMatchObject({ kind: "field", candidate: parent });
  });

  it("names a step the graph has no name for from its candidate, and keeps graph order", () => {
    const tree = buildSourceTree(
      [candidate("z", [], { nodeLabel: "Z step" }), candidate("a")],
      NAMES,
    );
    expect(tree.map((row) => row.label)).toEqual(["Z step", "Fetch lead"]);
  });

  it("is empty for no candidates", () => {
    expect(buildSourceTree([], NAMES)).toEqual([]);
  });
});

describe("filterSourceTree", () => {
  const tree = buildSourceTree(
    [
      candidate("a"),
      candidate("a", ["payload"]),
      candidate("a", ["payload", "email"]),
      candidate("a", ["status"]),
      candidate("b"),
      candidate("b", ["answer"]),
    ],
    NAMES,
  );

  it("keeps everything for an empty filter, and opens nothing of its own", () => {
    const result = filterSourceTree(tree, "  ");
    expect(ids(result.rows)).toEqual(ids(tree));
    expect(result.open.size).toBe(0);
  });

  it("keeps a nested match with the rows above it, opened, and drops its siblings", () => {
    const result = filterSourceTree(tree, "email");
    const shown = ids(result.rows);
    expect(shown).toContain("a/out/payload/email");
    expect(shown).not.toContain("a/out/status");
    expect(shown).not.toContain("b");
    expect([...result.open].sort()).toEqual(["a", "a/out/payload"].sort());
  });

  it("matches a path written with its dots, and ignores case", () => {
    expect(ids(filterSourceTree(tree, "PAYLOAD.EM").rows)).toContain("a/out/payload/email");
  });

  it("shows everything under a step whose name matches", () => {
    const result = filterSourceTree(tree, "fetch");
    expect(ids(result.rows)).toEqual(ids([tree[0]!]));
    expect(result.open.has("a")).toBe(true);
  });

  it("has no rows when nothing matches", () => {
    expect(filterSourceTree(tree, "zzz").rows).toEqual([]);
  });
});
