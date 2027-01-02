import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api-error";

import { VersionHistory } from "./version-history";
import type { AgentEnvironment, AgentSpec, AgentVersion } from "@/types/agents";

/**
 * The version timeline, the promote menu and the spec diff.
 *
 * Three rules live here and none of them is obvious from the UI:
 *
 * - Restore is offered for every version *except* the live one, because
 *   restoring the version you are already running is a publish that changes
 *   nothing.
 * - Promote offers only environments not already serving that version, so the
 *   row can never offer a no-op.
 * - The diff is over the spec's YAML, which is why a reworded tool description
 *   shows up at all - a field-by-field view would have omitted it.
 */

/** What `useAgentVersion` answers, keyed by the version id asked for. */
const specs = new Map<string, AgentSpec>();
const loading = { value: false };
/** What the list itself is served - it pages, so it fetches rather than
 *  being handed rows. `skip` is recorded so a test can assert the pager. */
const served: { versions: AgentVersion[]; total: number; asked: number[] } = {
  versions: [],
  total: 0,
  asked: [],
};

let directory = true;
const memberQueries: string[] = [];
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => directory }),
}));
vi.mock("@/stores", () => ({
  useOrgStore: (select: (state: { activeOrgId: string }) => string) =>
    select({ activeOrgId: "org-1" }),
}));

vi.mock("@/hooks", () => ({
  useAgentVersion: (_agentId: string | null, versionId: string | null) => ({
    version: versionId && specs.has(versionId) ? { spec: specs.get(versionId) } : undefined,
    isLoading: loading.value,
  }),
  useAgentVersions: (agentId: string | null, options?: { skip?: number; limit?: number }) => {
    // The paged list. The comparison picker is `useAllAgentVersions` below, which
    // walks every page rather than trusting one capped request - a picker offering
    // the newest fifty of sixty hides the version somebody is looking for.
    if (agentId === null) return { versions: [], total: 0, isLoading: false };
    served.asked.push(options?.skip ?? 0);
    const skip = options?.skip ?? 0;
    return {
      versions: served.versions.slice(skip, skip + 10),
      total: served.total,
      isLoading: loading.value,
    };
  },
  useAllAgentVersions: (agentId: string | null) =>
    agentId === null
      ? { versions: [], total: 0, isLoading: false }
      : { versions: served.versions, total: served.total, isLoading: false },
  VERSIONS_PAGE_SIZE: 10,
  useCapabilityCatalog: () => ({ capabilities: [{ id: "gmail", name: "Gmail" }] }),
  useModelProfiles: () => ({ profiles: [{ id: "m-1", label: "Opus" }] }),
  useMembers: (orgId: string) => {
    memberQueries.push(orgId);
    return { members: knownMembers };
  },
}));

/** Who the member list knows about, per test. Empty is the fallback path. */
let knownMembers: Array<{ user_id: string; email: string; full_name?: string | null }> = [];

function spec(overrides: Partial<AgentSpec> = {}): AgentSpec {
  return {
    name: "Support",
    instructions: "Be helpful.",
    model_settings: {},
    capabilities: [],
    collection_ids: [],
    skill_ids: [],
    context_ids: [],
    mcp_servers: [],
    ...overrides,
  };
}

function bound(id: string): AgentSpec["capabilities"][number] {
  return {
    id,
    config: {},
    approval: "default",
    tool_approval: {},
    tool_overrides: {},
    secret_id: null,
    enabled: true,
  };
}

function version(n: number, overrides: Partial<AgentVersion> = {}): AgentVersion {
  return {
    id: `v${n}-id`,
    version: n,
    note: `Change ${n}`,
    published_by_user_id: "u-1",
    published_by_email: "kacper@example.com",
    created_at: "2026-07-30T10:00:00Z",
    ...overrides,
  } as AgentVersion;
}

function environment(name: string, versionId: string, versionNumber: number): AgentEnvironment {
  return {
    id: `${name}-id`,
    name,
    version_id: versionId,
    version: versionNumber,
    is_default: name === "production",
    tracks_latest: false,
    behind_by: 0,
  } as AgentEnvironment;
}

/** The entries of the timeline itself, not the lines inside an open one. */
function entries(): HTMLElement[] {
  return [...screen.getAllByRole("list")[0]!.children].map((entry) => entry as HTMLElement);
}

/** The full comparison waits folded under the timeline. */
async function openComparison() {
  await userEvent.click(screen.getByRole("button", { name: "Compare versions" }));
}

/** One version's "…" menu. */
async function openMenu(n: number) {
  await userEvent.click(screen.getByRole("button", { name: `More actions for v${n}` }));
}

