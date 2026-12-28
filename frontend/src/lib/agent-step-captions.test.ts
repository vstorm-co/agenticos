import { describe, expect, it } from "vitest";

import { approvalSummary, toolCaption, toolDisplayName } from "./agent-step-captions";

import { createTranslator } from "next-intl";

import type { Translate } from "./agent-step-captions";
import messages from "../../messages/en.json";

/**
 * The real `chat.tools` messages: a step's wording is what these tests are about, and
 * resolving them here also proves every key the catalog table names exists.
 *
 * Cast because `createTranslator` types its key against the message tree while
 * `Translate` takes the string a module table holds - the looseness #395's parser
 * would remove.
 */
const t = createTranslator({ locale: "en", messages, namespace: "chat.tools" }) as Translate;

/**
 * What the chat says an agent is doing while a tool runs.
 *
 * Three layers, and the order between them is the whole design: a named tool
 * gets the sentence somebody wrote for it, an unnamed one falls back to its
 * prefix, and anything else is humanised rather than printed as
 * `create_invoice`. The wording for a named tool lives in `tool-catalog.ts` with the
 * rest of what this side knows about it; what is tested here is the order the three
 * layers are consulted in. A binding can rename a tool and an MCP server can expose
 * anything at all, so the fallback is the common path rather than the exceptional one.
 */
describe("toolCaption", () => {
  it("uses the sentence written for a tool it knows", () => {
    expect(toolCaption("web_search", t)).toBe("Searching the web");
    expect(toolCaption("create_chart", t)).toBe("Creating a chart");
  });

  it("falls back to the prefix for a tool nobody named", () => {
    // `generate_pie_chart` is not in the list and never will be; the prefix is
    // what makes a new chart tool narrate correctly on the day it ships.
    expect(toolCaption("generate_pie_chart", t)).toBe("Generating a chart");
    expect(toolCaption("search_invoices", t)).toBe("Searching");
    expect(toolCaption("create_ticket", t)).toBe("Creating");
    expect(toolCaption("fetch_orders", t)).toBe("Fetching data");
    expect(toolCaption("get_balance", t)).toBe("Looking that up");
    expect(toolCaption("list_projects", t)).toBe("Looking that up");
  });

  it("prefers the exact caption over a prefix that also matches", () => {
    // `search_documents` starts with `search_`, and "Searching" would be a
    // worse answer than the one somebody wrote for it.
    expect(toolCaption("search_documents", t)).toBe("Searching the documents");
  });

  it("humanises a tool it has never heard of rather than printing its id", () => {
    expect(toolCaption("post_invoice", t)).toBe("Running Post Invoice");
  });

  it("prints a nameless tool as it arrived rather than as an empty caption", () => {
    // Reachable from a malformed stream frame; "Running " is worse than nothing.
    expect(toolCaption("_", t)).toBe("Running _");
  });
});

describe("toolDisplayName", () => {
  it("uses the label written for a tool it knows", () => {
    expect(toolDisplayName("run_python", t)).toBe("Run Python");
    expect(toolDisplayName("search_documents", t)).toBe("Knowledge Base Search");
  });

  it("humanises anything else", () => {
    expect(toolDisplayName("post_invoice", t)).toBe("Post Invoice");
    expect(toolDisplayName("linear_create_issue", t)).toBe("Linear Create Issue");
  });
});

