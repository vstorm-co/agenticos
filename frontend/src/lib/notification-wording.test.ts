import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import en from "../../messages/en.json";
import type { Translate } from "@/lib/agent-step-captions";

import { usd, wordedSummary } from "./notification-wording";
import { loadCatalog } from "@/test-utils/catalogs";

const de = await loadCatalog("de");
const pl = await loadCatalog("pl");
const tr = await loadCatalog("tr");
const fr = await loadCatalog("fr");
const nl = await loadCatalog("nl");

function translator(locale: string, messages: object): Translate {
  const t = createTranslator({ locale, messages, namespace: "notifications" } as never) as (
    key: string,
    values?: Record<string, string | number>,
  ) => string;
  return (key, values) => t(key, values);
}

const english = translator("en", en);
const polish = translator("pl", { ...en, ...pl });

const say = (params: Record<string, string>, t: Translate = english) => wordedSummary(params, t);

describe("wordedSummary", () => {
  it("shows the source and the before and after dates for a memory cancellation", () => {
    const event = {
      wording: "memory_deadline_change",
      object_name: "XYZ",
      change: "cancelled",
      source: "gmail",
      before: "2026-12-03",
      after: "",
    };
    expect(say(event)).toBe("XYZ · Deadline cancelled · 2026-12-03 → — · Gmail");
    expect(say(event, polish)).toBe("XYZ · Anulowano termin · 2026-12-03 → — · Gmail");
  });

  it("words a run and a routine, with and without what they said", () => {
    expect(say({ wording: "run_completed", agent_name: "Clerk" })).toBe("Clerk finished a run.");
    expect(say({ wording: "routine_finished", routine_name: "Digest" })).toBe("Digest finished.");
    expect(say({ wording: "routine_finished", routine_name: "Digest", excerpt: "All quiet" })).toBe(
      "Digest: All quiet",
    );
    expect(say({ wording: "answered_while_away", agent_name: "Clerk" })).toBe(
      "Clerk answered while you were away.",
    );
    expect(say({ wording: "answer_failed", agent_name: "Clerk", error: "Timed out" })).toBe(
      "Clerk could not finish its answer: Timed out",
    );
    expect(say({ wording: "run_failed", agent_name: "Clerk" })).toBe("Clerk's run failed.");
    expect(say({ wording: "workflow_finished", workflow_name: "Invoices" })).toBe(
      "Invoices finished.",
    );
    expect(
      say({ wording: "workflow_failed", workflow_name: "Invoices", status: "budget_exceeded" }),
    ).toBe("Invoices did not finish: its budget ran out.");
    expect(
      say({ wording: "workflow_failed", workflow_name: "Invoices", status: "cancelled" }, polish),
    ).toBe("Workflow Invoices nie zakończył się: został anulowany.");
    expect(say({ wording: "run_failed", agent_name: "Clerk", error: "Timed out" }, polish)).toBe(
      "Run agenta Clerk nie powiódł się: Timed out",
    );
  });

  it("words a routine held on its budget, named or not", () => {
    expect(
      say({ wording: "routine_budget_paused", routine_kind: "watch", limit: "5", spent: "5.2" }),
    ).toBe(
      "Your routine is waiting: your monthly proactive-work budget of $5.00 is used up " +
        "($5.20 spent). Ask an administrator to review the limit or wait for the next month " +
        "to resume.",
    );
    expect(
      say({
        wording: "routine_budget_paused",
        routine_name: "Digest",
        routine_kind: "trigger",
        limit: "0.004",
        spent: "0.005",
      }),
    ).toContain("Digest is waiting: its monthly routine budget of $0.0040");
  });

  it("words a routine needing attention by its code, and counts an automatic stop", () => {
    expect(
      say(
        {
          wording: "routine_blocked",
          routine_name: "Digest",
          routine_detail: "watch_auto_stopped",
          failures: "3",
        },
        polish,
      ),
    ).toBe(
      "Rutyna Digest wymaga uwagi: Wstrzymano automatycznie po 3 nieudanych sprawdzeniach. " +
        "Przejrzyj Aktywność i wznów, gdy będzie gotowa.",
    );
    expect(say({ wording: "routine_blocked", routine_detail: "chat_unavailable" })).toBe(
      "Your routine needs attention: Its answer is in Activity, but its chosen chat is unavailable.",
    );
    expect(
      say({
        wording: "routine_blocked",
        routine_name: "Invoices",
        routine_detail: "finding_not_saved",
      }),
    ).toBe(
      "Invoices needs attention: It found something but could not save it. Check its source yourself.",
    );
    expect(say({ wording: "routine_blocked", routine_detail: "brand_new" })).toBeNull();
  });

  it("words a routine whose trusted agent now reaches more", () => {
    expect(
      say({ wording: "routine_access_expanded", routine_name: "Digest", sources: "Drive, Jira" }),
    ).toBe("Digest trusts its agent and now also reaches: Drive, Jira");
    expect(say({ wording: "routine_access_expanded", sources: "Drive" }, polish)).toBe(
      "Twoja rutyna ufa swojemu agentowi i teraz sięga także do: Drive",
    );
  });

  it("words a partial routine run with the reason it was partial", () => {
    expect(
      say({
        wording: "routine_blocked",
        routine_name: "Digest",
        routine_detail: "run_partial",
        partial_reason: "goal_unmet",
      }),
    ).toBe(
      "Digest needs attention: The run finished with a partial answer: it did not meet its goal.",
    );
    expect(say({ wording: "routine_blocked", routine_detail: "run_partial" })).toBe(
      "Your routine needs attention: The run finished with a partial answer: see Activity for why.",
    );
  });

  it("words requests, suggestions, briefings and sharing", () => {
    expect(
      say({
        wording: "capability_requested",
        requester_name: "Ann",
        capability_name: "Web search",
        agent_name: "Clerk",
        reason: "for prices",
      }),
    ).toBe("Ann asked for Web search in Clerk: for prices");
    expect(say({ wording: "suggestions_ready", count: "1" })).toBe(
      "AgenticOS has a new suggestion for you.",
    );
    expect(say({ wording: "suggestions_ready", count: "5" }, polish)).toBe(
      "AgenticOS ma dla Ciebie 5 nowych sugestii.",
    );
    expect(say({ wording: "briefing", count: "2" })).toBe("Your watches found 2 new things.");
    expect(
      say({ wording: "morning", findings: "0", waiting: "2", problems: "0", learned: "3" }),
    ).toBe("Morning briefing: waiting for you: 2, new in your memory: 3.");
    expect(say({ wording: "morning", finished: "4" })).toBe(
      "Morning briefing: finished overnight: 4.",
    );
    expect(say({ wording: "briefing_needs_model" })).toBe(
      "Suggestions are on but no model is chosen yet. Choose one in AI & services.",
    );
    expect(say({ wording: "resource_shared", resource_name: "Q3", group_name: "Sales" })).toBe(
      "“Q3” was shared with Sales.",
    );
    expect(say({ wording: "conversation_shared", shared_by: "Ann" })).toBe(
      "Ann shared a conversation with you.",
    );
    expect(
      say({ wording: "conversation_shared", shared_by: "Ann", conversation_title: "Q3" }),
    ).toBe("Ann shared “Q3” with you.");
    expect(say({ wording: "mentioned", mentioned_by: "Ann" })).toBe(
      "Ann mentioned you in a conversation.",
    );
    expect(say({ wording: "mentioned", mentioned_by: "Ann", conversation_title: "Q3" })).toBe(
      "Ann mentioned you in “Q3”.",
    );
    expect(say({ wording: "comment_mentioned", mentioned_by: "Ann", record_title: "Acme" })).toBe(
      "Ann mentioned you in a comment on “Acme”.",
    );
    expect(
      say({ wording: "table_cells_review", column_label: "City", table_name: "Leads", count: "3" }),
    ).toBe("Cells of “City” in “Leads” need your review: 3.");
  });

  it("words ingestion and syncs", () => {
    expect(say({ wording: "ingestion_failed", filename: "a.pdf", error_message: "Empty" })).toBe(
      "“a.pdf” failed to ingest: Empty",
    );
    expect(
      say({
        wording: "sync_completed",
        collection_name: "Handbook",
        ingested: "3",
        updated: "1",
        skipped: "0",
        removed: "0",
        failed: "2",
      }),
    ).toBe("Sync of “Handbook” finished: 3 ingested, 1 updated, 0 skipped, 0 removed, 2 failed.");
    expect(say({ wording: "sync_failed", collection_name: "", error: "Refused" })).toBe(
      "Sync of a source with no collection failed: Refused",
    );
    expect(say({ wording: "sync_failed", collection_name: "Handbook", error: "Refused" })).toBe(
      "Sync of “Handbook” failed: Refused",
    );
  });

  it("words pages changing version and owner", () => {
    expect(
      say({ wording: "artifact_version_published", artifact_title: "Board", version: "4" }),
    ).toBe("“Board” has a new version (v4).");
    expect(say({ wording: "artifact_owner_given", by_name: "Ann", title: "Board" })).toBe(
      "Ann made you the owner of Board. Its data stays hidden from others until you confirm it.",
    );
    expect(
      say({
        wording: "artifact_owner_taken",
        by_name: "Ann",
        title: "Board",
        new_owner_name: "Bo",
      }),
    ).toBe("Ann made Bo the owner of Board.");
  });

  it("words MCP servers going down and coming back", () => {
    expect(say({ wording: "mcp_server_down", server_name: "Linear" })).toContain(
      "The MCP server Linear stopped answering.",
    );
    expect(say({ wording: "mcp_server_recovered", server_name: "Linear" })).toBe(
      "The MCP server Linear is answering again.",
    );
  });

  it("words eval suites, their verdicts and each threshold reason", () => {
    expect(
      say({
        wording: "eval_suite_reevaluated",
        suite_name: "Refunds",
        agent_name: "Clerk",
        previous_verdict: "failed",
        status: "something_new",
      }),
    ).toBe("Refunds on Clerk: failed → something_new after review. Promotion requires a person.");
    const reasons = [
      { code: "pass_rate_below", value: 0.4, limit: 0.8 },
      { code: "nothing_graded" },
      { code: "regressions", value: 1 },
      { code: "cost_per_pass_rise", value: 0.5 },
      { code: "cost_per_pass_rise", value: 0, detail: "zero_baseline" },
      { code: "p95_rise", value: 0.25 },
      { code: "p95_rise", detail: "zero_baseline" },
      { code: "ungraded", value: 2 },
      { code: "incomplete", value: 1 },
      { code: "crashed", value: 3 },
      { code: "invalid_comparison" },
    ];
    expect(
      say({
        wording: "eval_suite_failed",
        suite_name: "Refunds",
        agent_name: "Clerk",
        version: "7",
        status: "failed",
        reasons: JSON.stringify(reasons),
        cases: "'Where is it?'",
        more_cases: "2",
      }),
    ).toBe(
      "Refunds failed on Clerk v7: pass rate 40% is below 80%; no case could be graded; " +
        "1 case breaks reproducibly; cost per passed case rose 50%; cost per passed case rose " +
        "from zero, exceeding every percentage ceiling; p95 latency rose 25%; p95 latency rose " +
        "from zero, exceeding every percentage ceiling; 2 cases nothing grades; 1 case the " +
        "provider or a scorer failed on; the agent's run failed on 3 cases; the comparison is " +
        "invalid. Failing: 'Where is it?' and 2 more.",
    );
    expect(
      say({
        wording: "eval_suite_failed",
        suite_name: "Refunds",
        agent_name: "Clerk",
        status: "inconclusive",
        reasons: "[]",
        cases: "'Where is it?'",
      }),
    ).toBe("Refunds could not decide on Clerk: below its threshold. Undecided: 'Where is it?'.");
    expect(
      say({
        wording: "eval_suite_failed",
        suite_name: "Refunds",
        agent_name: "Clerk",
        status: "passed",
        reasons: "[]",
      }),
    ).toBe("Refunds could not decide on Clerk: below its threshold.");
    for (const reasons of ["not json", "{}"])
      expect(say({ wording: "eval_suite_failed", reasons })).toBeNull();
  });

  it("words a promotion past a gate and a shared change", () => {
    expect(
      say({
        wording: "promotion_overridden",
        version: "3",
        agent_name: "Clerk",
        environment_name: "production",
        suite_names: "Refunds, Tone",
        reason: "Hotfix",
      }),
    ).toBe("v3 of Clerk went to production without passing Refunds, Tone: Hotfix");
    expect(
      say({ wording: "shared_change_applied", kind: "context", name: "FAQ", agent_name: "Clerk" }),
    ).toBe("A change to the context file FAQ went live for Clerk");
    expect(say({ wording: "shared_change_applied", kind: "skill", agent_name: "Clerk" })).toBe(
      "A change to a skill it reads went live for Clerk",
    );
  });

  it("words administration notices, and an action it has no sentence for by its name", () => {
    expect(say({ wording: "security_event", action: "secret.rotated" }, polish)).toBe(
      "Zrotowano sekret w vault.",
    );
    expect(say({ wording: "security_event", action: "secret.dropbox_revocation_failed" })).toBe(
      "Dropbox did not revoke an authorization AgenticOS stopped using. Disconnect the app under Connected apps in that Dropbox account.",
    );
    expect(say({ wording: "security_event", action: "admin.unknown" })).toBe(
      "A privileged action was recorded: admin.unknown",
    );
    expect(say({ wording: "security_event", action: "admin.user.email_confirmation" })).toBe(
      "An administrator changed whether a user's email address is confirmed.",
    );
    expect(
      say({ wording: "security_event", action: "admin.user.email_confirmation" }, polish),
    ).toBe("Administrator zmienił, czy adres e-mail użytkownika jest potwierdzony.");
    expect(
      say({ wording: "background_task_paused", kind: "ingest", reason: "it kept failing" }),
    ).toBe(
      "Background jobs of the kind ingest are paused: it kept failing. Resume them on the " +
        "Background jobs page once the cause is fixed.",
    );
    expect(
      say({
        wording: "background_task_paused",
        kind: "ingest",
        organization_name: "Acme",
        reason: "it kept failing",
      }),
    ).toContain("are paused for Acme: it kept failing.");
    expect(say({ wording: "configuration_changed" })).toBe(
      "The deployment's settings were updated.",
    );
    expect(
      say({
        wording: "configuration_changed",
        actor_name: "Ada Admin",
        fields: "maintenance mode",
      }),
    ).toBe("Ada Admin changed the deployment's settings: maintenance mode.");
    expect(say({ wording: "usage_report", org_name: "Acme" })).toBe("Usage report for Acme");
    expect(say({ wording: "agent_usage_report", agent_name: "Clerk" })).toBe(
      "Usage report for Clerk",
    );
    expect(say({ wording: "coalesced", coalesced: "configuration_changed" })).toContain(
      "changed more times in one minute",
    );
    expect(say({ wording: "coalesced", coalesced: "something_new" })).toBeNull();
  });

  it("words a log alert over minutes or hours", () => {
    const alert = { wording: "workflow_log_alert", rule_name: "Errors", workflow_name: "Intake" };
    expect(say({ ...alert, count: "1", window_minutes: "15" })).toBe(
      "Errors: 1 occurrence in the log of Intake in the last 15 minutes.",
    );
    expect(say({ ...alert, count: "4", window_minutes: "180" }, polish)).toBe(
      "Errors: 4 wystąpienia w logu Intake w ciągu ostatnich 3 godzin.",
    );
  });

  it("names the agent and the workflow a question waits in", () => {
    const asked = { wording: "workflow_question", agent_name: "Scorer", workflow_name: "Leads" };
    expect(say(asked)).toBe("Scorer asks you a question in Leads");
    expect(say(asked, polish)).toBe("Scorer zadaje Ci pytanie w przepływie Leads");
  });

  it("keeps the English summary for a wording it does not know", () => {
    expect(say({ wording: "something_new" })).toBeNull();
  });
});

