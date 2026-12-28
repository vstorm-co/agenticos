import { expect, it } from "vitest";
import type { Notification } from "@/lib/notifications-api";
import { notificationSummary } from "./notification-summary";

const t = (key: string, values?: Record<string, string | number>) =>
  values ? `${key}(${Object.values(values).join(",")})` : key;
const stop = (key: string) => `stop:${key}`;
const AGENT = {
  id: "a1",
  slug: "refunds",
  name: "Refund desk",
  has_avatar: false,
  avatar_color: null,
};

function row(event_type: string, outcome: Notification["outcome"], agent = AGENT): Notification {
  return {
    id: "n1",
    event_type,
    summary: "server summary",
    context_url: null,
    read_at: null,
    created_at: "2026-10-26T10:00:00Z",
    agent,
    outcome,
  };
}

it("words a finished improvement with its reason, without internal codes", () => {
  expect(
    notificationSummary(row("improvement_finished", { status: "ready", reason: null }), t, stop),
  ).toBe("outcome.improvement.ready(Refund desk)");
  expect(
    notificationSummary(
      row("improvement_finished", { status: "stopped", reason: "budget" }),
      t,
      stop,
    ),
  ).toBe("outcome.improvement.stopped(Refund desk) stop:budget");
  expect(
    notificationSummary(
      row("improvement_finished", { status: "failed", reason: "brand_new" }),
      t,
      stop,
    ),
  ).toBe("outcome.improvement.failed(Refund desk)");
  expect(
    notificationSummary(row("improvement_finished", { status: "stopped", reason: null }), t, stop),
  ).toBe("outcome.improvement.stopped(Refund desk)");
});

it("words finished tests and question writing", () => {
  expect(
    notificationSummary(
      row("eval_run_finished", { status: "budget_exceeded", reason: null }),
      t,
      stop,
    ),
  ).toBe("outcome.test.budget_exceeded");
  // Stopped at the price the person accepted, not at an agent's or organization's budget.
  expect(
    notificationSummary(
      row("eval_run_finished", { status: "budget_exceeded", reason: "quote" }),
      t,
      stop,
    ),
  ).toBe("outcome.test.quote");
  expect(
    notificationSummary(
      row("case_generation_finished", { status: "ready", reason: null }),
      t,
      stop,
    ),
  ).toBe("outcome.questions.ready");
});

it("keeps the server's summary for anything it cannot word", () => {
  for (const item of [
    row("improvement_finished", null),
    row("improvement_finished", { status: "accepted", reason: null }),
    { ...row("improvement_finished", { status: "ready", reason: null }), agent: null },
    row("eval_run_finished", { status: "running", reason: null }),
    row("case_generation_finished", { status: "running", reason: null }),
    row("approval_requested", { status: "pending", reason: null }),
  ])
    expect(notificationSummary(item, t, stop)).toBe("server summary");
});

it("says which step a session stopped at for a person, from its stage or its reason", () => {
  const waiting = (outcome: Partial<NonNullable<Notification["outcome"]>>) =>
    notificationSummary(
      row("improvement_finished", { status: "waiting", reason: null, ...outcome }),
      t,
      stop,
    );
  expect(waiting({ stage: "classifying" })).toBe(
    "outcome.improvement.waiting.understand(Refund desk)",
  );
  expect(waiting({ stage: "analyzing" })).toBe(
    "outcome.improvement.waiting.understand(Refund desk)",
  );
  expect(waiting({ stage: "filtering" })).toBe("outcome.improvement.waiting.changes(Refund desk)");
  expect(waiting({ reason: "filtering" })).toBe("outcome.improvement.waiting.changes(Refund desk)");
  expect(
    waiting({ reason: "filtering", next_step_blocked: { reason: "missing_holdout", needed: 2 } }),
  ).toBe("outcome.improvement.waiting.blocked(Refund desk,2)");
  expect(
    notificationSummary(
      row(
        "improvement_finished",
        { status: "waiting", reason: null, stage: "filtering" },
        {
          ...AGENT,
          name: "",
        },
      ),
      t,
      stop,
    ),
  ).toBe("server summary");
});

it("words an attempt that did not do better as finished, not stopped", () => {
  expect(
    notificationSummary(
      row("improvement_finished", { status: "stopped", reason: "no_change" }),
      t,
      stop,
    ),
  ).toBe("outcome.improvement.attemptFinished(Refund desk) stop:no_change");
});

