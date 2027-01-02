import { describe, expect, it } from "vitest";

import { DEFAULT_RUN_FILTERS, type RunFilters } from "./filter-params";
import { activityQuery, runListParams } from "./run-query";
import type { Period } from "@/lib/dashboard/period";

/**
 * Activity's rows, the count on its tab and the CSV file describe one set of runs, and
 * they are one set because all three are asked with what these functions build. So the
 * questions here are whether every filter reaches the wire, under the name the list and
 * the export routes share, and whether an unset one leaves nothing behind.
 */

const PERIOD: Period = { preset: "30d", from: "2026-07-16", to: "2026-08-14" };
const WINDOW = {
  started_from: "2026-07-16T00:00:00.000Z",
  started_to: "2026-08-14T23:59:59.999Z",
};

const NARROWED: RunFilters = {
  type: "runs",
  status: "failed",
  surface: "slack",
  source: "platform_work",
  work: "daily_briefing",
  rated: "down",
  userId: "user-7",
  groupId: "group-3",
  versionId: "ver-2",
  model: "gpt-4o-mini",
  modality: "voice",
  test: "hide",
};

describe("what Activity asks the server", () => {
  it("asks for the window alone when nothing is narrowed and platform work is shown", () => {
    expect(runListParams(undefined, activityQuery(DEFAULT_RUN_FILTERS, PERIOD, true))).toEqual(
      WINDOW,
    );
  });

  it("asks for platform work to be left out until it is shown", () => {
    expect(runListParams(undefined, activityQuery(DEFAULT_RUN_FILTERS, PERIOD, false))).toEqual({
      ...WINDOW,
      include_background: "false",
    });
  });

  it("carries every filter, in the names the list and the export share", () => {
    expect(runListParams("agent-1", activityQuery(NARROWED, PERIOD, false))).toEqual({
      ...WINDOW,
      agent_id: "agent-1",
      // Narrowed to one agent, what it did as a delegate is the only record of it.
      include_delegations: "true",
      status: "failed",
      surface: "slack",
      source: "platform_work",
      platform_work_kind: "daily_briefing",
      rated: "down",
      user_id: "user-7",
      group_id: "group-3",
      agent_version_id: "ver-2",
      model_label: "gpt-4o-mini",
      modality: "voice",
      test: "false",
      include_background: "false",
    });
  });

  it("leaves out one agent's delegated runs where the reader asked for that", () => {
    const query = activityQuery(DEFAULT_RUN_FILTERS, PERIOD, true, false);

    expect(runListParams("agent-1", query)).toEqual({ ...WINDOW, agent_id: "agent-1" });
  });

  it("sends the statuses a choice stands for", () => {
    const asked = (status: RunFilters["status"]) =>
      runListParams(undefined, activityQuery({ ...DEFAULT_RUN_FILTERS, status }, PERIOD, false));

    expect(asked("problems")).toMatchObject({
      status: "failed,budget_exceeded,guardrail_blocked,loop_stopped",
    });
    expect(asked("partial")).toMatchObject({ partial: "true" });
    expect(asked("whole")).toMatchObject({ status: "completed", partial: "false" });
    expect(asked("attention")).toMatchObject({
      status: "failed,budget_exceeded,guardrail_blocked,loop_stopped",
      partial: "true",
    });
  });

  it("asks for only the test runs as readily as for none of them", () => {
    const only = activityQuery({ ...DEFAULT_RUN_FILTERS, test: "only" }, PERIOD, false);

    expect(runListParams(undefined, only)).toMatchObject({ test: "true" });
  });
});
