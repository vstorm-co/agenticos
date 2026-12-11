import { describe, expect, it } from "vitest";

import type { McpConnectionRecord } from "./mcp-connections-api";
import type { OrgMcpConnectionRecord } from "./org-mcp-connections-api";
import {
  applyMcpToolSelection,
  bindingKey,
  ownAccountStatus,
  CUSTOM_CATEGORY,
  connectionState,
  freePrefix,
  mcpToolCount,
  mergeServers,
  narrowedSelection,
  rowsForEntries,
  restoreMcpBindings,
  slugForPrefix,
} from "./mcp-servers";
import type { McpServerRef } from "@/types/agents";
import type { McpCatalogEntry } from "@/types/mcp";

const GITHUB: McpCatalogEntry = {
  key: "github",
  name: "GitHub",
  description: "Read issues and pull requests.",
  category: "development",
  auth: "token",
  url: "https://api.githubcopilot.com/mcp/",
  docs_url: null,
  token_hint: null,
  icon: null,
};

const POSTGRES: McpCatalogEntry = {
  key: "postgres",
  name: "PostgreSQL",
  description: "Query read-only views.",
  category: "data",
  auth: "token",
  // Self-hosted: nothing to match a URL against.
  url: null,
  docs_url: null,
  token_hint: null,
  icon: null,
};