describe("approvalSummary for the platform's own tools", () => {
  it("says which attempt of which agent is accepted, its verdict and the version published", () => {
    const context = { agent: "Support", attempt: "2", verdict: "better", publish: "yes" };
    expect(approvalSummary(null, context, t, "agenticos_accept_improvement")).toBe(
      "Accept attempt 2 for Support (better) and publish it",
    );
    expect(
      approvalSummary(
        null,
        { ...context, verdict: "", publish: "no" },
        t,
        "agenticos_accept_improvement",
      ),
    ).toBe("Accept attempt 2 for Support (not measured) as a draft");
  });

  it("names what a publish, an eval and a skill move do", () => {
    expect(approvalSummary(null, { agent: "Support" }, t, "agenticos_publish_agent")).toBe(
      "Publish Support",
    );
    expect(
      approvalSummary(
        null,
        { agent: "Support", dataset: "Refunds", version: "3" },
        t,
        "agenticos_start_eval_run",
      ),
    ).toBe("Test Support on the dataset Refunds v3");
    expect(
      approvalSummary(
        null,
        { skill: "Tone", agent: "Support", state: "pinned", version: "4" },
        t,
        "agenticos_change_skill_version",
      ),
    ).toBe("Pin Support to Tone v4");
    expect(
      approvalSummary(
        null,
        { skill: "Tone", outcome: "apply" },
        t,
        "agenticos_accept_skill_improvement",
      ),
    ).toBe("Apply the improved skill Tone");
    expect(
      approvalSummary(
        null,
        { skill: "Tone", agent: "Support", state: "fork", fork: "Gentle" },
        t,
        "agenticos_change_skill_version",
      ),
    ).toBe("Move Support to the fork Gentle of Tone");
    expect(
      approvalSummary(
        null,
        { skill: "Tone", outcome: "fork_for_chosen", agents: "Support, Billing" },
        t,
        "agenticos_accept_skill_improvement",
      ),
    ).toBe("Fork Tone for Support, Billing");
  });

  it("names what an archive, a sync change and a Keep put away", () => {
    expect(approvalSummary(null, { agent: "Support" }, t, "agenticos_archive_agent")).toBe(
      "Archive agent Support",
    );
    expect(
      approvalSummary(
        null,
        { routine: "Weekly report", named: "yes", agent: "Support" },
        t,
        "agenticos_archive_routine",
      ),
    ).toBe("Archive routine Weekly report of Support");
    expect(
      approvalSummary(
        null,
        { routine: "", named: "no", agent: "Support" },
        t,
        "agenticos_archive_routine",
      ),
    ).toBe("Archive a routine of Support");
    expect(approvalSummary(null, { workflow: "Invoices" }, t, "agenticos_archive_workflow")).toBe(
      "Archive workflow Invoices",
    );
    expect(
      approvalSummary(
        null,
        { source: "Drive folder", base: "Handbook" },
        t,
        "agenticos_update_knowledge_source",
      ),
    ).toBe("Change sync source Drive folder of Handbook");
    expect(
      approvalSummary(null, { name: "Old docs", duration: "6m" }, t, "agenticos_keep_resource"),
    ).toBe("Keep Old docs for 6 months");
    expect(
      approvalSummary(null, { name: "Old docs", duration: "never" }, t, "agenticos_keep_resource"),
    ).toBe("Keep Old docs until someone stops it");
    expect(
      approvalSummary(null, { fork: "eu", skill: "Refunds" }, t, "agenticos_archive_skill_fork"),
    ).toBe("Archive fork eu of skill Refunds");
    expect(approvalSummary(null, { bot: "Help desk" }, t, "agenticos_deactivate_channel_bot")).toBe(
      "Switch off channel bot Help desk",
    );
    expect(approvalSummary(null, { watch: "Invoices" }, t, "agenticos_archive_watch")).toBe(
      "Archive your watch Invoices",
    );
  });

  it("warns which agents will skip an archived knowledge base, skill or MCP server", () => {
    const named = { name: "Old docs", bound: "named", agents: "Support, Billing" };
    expect(approvalSummary(null, named, t, "agenticos_archive_knowledge_base")).toBe(
      "Archive knowledge base Old docs. Agents that use it will skip it: Support, Billing",
    );
    expect(
      approvalSummary(
        null,
        { ...named, bound: "hidden", agents: "" },
        t,
        "agenticos_archive_skill",
      ),
    ).toBe("Archive skill Old docs. Agents that use it will skip it");
    expect(
      approvalSummary(
        null,
        { ...named, bound: "none", agents: "" },
        t,
        "agenticos_archive_mcp_connection",
      ),
    ).toBe("Archive MCP server Old docs");
    expect(approvalSummary(null, { name: "Old docs" }, t, "agenticos_archive_skill")).toBeNull();
  });

  it("falls back to the arguments without a description or for another tool", () => {
    expect(approvalSummary(null, null, t, "agenticos_publish_agent")).toBeNull();
    expect(approvalSummary(null, { attempt: "2" }, t, "agenticos_publish_agent")).toBeNull();
    expect(
      approvalSummary(null, { agent: "Support", version: "8" }, t, "publish_agent"),
    ).toBeNull();
    expect(approvalSummary(null, { agent: "Support", version: "8" }, t)).toBeNull();
  });
});