it("words a session nobody took further, which closed on its own", () => {
  expect(
    notificationSummary(
      row("improvement_finished", { status: "stale", reason: "expired" }),
      t,
      stop,
    ),
  ).toBe("outcome.improvement.stopped(Refund desk) stop:expired");
});

function worded(event_type: string, params: Notification["params"]): Notification {
  return { ...row(event_type, null), params };
}

it("words an approval request and a budget stop from their values, in the reader's language", () => {
  expect(
    notificationSummary(worded("approval_requested", { agent_name: "Memory probe" }), t, stop),
  ).toBe("kind.approvalRequested(Memory probe)");
  expect(
    notificationSummary(
      worded("approval_requested", { agent_name: "Memory probe", workflow_name: "Inbound leads" }),
      t,
      stop,
    ),
  ).toBe("kind.approvalRequestedInWorkflow(Memory probe,Inbound leads)");
  expect(
    notificationSummary(
      worded("budget_exceeded", {
        agent_name: "Probe agent",
        scope: "agent",
        limit_usd: "0.0005",
        spent_usd: "0.0008",
      }),
      t,
      stop,
    ),
  ).toBe("kind.budgetExceeded(Probe agent,agent,,$0.0008,$0.0005)");
  expect(
    notificationSummary(
      worded("budget_warning", { group_name: "Sales", share: "82", limit: "100.00" }),
      t,
      stop,
    ),
  ).toBe("kind.budgetWarning(Sales,82,$100.00)");
});

it("names the department whose budget stopped a run", () => {
  expect(
    notificationSummary(
      worded("budget_exceeded", {
        agent_name: "Probe",
        scope: "group",
        subject: "Sales",
        limit_usd: "10",
        spent_usd: "10.02",
      }),
      t,
      stop,
    ),
  ).toBe("kind.budgetExceeded(Probe,department,Sales,$10.02,$10.00)");
});

it("shows a limit to the cent, and below a cent to the place spend is shown at", () => {
  const stopped = (limit: string) =>
    notificationSummary(
      worded("budget_exceeded", {
        agent_name: "Probe",
        scope: "organization",
        limit_usd: limit,
        spent_usd: "20.01",
      }),
      t,
      stop,
    );
  expect(stopped("20")).toBe("kind.budgetExceeded(Probe,organization,,$20.01,$20.00)");
  expect(stopped("0.004")).toBe("kind.budgetExceeded(Probe,organization,,$20.01,$0.0040)");
});

it("keeps the server's sentence where it kept no values, or for a kind the console does not word", () => {
  expect(notificationSummary(worded("budget_exceeded", null), t, stop)).toBe("server summary");
  expect(notificationSummary(worded("run_failed", { agent_name: "Probe" }), t, stop)).toBe(
    "server summary",
  );
});

it("words a budget's spend in the one money reading, cents above a cent", () => {
  expect(
    notificationSummary(
      worded("budget_exceeded", {
        agent_name: "Probe",
        scope: "agent",
        limit_usd: "0.01",
        spent_usd: "0.0101",
      }),
      t,
      stop,
    ),
  ).toBe("kind.budgetExceeded(Probe,agent,,$0.01,$0.01)");
});

it("words a workflow step's approval request from its title", () => {
  expect(
    notificationSummary(
      worded("workflow_notification", { approval_title: "Send the refund?" }),
      t,
      stop,
    ),
  ).toBe("kind.workflowApproval(Send the refund?)");
});

it("words a row by the wording the server named, and keeps the summary for one it does not know", () => {
  const worded = (params: Record<string, string>) =>
    notificationSummary({ ...row("run_failed", null), wording_params: params }, t, stop);
  expect(worded({ wording: "run_completed", agent_name: "Refund desk" })).toBe(
    "kind.runCompleted(Refund desk)",
  );
  expect(worded({ wording: "something_new" })).toBe("server summary");
});

it("names the criteria an attempt moved when no whole question flipped", () => {
  const criteria = [
    { name: "length", graded: 40, before: 40, after: 30, direction: "worse" as const },
    { name: "price break", graded: 40, before: 9, after: 40, direction: "better" as const },
  ];
  expect(
    notificationSummary(
      row("improvement_finished", { status: "stopped", reason: "criteria_worse", criteria }),
      t,
      stop,
    ),
  ).toBe(
    "outcome.improvement.attemptFinished(Refund desk) stop:criteria_worse " +
      "outcome.improvement.criteria(outcome.improvement.criterion(price break,40,9,40,better)," +
      "outcome.improvement.criterion(length,40,40,30,worse))",
  );
  expect(
    notificationSummary(
      row("improvement_finished", { status: "ready", reason: null, criteria: [criteria[1]!] }),
      t,
      stop,
    ),
  ).toBe(
    "outcome.improvement.ready(Refund desk) outcome.improvement.criteria(" +
      "outcome.improvement.criterion(price break,40,9,40,better),none)",
  );
});