function personal(overrides: Partial<McpConnectionRecord> = {}): McpConnectionRecord {
  return {
    id: "p1",
    name: "github",
    url: "https://api.githubcopilot.com/mcp/",
    has_auth_token: true,
    allowed_tools: null,
    is_enabled: true,
    include_instructions: false,
    mcp_apps: false,
    mcp_app_domains: [],
    auth_type: "bearer",
    oauth_authorized: false,
    authorized: true,
    last_status: "ok",
    last_error: null,
    last_checked_at: null,
    visibility: "org",
    catalog_key: null,
    is_default: false,
    trust_read_only_hints: false,
    label: null,
    last_tools: null,
    created_at: "2026-07-01T00:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

function organization(overrides: Partial<OrgMcpConnectionRecord> = {}): OrgMcpConnectionRecord {
  return { ...personal(), id: "o1", catalog_key: "github", granted_scopes: null, ...overrides };
}

describe("mergeServers", () => {
  it("folds both owners onto the row for the server they point at", () => {
    // The whole reason the two pages became one: "who has connected this" is a
    // property of a server, not a separate destination.
    const rows = mergeServers([GITHUB], [organization()], [personal()]);

    expect(rows).toHaveLength(1);
    expect(rows[0]?.organizations[0]?.id).toBe("o1");
    expect(rows[0]?.personals[0]?.id).toBe("p1");
  });

  it("names a server outside the catalog by its label, not its tool prefix", () => {
    const rows = mergeServers(
      [],
      [organization({ name: "jira-cloud", label: "Jira Cloud", catalog_key: null })],
      [personal({ name: "wiki", url: "https://wiki/mcp" })],
    );

    expect(rows.map((row) => row.name)).toEqual(["Jira Cloud", "wiki"]);
  });

  it("trusts the recorded catalog key over the URL", () => {
    // The URL is editable. A connection made from the catalog and then pointed
    // at a proxy is still that catalog server, and losing the match would show
    // it twice: once as unconnected GitHub, once as a stranger.
    const rows = mergeServers(
      [GITHUB],
      [organization({ url: "https://proxy.internal/github" })],
      [],
    );

    expect(rows).toHaveLength(1);
    expect(rows[0]?.organizations[0]?.id).toBe("o1");
  });

  it("falls back to the name for a server the organization hosts itself", () => {
    // A self-hosted entry has no URL to compare, so the name is all there is.
    const rows = mergeServers(
      [POSTGRES],
      [],
      [personal({ name: "postgres", url: "https://pg/mcp" })],
    );

    expect(rows[0]?.personals[0]?.id).toBe("p1");
  });

  it("gives a connection the catalog does not carry a row of its own", () => {
    // Otherwise it is reachable from nowhere - a live credential nobody can
    // find to revoke, which is exactly what a merged page must not create.
    const rows = mergeServers(
      [GITHUB],
      [],
      [personal({ id: "p9", name: "crm", url: "https://crm/mcp" })],
    );

    expect(rows.map((row) => row.key)).toEqual(["github", "p9"]);
    expect(rows[1]?.category).toBe(CUSTOM_CATEGORY);
    expect(rows[1]?.entry).toBeNull();
    expect(rows[1]?.personals[0]?.id).toBe("p9");
  });

  it("never lists a connection twice", () => {
    const rows = mergeServers([GITHUB], [organization()], [personal()]);

    expect(rows.filter((row) => row.category === CUSTOM_CATEGORY)).toEqual([]);
  });

  it.each([
    ["/Finance/mcp", "/finance/mcp"],
    ["/mcp?tenant=Finance", "/mcp?tenant=finance"],
    ["/mcp?token=value/", "/mcp?token=value"],
  ])("keeps distinct URL components %s and %s on separate servers", (first, second) => {
    const server = { ...GITHUB, url: `https://gateway.example${first}` };
    const account = personal({ name: "workspace", url: `https://gateway.example${second}` });

    const rows = mergeServers([server], [], [account]);

    expect(rows.map((row) => row.key)).toEqual(["github", "p1"]);
    expect(rows[0]?.personals).toEqual([]);
    expect(rows[1]?.url).toBe(account.url);
  });

  it("matches host case and trailing path slashes without changing the query", () => {
    const server = { ...GITHUB, url: "https://gateway.example/Finance/mcp?tenant=Finance/" };
    const account = personal({
      name: "workspace",
      url: " HTTPS://GATEWAY.EXAMPLE/Finance/mcp///?tenant=Finance/ ",
    });

    const rows = mergeServers([server], [], [account]);

    expect(rows).toHaveLength(1);
    expect(rows[0]?.personals).toEqual([account]);
  });

  it("keeps catalog order and puts custom servers last", () => {
    // The list is a catalog, and a catalog that reorders itself as people
    // connect things is a list of what is in the database instead.
    const rows = mergeServers(
      [GITHUB, POSTGRES],
      [],
      [personal({ id: "p9", name: "crm", url: "https://crm/mcp" })],
    );

    expect(rows.map((row) => row.key)).toEqual(["github", "postgres", "p9"]);
  });

  it("says who added a custom server, because that decides who can bind it", () => {
    // An organization's own server is agent-bindable; somebody's personal one is
    // not, and the row is the only place that distinction is written.
    const rows = mergeServers(
      [],
      [organization({ id: "o9", name: "internal", url: "https://internal/mcp" })],
      [personal({ id: "p9", name: "crm", url: "https://crm/mcp" })],
    );

    // The key, not the sentence: a custom row's description is this app's own copy and
    // the component translates it, where a catalog row carries the backend's text.
    expect(rows.map((row) => row.descriptionKey)).toEqual(["customAddedByOrg", "customAddedByYou"]);
    expect(rows[0]?.organizations[0]?.id).toBe("o9");
    expect(rows[0]?.personals).toEqual([]);
  });

  it("reads a custom server's auth kind off the connection, since no entry declares one", () => {
    const rows = mergeServers(
      [],
      [],
      [
        personal({ id: "a", name: "open", url: "https://a/mcp", has_auth_token: false }),
        personal({ id: "b", name: "tokened", url: "https://b/mcp", has_auth_token: true }),
        personal({ id: "c", name: "consented", url: "https://c/mcp", auth_type: "oauth" }),
      ],
    );

    expect(rows.map((row) => row.auth)).toEqual(["none", "token", "oauth"]);
  });
});

describe("listing account groups", () => {
  it("uses the API's account ids instead of guessing from a shared URL or name", () => {
    const rows = rowsForEntries(
      [{ ...GITHUB, connection_ids: ["o2", "p2"] }],
      [organization(), organization({ id: "o2", name: "proxy", url: "https://proxy/mcp" })],
      [personal(), personal({ id: "p2", name: "work", url: "https://work/mcp" })],
    );

    expect(rows[0]?.organizations.map((account) => account.id)).toEqual(["o2"]);
    expect(rows[0]?.personals.map((account) => account.id)).toEqual(["p2"]);
  });

  it("keeps an explicitly unconnected listing entry unconnected", () => {
    const rows = rowsForEntries(
      [{ ...GITHUB, connection_ids: [] }],
      [organization()],
      [personal()],
    );

    expect(rows[0]?.organizations).toEqual([]);
    expect(rows[0]?.personals).toEqual([]);
  });

  it("projects grouped custom servers with their owner description and no catalog binding", () => {
    const custom = { ...GITHUB, key: "o1", custom: true, connection_ids: ["o1", "p1"] };
    const [shared] = rowsForEntries([custom], [organization()], [personal()]);
    const [mine] = rowsForEntries([custom], [], [personal()]);

    expect(shared).toMatchObject({
      entry: null,
      description: null,
      descriptionKey: "customAddedByOrg",
      organizations: [{ id: "o1" }],
      personals: [{ id: "p1" }],
    });
    expect(mine).toMatchObject({ entry: null, descriptionKey: "customAddedByYou" });
  });
});

/**
 * What a connection's state is, in one word.
 *
 * The order of the checks is the whole function: an OAuth server nobody
 * authorized answers nothing however enabled it is, and a disabled one answers
 * nothing however healthy its last check was. Reporting the wrong one sends
 * somebody to fix a credential that is fine.
 */
describe("connectionState", () => {
  it("says a server nobody connected is not connected", () => {
    expect(connectionState(null)).toBe("not-connected");
  });

  it("says a server the server cannot authorize needs authorization, before anything else", () => {
    expect(
      connectionState(personal({ auth_type: "oauth", authorized: false, is_enabled: false })),
    ).toBe("needs-authorization");
  });

  it("says a bearer token a key rotation orphaned needs authorization too", () => {
    // The drift #1443 closed on this path as well: the client only knew about
    // OAuth consent, so an unsealed bearer token read connected here.
    expect(connectionState(personal({ auth_type: "bearer", authorized: false }))).toBe(
      "needs-authorization",
    );
  });

  it("says a switched-off server is disabled, whatever its last check said", () => {
    expect(connectionState(personal({ is_enabled: false, last_status: "error" }))).toBe("disabled");
  });

  it("says a server whose last check failed is unreachable", () => {
    expect(connectionState(personal({ last_status: "error" }))).toBe("error");
  });

  it("says an authorized, enabled, healthy server is connected", () => {
    expect(connectionState(personal({ auth_type: "oauth", oauth_authorized: true }))).toBe(
      "connected",
    );
  });
});

describe("several accounts on one server", () => {
  /**
   * An organization may hold a read-only Notion and an admin one. Uniqueness is
   * `(organization_id, name)` rather than per catalog entry, so this is a
   * supported shape - and the extras used to fall through as "custom" rows,
   * which is where a second account went to be mislabelled.
   */
  function orgFor(id: string, name: string): OrgMcpConnectionRecord {
    return { ...personal({ id, name }), catalog_key: "github" } as OrgMcpConnectionRecord;
  }

  it("keeps one row for the server and lists every connection on it", () => {
    const rows = mergeServers([GITHUB], [orgFor("o1", "gh"), orgFor("o2", "gh-admin")], []);

    // One card, not two that differ in nothing a reader can see.
    expect(rows).toHaveLength(1);
    expect(rows[0]?.organizations.map((c) => c.name)).toEqual(["gh", "gh-admin"]);
  });

  it("does not label an extra account a custom server", () => {
    const rows = mergeServers([GITHUB], [orgFor("o1", "gh"), orgFor("o2", "gh-admin")], []);

    expect(rows.some((row) => row.category === CUSTOM_CATEGORY)).toBe(false);
    expect(rows[0]?.entry).not.toBeNull();
  });

  it("keeps the two owners apart on one row", () => {
    const rows = mergeServers(
      [GITHUB],
      [orgFor("o1", "gh"), orgFor("o2", "gh-admin")],
      [personal({ id: "p1", name: "gh-mine" })],
    );

    expect(rows[0]?.organizations).toHaveLength(2);
    expect(rows[0]?.personals.map((c) => c.id)).toEqual(["p1"]);
  });

  it("still sends a server the catalog does not describe to the custom rows", () => {
    // Neither its URL nor its name points at an entry - the three ways a
    // connection is matched, all missed.
    const rows = mergeServers(
      [GITHUB],
      [],
      [personal({ id: "x", name: "ours", url: "https://elsewhere/mcp" })],
    );

    expect(rows.at(-1)?.category).toBe(CUSTOM_CATEGORY);
  });
});

describe("narrowedSelection", () => {
  const tools = [{ name: "read" }, { name: "write" }];

  it("keeps an unchanged unrestricted binding unrestricted", () => {
    expect(narrowedSelection(new Set(["read", "write"]), tools, null)).toBeNull();
  });

  it("keeps a pinned list even if it covers every current tool", () => {
    const pinned = ["write", "read"];
    expect(narrowedSelection(new Set(["read", "write"]), tools, pinned)).toBe(pinned);
    expect(narrowedSelection(new Set(["read", "write"]), tools, ["read"])).toEqual([
      "read",
      "write",
    ]);
  });

  it("preserves checked tools missing from the latest catalog", () => {
    expect(
      narrowedSelection(new Set(["read", "unlisted"]), tools, ["write", "unlisted", "read"]),
    ).toEqual(["unlisted", "read"]);
  });

  it("narrows an unrestricted binding when the user unchecks tools", () => {
    expect(narrowedSelection(new Set(["read"]), tools, null)).toEqual(["read"]);
    expect(narrowedSelection(new Set(), tools, null)).toEqual([]);
  });
});

describe("agent MCP binding edits", () => {
  const primary: McpServerRef = {
    account: "organization",
    connection_id: "main",
    allowed_tools: ["write", "read"],
    approval: "all",
    tool_approval: { read: "never" },
  };
  const other: McpServerRef = {
    account: "organization",
    connection_id: "secondary",
    allowed_tools: ["read"],
    approval: "writes",
  };
  const platform: McpServerRef = { account: "platform", allowed_tools: [], approval: "all" };

  it("saves only the selected account, and treats a pinned all-checked list as unchanged", () => {
    const current = [primary, platform, other];
    const tools = [{ name: "read" }, { name: "write" }];
    const key = bindingKey(primary);
    expect(applyMcpToolSelection(current, key, new Set(["read", "write"]), tools)).toBe(current);
    expect(applyMcpToolSelection(current, key, new Set(["write"]), tools)).toEqual([
      { ...primary, allowed_tools: ["write"] },
      platform,
      other,
    ]);
    expect(applyMcpToolSelection(current, null, new Set(), tools)).toBe(current);
  });

  it("restores exact accounts, restrictions and original slots without replacing another edit", () => {
    expect(
      restoreMcpBindings(
        [platform],
        [
          { index: 0, binding: primary },
          { index: 2, binding: other },
        ],
      ),
    ).toEqual([primary, platform, other]);

    const edited = { ...primary, allowed_tools: [], approval: "writes" } as const;
    const current: McpServerRef[] = [{ ...edited, allowed_tools: [] }, platform];
    expect(restoreMcpBindings(current, [{ index: 0, binding: primary }])).toEqual(current);
  });
});

describe("ownAccountStatus", () => {
  /**
   * The rule a run applies when a binding to each person's own account looks for
   * theirs, so the chat can say the same thing before the run does.
   */
  function own(overrides: Partial<McpConnectionRecord> = {}): McpConnectionRecord {
    return {
      id: "m1",
      name: "notion",
      url: "https://mcp.notion.com/mcp",
      has_auth_token: true,
      allowed_tools: null,
      is_enabled: true,
      include_instructions: false,
      mcp_apps: false,
      mcp_app_domains: [],
      auth_type: "oauth",
      oauth_authorized: true,
      authorized: true,
      last_status: "ok",
      last_error: null,
      last_checked_at: null,
      visibility: "org",
      catalog_key: "notion",
      is_default: false,
      trust_read_only_hints: false,
      label: null,
      last_tools: null,
      created_at: "2026-07-01T00:00:00Z",
      updated_at: null,
      ...overrides,
    };
  }

  it("is not connected with nothing on that service", () => {
    expect(ownAccountStatus("notion", [own({ catalog_key: "linear" })])).toBe("not_connected");
  });

  it("ignores a connection somebody switched off", () => {
    expect(ownAccountStatus("notion", [own({ is_enabled: false })])).toBe("not_connected");
  });

  it("needs no default with one account", () => {
    expect(ownAccountStatus("notion", [own()])).toBe("connected");
  });

  it("is connected with several, none marked default - every one answers (#2125)", () => {
    expect(ownAccountStatus("notion", [own(), own({ id: "m2", name: "notion-2" })])).toBe(
      "connected",
    );
  });

  it("stays connected while any one of several still authorizes", () => {
    expect(
      ownAccountStatus("notion", [
        own({ authorized: false }),
        own({ id: "m2", name: "notion-2", authorized: true }),
      ]),
    ).toBe("connected");
  });

  it("is unauthorized when the chosen grant no longer stands", () => {
    expect(ownAccountStatus("notion", [own({ oauth_authorized: false, authorized: false })])).toBe(
      "unauthorized",
    );
  });

  it("is unauthorized when the server can no longer unseal the stored token", () => {
    // The drift #1443 closed: a bearer token the deployment can no longer open
    // read connected, because the client only knew about OAuth consent and the
    // server is the one that finds a rotated key. It now reads the server's answer.
    expect(ownAccountStatus("notion", [own({ auth_type: "bearer", authorized: false })])).toBe(
      "unauthorized",
    );
  });
});

describe("ownAccountStatus and a failed health check", () => {
  it("still reads connected, because the run still sends the token it holds", () => {
    const failing: McpConnectionRecord = {
      id: "m1",
      name: "github",
      url: "https://api.githubcopilot.com/mcp/",
      has_auth_token: true,
      allowed_tools: null,
      is_enabled: true,
      include_instructions: false,
      mcp_apps: false,
      mcp_app_domains: [],
      auth_type: "bearer",
      oauth_authorized: false,
      authorized: true,
      last_status: "error",
      last_error: "timed out",
      last_checked_at: null,
      visibility: "org",
      catalog_key: "github",
      is_default: false,
      trust_read_only_hints: false,
      label: null,
      last_tools: null,
      created_at: "2026-07-01T00:00:00Z",
      updated_at: null,
    };

    expect(ownAccountStatus("github", [failing])).toBe("connected");
  });
});

describe("slugForPrefix", () => {
  const NAME_PATTERN = /^[a-z0-9][a-z0-9-]{0,31}$/;

  it("takes the name after the namespace so a dotted key becomes a valid prefix", () => {
    expect(slugForPrefix("com.snitcher/snitcher")).toBe("snitcher");
    expect(NAME_PATTERN.test(slugForPrefix("com.snitcher/snitcher"))).toBe(true);
  });

  it("leaves a key that is already its own name unchanged", () => {
    expect(slugForPrefix("hubspot")).toBe("hubspot");
  });

  it("reduces any other punctuation to single hyphens", () => {
    expect(slugForPrefix("com.example.foo")).toBe("com-example-foo");
    expect(slugForPrefix("Weird Name!!")).toBe("weird-name");
  });

  it("bounds the slug to the pattern's 32 characters", () => {
    const slug = slugForPrefix("a".repeat(50));
    expect(slug).toHaveLength(32);
    expect(NAME_PATTERN.test(slug)).toBe(true);
  });

  it("returns an empty string when nothing usable remains, so the field stays blank", () => {
    expect(slugForPrefix("///")).toBe("");
    expect(slugForPrefix("...")).toBe("");
  });
});

describe("freePrefix", () => {
  it("keeps the base while nothing holds it, then counts up", () => {
    expect(freePrefix("notion", new Set())).toBe("notion");
    expect(freePrefix("notion", new Set(["notion", "notion-2"]))).toBe("notion-3");
  });

  it("stays within the prefix's 32 characters", () => {
    const base = "a".repeat(32);
    expect(freePrefix(base, new Set([base]))).toBe(`${"a".repeat(30)}-2`);
  });
});

describe("mcpToolCount", () => {
  const tools = (n: number) =>
    Array.from({ length: n }, (_, i) => ({ name: `tool_${i}`, description: "", read_only: true }));

  it("counts a binding's allowlist over everything its server listed", () => {
    const refs: McpServerRef[] = [
      { account: "organization", connection_id: "o1", allowed_tools: ["a", "b"], approval: "none" },
    ];

    expect(mcpToolCount(refs, [organization({ last_tools: tools(40) })], [])).toBe(2);
  });

  it("counts the platform's own server at what it serves, or at the tools narrowed to", () => {
    expect(
      mcpToolCount([{ account: "platform", allowed_tools: null, approval: "writes" }], [], [], 18),
    ).toBe(18);
    expect(
      mcpToolCount([{ account: "platform", approval: "writes", allowed_tools: ["a"] }], [], [], 18),
    ).toBe(1);
    // Nothing told about the platform: nothing counted for it.
    expect(
      mcpToolCount([{ account: "platform", allowed_tools: null, approval: "writes" }], [], []),
    ).toBe(0);
  });

  it("counts what each binding's own connection listed at its last check", () => {
    const refs: McpServerRef[] = [
      { account: "organization", connection_id: "o1", allowed_tools: null, approval: "none" },
      { account: "personal", catalog_key: "notion", allowed_tools: null, approval: "none" },
    ];
    const notion = personal({ catalog_key: "notion", last_tools: tools(12) });

    expect(mcpToolCount(refs, [organization({ last_tools: tools(25) })], [notion])).toBe(37);
  });

  it("counts nothing it cannot know", () => {
    // The platform's own server, a connection nobody checked, a reader with no account.
    const refs: McpServerRef[] = [
      { account: "platform", allowed_tools: null, approval: "writes" },
      { account: "organization", connection_id: "o1", allowed_tools: null, approval: "none" },
      { account: "personal", catalog_key: "notion", allowed_tools: null, approval: "none" },
    ];

    expect(mcpToolCount(refs, [organization()], [])).toBe(0);
  });
});

describe("connectionLabel and offeredTools", () => {
  it("reads a connection by its label, else its name", async () => {
    const { connectionLabel } = await import("./mcp-servers");
    expect(connectionLabel({ name: "gmail-dev", label: null })).toBe("gmail-dev");
    expect(connectionLabel({ name: "gmail-dev", label: "Support" })).toBe("Support");
  });

  it("offers the recorded tools its allow list lets through, and null before any test", async () => {
    const { offeredTools } = await import("./mcp-servers");
    const last_tools = [
      { name: "a", description: "" },
      { name: "b", description: "" },
    ];
    expect(offeredTools({ last_tools, allowed_tools: null })).toEqual(last_tools);
    expect(offeredTools({ last_tools, allowed_tools: ["b"] })).toEqual([last_tools[1]]);
    expect(offeredTools({ last_tools: null, allowed_tools: null })).toBeNull();
  });
});