function mount({
  versions = [version(2), version(1)],
  total,
  ...props
}: Partial<Parameters<typeof VersionHistory>[0]> & {
  versions?: AgentVersion[];
  total?: number;
} = {}) {
  served.versions = versions;
  served.total = total ?? versions.length;
  const onRestore = vi.fn();
  const onPromote = vi.fn();
  render(
    <VersionHistory
      agentId="a-1"
      currentVersionId="v2-id"
      draftSpec={spec()}
      canRestore
      onRestore={onRestore}
      onPromote={onPromote}
      {...props}
    />,
  );
  return { onRestore, onPromote };
}

beforeEach(() => {
  directory = true;
  memberQueries.length = 0;
  served.versions = [];
  served.total = 0;
  served.asked = [];
  specs.clear();
  specs.set("v1-id", spec({ instructions: "Be terse." }));
  specs.set("v2-id", spec());
  loading.value = false;
  knownMembers = [];
});

describe("the version timeline", () => {
  it("says an agent was never published rather than showing an empty list", () => {
    mount({ versions: [] });

    expect(screen.getByText("Never published.")).toBeInTheDocument();
  });

  it("leads each row with the note, which is the why somebody wrote at publish", () => {
    mount();

    expect(screen.getByText("Change 2")).toBeInTheDocument();
    expect(screen.getByText("Change 1")).toBeInTheDocument();
  });

  it("says what changed in a version nobody wrote a note for", () => {
    specs.set("v2-id", spec({ capabilities: [bound("gmail")], budget: { monthly_usd: 20 } }));
    specs.set("v1-id", spec());
    mount({ versions: [version(2, { note: null }), version(1, { note: null })] });

    expect(screen.getByText("Can now use Gmail and 1 more change")).toBeInTheDocument();
    expect(screen.getByText("First version")).toBeInTheDocument();
  });

  it("names a version whose predecessor cannot be read by its number", () => {
    mount({ versions: [version(5, { note: null })] });

    expect(screen.getByText("Version 5")).toBeInTheDocument();
  });

  it("says a version published again without a change is the same", () => {
    specs.set("v1-id", spec());
    mount({ versions: [version(2, { note: null }), version(1)] });

    expect(screen.getByText(/Identical - nothing changed/)).toBeInTheDocument();
  });

  it("opens the newest version, and one other at a time", async () => {
    mount();
    const newest = screen.getByRole("button", { name: /Change 2/ });
    const first = screen.getByRole("button", { name: /Change 1/ });
    expect(newest).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Changed the instructions")).toBeInTheDocument();
    expect(screen.getByText("“Be helpful.”")).toBeInTheDocument();

    await userEvent.click(first);
    expect(newest).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("There is nothing before it to compare with.")).toBeInTheDocument();

    await userEvent.click(first);
    expect(first).toHaveAttribute("aria-expanded", "false");
  });

  it("leads with what waits in the draft, and opens it", async () => {
    mount({ draftSpec: spec({ model_profile_id: "m-1", skill_ids: ["s-1", "s-2"] }) });

    expect(entries()[0]).toHaveTextContent("2 changes not published yet");
    await userEvent.click(screen.getByRole("button", { name: "See changes" }));
    expect(screen.getByText("Moved to Opus")).toBeInTheDocument();
    expect(entries()[0]).toHaveTextContent(/Changed its skills\s*\+2/);

    await userEvent.click(screen.getByRole("button", { name: "See changes" }));
    expect(screen.getByRole("button", { name: "See changes" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("says nothing of a draft that is the newest version", () => {
    mount();
    expect(screen.queryByRole("button", { name: "See changes" })).toBeNull();
  });

  it("says so when it knows no author at all", () => {
    mount({ versions: [version(1, { published_by_user_id: null, published_by_email: null })] });

    expect(screen.getByText(/unknown author/)).toBeInTheDocument();
  });

  it("draws the publisher as a person, the way every other list does", () => {
    // The row showed a bare address, repeated down the table, where the members
    // list and the run table both draw a face and a name.
    knownMembers = [{ user_id: "u-1", email: "kacper@example.com", full_name: "Kacper W" }];
    mount({ versions: [version(1)] });

    expect(memberQueries).toContain("org-1");
    expect(screen.getByText("Kacper W")).toBeInTheDocument();
  });

  it("uses the publisher address while the directory entry is loading", () => {
    knownMembers = [];
    mount({ versions: [version(1)] });

    expect(screen.getByText(/kacper@example.com/)).toBeInTheDocument();
  });

  it("survives a version with no publish timestamp", () => {
    mount({ versions: [version(1, { created_at: undefined })] });

    expect(screen.getByText(/kacper@example.com/)).toBeInTheDocument();
  });

  it("marks which version is live", () => {
    // The one fact somebody scans this list for.
    mount();

    expect(screen.getByText("live")).toBeInTheDocument();
  });

  it("says which environments serve each exact version", () => {
    // Turns "is dev ahead of production" from archaeology into a glance.
    mount({
      environments: [environment("production", "v2-id", 2), environment("dev", "v1-id", 1)],
    });

    const rows = entries();
    expect(within(rows[0]!).getByText("production")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("dev")).toBeInTheDocument();
  });
});

describe("a promotion past the evals", () => {
  const override = {
    id: "o-1",
    environment_id: "production-id",
    environment_name: "production",
    user_id: "u-2",
    reason: "Hotfix for the refund outage.",
    created_at: "2026-10-21T10:00:00Z",
    guards: [
      { suite_id: "s1", suite_name: "Refunds", state: "failed" as const, result_id: "r1" },
      { suite_id: "s2", suite_name: "Tone", state: "passed" as const, result_id: "r2" },
    ],
  };

  it("hides cached identities without directory access and keeps the reason for the override", () => {
    directory = false;
    knownMembers = [{ user_id: "u-1", email: "kacper@example.com", full_name: "Kacper W" }];
    mount({
      versions: [version(1, { overrides: [{ ...override, user_email: "admin@example.com" }] })],
    });

    expect(memberQueries).toContain("");
    expect(memberQueries).not.toContain("org-1");
    expect(screen.queryByText("Kacper W")).not.toBeInTheDocument();
    expect(screen.queryByText("kacper@example.com")).not.toBeInTheDocument();
    expect(screen.getByText("unknown author")).toBeInTheDocument();
    expect(screen.getByText("Overridden on production")).toHaveAttribute(
      "title",
      "unknown author promoted it past Refunds: Hotfix for the refund outage.",
    );
  });

  it("is shown on the version it promoted, saying who, past what and why", () => {
    mount({
      versions: [
        version(2, { overrides: [{ ...override, user_email: "admin@example.com" }] }),
        version(1, { overrides: [{ ...override, id: "o-2", user_email: null }] }),
      ],
    });

    const [newest, older] = screen.getAllByText("Overridden on production");
    expect(newest).toHaveAttribute(
      "title",
      "admin@example.com promoted it past Refunds: Hotfix for the refund outage.",
    );
    expect(older).toHaveAttribute(
      "title",
      "Someone who has left promoted it past Refunds: Hotfix for the refund outage.",
    );
  });
});

describe("restoring", () => {
  it("is not offered for the version already running", () => {
    // A publish that changes nothing.
    mount();

    const rows = entries();
    expect(within(rows[0]!).queryByRole("button", { name: /Restore/ })).toBeNull();
    expect(within(rows[1]!).getByRole("button", { name: /Restore/ })).toBeInTheDocument();
  });

  it("restores the version whose row was pressed", async () => {
    const { onRestore } = mount();

    await userEvent.click(screen.getByRole("button", { name: /Restore/ }));

    expect(onRestore).toHaveBeenCalledWith("v1-id");
  });

  it("is not offered at all to somebody who may not publish", () => {
    mount({ canRestore: false });

    expect(screen.queryByRole("button", { name: /Restore/ })).toBeNull();
  });

  it("stops a second restore while one is in flight", () => {
    mount({ restoring: true });

    expect(screen.getByRole("button", { name: /Restore/ })).toBeDisabled();
  });
});

describe("promoting", () => {
  const both = [environment("production", "v2-id", 2), environment("dev", "v1-id", 1)];

  it("offers nothing to move when there are no environments", async () => {
    mount({ environments: [] });

    await openMenu(2);
    expect(screen.queryByRole("menuitem", { name: /Move/ })).toBeNull();
  });

  it("offers only environments not already serving that version, naming both ends", async () => {
    // A row must never offer a promotion that would change nothing.
    mount({ environments: both });

    await openMenu(2);
    expect(screen.getAllByRole("menuitem", { name: /Move/ })).toHaveLength(1);
    expect(screen.getByRole("menuitem", { name: "Move dev from v1 to v2" })).toBeInTheDocument();
  });

  it("promotes the environment that was chosen onto that row's version", async () => {
    const { onPromote } = mount({ environments: both });

    await openMenu(2);
    await userEvent.click(screen.getByRole("menuitem", { name: "Move dev from v1 to v2" }));

    expect(onPromote).toHaveBeenCalledWith("dev-id", "v2-id");
  });

  it.each([{ canRestore: false }, { onPromote: undefined }])(
    "is not offered to somebody who may not publish, or with no handler",
    async (props) => {
      mount({ environments: both, ...props });

      await openMenu(2);
      expect(screen.queryByRole("menuitem", { name: /Move/ })).toBeNull();
    },
  );

  it("stops a second promotion while one is in flight", async () => {
    mount({ promoting: true, environments: both });

    await openMenu(2);
    expect(screen.getByRole("menuitem", { name: /Move dev/ })).toHaveAttribute("data-disabled");
  });
});

describe("the diff", () => {
  it("compares the newest version against the draft by default", async () => {
    // "What have I changed since the version that is running" is the comparison
    // somebody opening a history almost always wants.
    mount();
    await openComparison();

    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v2");
    expect(screen.getByLabelText("Compare to")).toHaveTextContent("Draft");
  });

  it("opens on the two versions a link asks for, once both are known", () => {
    mount({ versions: [version(3), version(2), version(1)], compareFrom: 1, compareTo: 2 });

    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v1");
    expect(screen.getByLabelText("Compare to")).toHaveTextContent("v2");
  });

  it("compares an asked-for version with the draft, and ignores one that does not exist", () => {
    mount({ compareFrom: 1 });
    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v1");
    expect(screen.getByLabelText("Compare to")).toHaveTextContent("Draft");
  });

  it("compares a version with the spec an eval run tested", () => {
    mount({
      compareFrom: 1,
      compareTo: "tested",
      testedSpec: { spec: spec({ instructions: "As tested." }), label: "Draft as tested" },
    });
    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v1");
    expect(screen.getByLabelText("Compare to")).toHaveTextContent("Draft as tested");
    expect(screen.getByText(/As tested\./)).toBeInTheDocument();
  });

  it("says the tested spec could not be read instead of comparing something else silently", () => {
    mount({
      compareFrom: 1,
      compareTo: "tested",
      testedSpecError: new ApiError(403, "Editing this agent is required"),
    });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The version this run tested could not be read. Editing this agent is required",
    );
  });

  it("waits for the tested spec before comparing with it", () => {
    mount({ compareFrom: 1, compareTo: "tested" });
    expect(screen.getByLabelText("Compare to")).toHaveTextContent("Draft");
  });

  it("keeps the default comparison when the asked-for version is not there", () => {
    mount({ compareFrom: 9 });
    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v2");
  });

  it("says two identical specs are identical rather than showing an empty diff", async () => {
    // v2 and the draft are the same object here.
    mount();
    await openComparison();

    expect(screen.getByText(/Identical - nothing changed/)).toBeInTheDocument();
  });

  it("counts the lines added and removed", async () => {
    // One scalar field changed, so the count is unambiguous: one line out, one
    // line in. A multi-line instruction serialises as a block scalar, where the
    // count depends on YAML's folding rather than on the edit.
    mount({ draftSpec: spec({ name: "Sales" }) });
    await openComparison();

    expect(screen.getByText("+1")).toBeInTheDocument();
    expect(screen.getByText("−1")).toBeInTheDocument();
  });

  it("shows a reworded instruction as the lines that moved", async () => {
    // The reason the diff is over YAML: a field-by-field view would report
    // "instructions changed" and show neither side.
    mount({ draftSpec: spec({ instructions: "Be terse." }) });
    await openComparison();

    expect(within(screen.getByRole("table")).getByText(/Be terse\./)).toBeInTheDocument();
  });

  it("compares two published versions when asked to", async () => {
    mount();
    await openComparison();

    await userEvent.click(screen.getByLabelText("Compare to"));
    await userEvent.click(screen.getByRole("option", { name: "v1" }));

    // v1 says "Be terse.", v2 says "Be helpful." - both sides render.
    expect(within(screen.getByRole("table")).getByText(/Be terse\./)).toBeInTheDocument();
  });

  it("changes the left-hand side from the picker as well as from a row", async () => {
    mount({ versions: [version(3), version(2), version(1)], currentVersionId: "v3-id" });
    await openComparison();
    specs.set("v3-id", spec({ instructions: "Be exhaustive." }));

    await userEvent.click(screen.getByLabelText("Compare from"));
    await userEvent.click(screen.getByRole("option", { name: "v1" }));

    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v1");
  });

  it("changes the left-hand side from a row's Compare button", async () => {
    mount();

    await openMenu(1);
    await userEvent.click(screen.getByRole("menuitem", { name: "Compare v1" }));

    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v1");
    expect(screen.getByLabelText("Compare to")).toHaveTextContent("Draft");
  });

  it("shows a placeholder while a version's spec is being fetched", () => {
    loading.value = true;
    mount();

    expect(screen.getByRole("status")).toBeInTheDocument();
  });

  it("asks for two versions when one side has not resolved", async () => {
    // A version id whose spec the cache does not have - a deleted version, or a
    // request that failed.
    specs.delete("v2-id");
    mount({ draftSpec: spec() });
    await openComparison();

    expect(screen.getByText("Pick two versions to compare.")).toBeInTheDocument();
    // The entry says the same of itself rather than an empty list of changes.
    expect(screen.getByText("What changed here could not be read.")).toBeInTheDocument();
  });

  it("counts a single collapsed line in the singular", async () => {
    // Two edits seven lines apart: three lines of context either side leave
    // exactly one line hidden between them, which is the smallest gap the diff
    // can produce and the only one that reads wrong in the plural. The unchanged
    // top matter of the spec produces its own single-line gaps, so there may be
    // more than one - what matters is that a one-line gap is rendered singular.
    const middle = Array.from({ length: 7 }, (_, index) => `line ${index}`).join("\n");
    specs.set("v1-id", spec({ instructions: `first\n${middle}\nlast` }));
    mount({
      versions: [version(1)],
      currentVersionId: "v1-id",
      draftSpec: spec({ instructions: `FIRST\n${middle}\nLAST` }),
    });
    await openComparison();

    expect(screen.getAllByText("1 unchanged line").length).toBeGreaterThan(0);
    expect(screen.queryByText("1 unchanged lines")).not.toBeInTheDocument();
  });

  it("collapses long runs of unchanged lines", async () => {
    const long = Array.from({ length: 30 }, (_, index) => `line ${index}`).join("\n");
    mount({
      versions: [version(1)],
      currentVersionId: "v1-id",
      draftSpec: spec({ instructions: `${long}\nand one more` }),
    });
    await openComparison();
    specs.set("v1-id", spec({ instructions: long }));

    // The gap row says how many lines it stands for rather than hiding them
    // silently.
    expect(screen.getByText(/unchanged lines?/)).toBeInTheDocument();
  });
});

describe("a history longer than a page", () => {
  const many = Array.from({ length: 14 }, (_, index) => version(14 - index));

  it("offers no pager for a history that fits", () => {
    // Four versions is not a paged list, and a pager under it is furniture.
    mount({ versions: [version(2), version(1)], total: 2 });

    expect(screen.queryByRole("button", { name: /next/i })).toBeNull();
  });

  it("pages, and asks the server for the page rather than slicing one it has", () => {
    // The listing was capped at fifty with no offset and reported the cap as
    // the total, so a longer history had versions nothing could reach.
    mount({ versions: many, total: 14 });

    expect(screen.getByText("Change 14")).toBeInTheDocument();
    expect(screen.queryByText("Change 4")).toBeNull();
    expect(served.asked).toContain(0);
  });

  it("waits rather than saying an agent was never published", async () => {
    // The two are opposite claims about the same empty list, and the
    // reassuring one is the wrong default while a request is in flight.
    loading.value = true;
    mount({ versions: [], total: 0 });

    expect(screen.queryByText("Never published.")).toBeNull();
    loading.value = false;
  });

  it("aims the comparison at the newest version, once, and leaves it there", async () => {
    // Adopted from the first page when it arrives - and only while nothing else
    // has been picked, because paging must not silently re-aim a comparison.
    mount({ versions: many, total: 14 });
    await openComparison();

    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v14");

    await openMenu(13);
    await userEvent.click(screen.getByRole("menuitem", { name: "Compare v13" }));
    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v13");
  });

  it("keeps a comparison the reader set up when the page turns", async () => {
    mount({ versions: many, total: 14 });
    await openMenu(12);
    await userEvent.click(screen.getByRole("menuitem", { name: "Compare v12" }));

    await userEvent.click(screen.getByRole("button", { name: /next/i }));

    // Paging must not silently re-aim the diff at whatever is newest on the
    // page that just arrived.
    expect(served.asked).toContain(10);
    expect(screen.getByLabelText("Compare from")).toHaveTextContent("v12");
  });
});

it("opens a frozen publication when a completion link names the same version on both sides", () => {
  mount({
    compareFrom: 1,
    compareTo: 1,
    draftSpec: spec({ instructions: "A later unpublished edit" }),
  });
  const snapshot = screen.getByRole("textbox", { name: "Published specification" });
  expect(snapshot).toHaveAttribute("readonly");
  if (!(snapshot instanceof HTMLTextAreaElement))
    throw new Error("Expected a read-only spec field");
  expect(snapshot.value).toContain("Be terse.");
  expect(snapshot.value).not.toContain("A later unpublished edit");
});