it("keeps equal criterion names distinct across scorer namespaces", () => {
  const criteria = [
    {
      name: "Validity",
      scorer: "judge",
      graded: 3,
      before: 1,
      after: 2,
      direction: "better" as const,
    },
    {
      name: "Validity",
      scorer: "check",
      graded: 3,
      before: 3,
      after: 2,
      direction: "worse" as const,
    },
  ];
  const summary = notificationSummary(
    row("improvement_finished", { status: "ready", reason: null, criteria }),
    t,
    stop,
  );
  expect(summary).toContain("Validity [judge]");
  expect(summary).toContain("Validity [check]");
});

it("keeps a scorer-qualified label when its duplicate was omitted from the notification", () => {
  const criteria = [
    {
      name: "Validity",
      scorer: "check",
      display_name: "Validity [check]",
      graded: 3,
      before: 3,
      after: 2,
      direction: "worse" as const,
    },
  ];
  const summary = notificationSummary(
    row("improvement_finished", { status: "ready", reason: null, criteria }),
    t,
    stop,
  );
  expect(summary).toContain("Validity [check]");
});

it("formats a budget notice from its own frozen quote while preserving legacy USD rows", () => {
  const item: Notification = {
    ...row("budget_exceeded", null),
    params: {
      agent_name: "Agent",
      scope: "agent",
      limit_usd: "25",
      spent_usd: "26",
    },
    reporting_quote: { currency: "PLN", units_per_usd: "4" },
  };
  expect(notificationSummary(item, t, stop)).toContain("PLN 104.00,PLN 100.00");
  expect(notificationSummary({ ...item, reporting_quote: null }, t, stop)).toContain(
    "$26.00,$25.00",
  );
  expect(
    notificationSummary(
      { ...item, reporting_quote: { currency: "PLN", units_per_usd: null } },
      t,
      stop,
    ),
  ).toContain("—,—");
  const routine: Notification = {
    ...item,
    params: null,
    wording_params: {
      wording: "routine_budget_paused",
      routine_name: "Digest",
      routine_kind: "trigger",
      limit: "25",
      spent: "26",
    },
  };
  expect(notificationSummary(routine, t, stop, "pl")).toContain("100,00");
  expect(notificationSummary(routine, t, stop, "pl")).toContain("104,00");
});

it("shows a digest's total as kept in the reporting currency, converting only a stored dollar one", () => {
  const digest: Notification = {
    ...row("housekeeping_digest", null),
    params: null,
    reporting_quote: { currency: "EUR", units_per_usd: "0.92" },
    wording_params: {
      wording: "housekeeping_digest",
      org_name: "Acme",
      count: "3",
      saving: "30.31",
      saving_reported: "27.90",
    },
  };
  expect(notificationSummary(digest, t, stop)).toMatch(/EUR\s27\.90/);
  const stored = { ...digest.wording_params! };
  delete stored.saving_reported;
  expect(notificationSummary({ ...digest, wording_params: stored }, t, stop)).toMatch(
    /EUR\s27\.89/,
  );
});

it("words the hourly breaker in the reader's language", async () => {
  const { createTranslator } = await import("next-intl");
  const en = (await import("../../messages/en.json")).default;
  const pl = (await import("../../messages/pl.json")).default;
  const values = { agent: "Probe", scope: "hour", department: "", spent: "$1.02", limit: "$1.00" };

  const english = createTranslator({ locale: "en", messages: en, namespace: "notifications" });
  const polish = createTranslator({ locale: "pl", messages: pl, namespace: "notifications" });

  expect(english("kind.budgetExceeded", values)).toContain("its hourly budget");
  expect(polish("kind.budgetExceeded", values)).toContain("godzinowy");
});

it("words a row whose kept values leave some out, with nothing where each was", () => {
  const empty = (kind: string) => notificationSummary(worded(kind, {}), t, stop);
  expect(empty("approval_requested")).toBe("kind.approvalRequested()");
  expect(empty("budget_exceeded")).toBe("kind.budgetExceeded(,,,$0.00,$0.00)");
  expect(empty("workflow_input_requested")).toBe("kind.workflowApproval()");
  expect(empty("budget_warning")).toBe("kind.budgetWarning(,,$0.00)");
});
