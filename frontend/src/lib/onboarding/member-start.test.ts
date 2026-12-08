import { describe, expect, it } from "vitest";
import {
  memberPlan,
  memberPlanFrom,
  memberStepFrom,
  planParam,
  REPORTED_STEP,
  type MemberFacts,
} from "./member-start";

const settled: MemberFacts = {
  named: true,
  localeChosen: true,
  hasJob: true,
  hasWork: true,
  hasHours: true,
  roles: 1,
  answerable: true,
};

describe("memberPlan", () => {
  it("asks only the first task of someone whose account and workspace hold the rest", () => {
    expect(memberPlan(settled)).toEqual(["task"]);
  });

  it("asks every question a new account in a workspace without agents leaves open", () => {
    expect(
      memberPlan({
        named: false,
        localeChosen: false,
        hasJob: false,
        hasWork: false,
        hasHours: false,
        roles: 2,
        answerable: false,
      }),
    ).toEqual(["language", "name", "job", "work", "hours", "role", "ai", "task"]);
  });

  it("asks only what the profile does not already tell the agents", () => {
    expect(memberPlan({ ...settled, hasJob: false })).toEqual(["job", "task"]);
    expect(memberPlan({ ...settled, hasWork: false })).toEqual(["work", "task"]);
    expect(memberPlan({ ...settled, hasHours: false })).toEqual(["hours", "task"]);
  });

  it("asks the role only when there is a choice", () => {
    expect(memberPlan({ ...settled, roles: 2 })).toEqual(["role", "task"]);
    expect(memberPlan({ ...settled, roles: 0 })).toEqual(["task"]);
  });

  it("allows all remaining turns to be hidden by organization policy", () => {
    expect(
      memberPlan({ ...settled, answerable: false, hideModels: true, hideFirstTask: true }),
    ).toEqual([]);
  });

  it("adds the AI turn only when no agent can answer", () => {
    expect(memberPlan({ ...settled, answerable: false })).toEqual(["ai", "task"]);
  });
});

describe("memberStepFrom", () => {
  it("reads only the member's own steps", () => {
    expect(memberStepFrom("member.role")).toBe("role");
    expect(memberStepFrom("member.profile")).toBeNull();
    expect(memberStepFrom("quick.role")).toBeNull();
    expect(memberStepFrom(null)).toBeNull();
  });
});

describe("memberPlanFrom", () => {
  it("reads back a plan the address carried", () => {
    const plan = memberPlan({ ...settled, localeChosen: false, roles: 2 });
    expect(memberPlanFrom(planParam(plan))).toEqual(["language", "role", "task"]);
  });

  it("rechecks a carried plan against the current workspace policy", () => {
    expect(memberPlanFrom("language.ai.task", { hideModels: true, hideFirstTask: true })).toEqual([
      "language",
    ]);
    expect(memberPlanFrom("language", { hideFirstTask: true })).toEqual(["language"]);
  });

  it("refuses anything memberPlan could not have made", () => {
    expect(memberPlanFrom(null)).toBeNull();
    expect(memberPlanFrom("")).toBeNull();
    expect(memberPlanFrom("name.role")).toBeNull();
    expect(memberPlanFrom("name.admin.task")).toBeNull();
    expect(memberPlanFrom("task.task")).toBeNull();
  });

  it("puts the steps in the order they are asked", () => {
    expect(memberPlanFrom("task.role.hours.name.job")).toEqual([
      "name",
      "job",
      "hours",
      "role",
      "task",
    ]);
  });
});

describe("REPORTED_STEP", () => {
  it("reports each turn as a step the server already accepts", () => {
    expect(Object.values(REPORTED_STEP)).toEqual([
      "member.profile",
      "preferences.language",
      "member.profile",
      "member.profile",
      "member.profile",
      "member.welcome",
      "member.models",
      "member.task",
    ]);
  });
});