describe("every locale", () => {
  const rows: Record<string, string>[] = [
    { wording: "routine_blocked", routine_detail: "trigger_auto_stopped", failures: "2" },
    { wording: "routine_budget_paused", routine_kind: "watch", limit: "5", spent: "5" },
    { wording: "routine_access_expanded", sources: "Drive" },
    { wording: "suggestions_ready", count: "3" },
    { wording: "briefing", count: "1" },
    { wording: "morning", findings: "1", finished: "3", waiting: "2", problems: "1", learned: "4" },
    { wording: "sync_failed", collection_name: "", error: "x" },
    { wording: "conversation_shared", shared_by: "Ann", conversation_title: "Q3" },
    { wording: "mentioned", mentioned_by: "Ann", conversation_title: "Q3" },
    { wording: "workflow_question", agent_name: "Scorer", workflow_name: "Leads" },
    { wording: "shared_change_applied", kind: "context", name: "FAQ", agent_name: "Clerk" },
    { wording: "background_task_paused", kind: "k", organization_name: "Acme", reason: "r" },
    {
      wording: "workflow_log_alert",
      rule_name: "R",
      count: "2",
      workflow_name: "W",
      window_minutes: "60",
    },
    {
      wording: "eval_suite_failed",
      suite_name: "S",
      agent_name: "A",
      version: "1",
      status: "failed",
      reasons: JSON.stringify([
        { code: "pass_rate_below", value: 0.5, limit: 0.9 },
        { code: "pass_rate_below", value: 0.5 },
      ]),
      cases: "'q'",
      more_cases: "0",
    },
  ];

  it.each([
    ["de", de],
    ["pl", pl],
    ["tr", tr],
    ["fr", fr],
    ["nl", nl],
  ])("%s words each sentence without falling back to its key", (locale, messages) => {
    const t = translator(locale, { ...en, ...messages });
    for (const row of rows) {
      const said = wordedSummary(row, t);
      expect(said).toBeTruthy();
      expect(said).not.toContain("notifications.");
      expect(said).not.toContain("{");
    }
  });
});

it("says a limit below a cent as it is", () => {
  expect(usd("0.0005")).toBe("$0.0005");
  expect(usd("20")).toBe("$20.00");
});
