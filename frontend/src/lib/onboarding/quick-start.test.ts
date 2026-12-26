import { describe, expect, it } from "vitest";
import {
  checkCompanyName,
  checkPersonName,
  COMPANY_MAX,
  offeredRoles,
  PERSON_NAME_MAX,
  QUICK_ROLES,
  quickChapterOf,
  quickStepFrom,
  quickStepsFor,
  roleFromNavigation,
  roleNavigation,
} from "./quick-start";

describe("checkCompanyName", () => {
  it("accepts a name and collapses its whitespace", () => {
    expect(checkCompanyName("  Northwind \n  Labs ")).toEqual({ ok: true, name: "Northwind Labs" });
  });

  it("accepts a name in any script, and digits", () => {
    expect(checkCompanyName("Łódź Ćwiczenia")).toEqual({ ok: true, name: "Łódź Ćwiczenia" });
    expect(checkCompanyName("株式会社")).toEqual({ ok: true, name: "株式会社" });
    expect(checkCompanyName("3M")).toEqual({ ok: true, name: "3M" });
  });

  it.each([
    ["", "empty"],
    ["   ", "empty"],
    ["A", "short"],
    ["!!!", "symbols"],
    ["anna@northwind.com", "email"],
    ["https://northwind.com", "url"],
    ["www.northwind.com", "url"],
  ])("refuses %j as %s", (raw, problem) => {
    expect(checkCompanyName(raw)).toMatchObject({ ok: false, problem });
  });

  it("refuses a paste over the limit and says how long it was", () => {
    expect(checkCompanyName("x".repeat(5000))).toEqual({
      ok: false,
      problem: "long",
      length: 5000,
    });
  });

  it("counts characters, not UTF-16 units, at the limit", () => {
    expect(checkCompanyName("😀".repeat(COMPANY_MAX - 1) + "a")).toMatchObject({ ok: true });
    expect(checkCompanyName("a".repeat(COMPANY_MAX + 1))).toMatchObject({ problem: "long" });
  });
});

describe("checkPersonName", () => {
  it("accepts a name in any script and collapses its whitespace", () => {
    expect(checkPersonName("  Ada \n  Lovelace ")).toEqual({ ok: true, name: "Ada Lovelace" });
    expect(checkPersonName("Łucja")).toEqual({ ok: true, name: "Łucja" });
    expect(checkPersonName("李")).toEqual({ ok: true, name: "李" });
  });

  it.each([
    ["", "empty"],
    ["   ", "empty"],
    ["1234", "letters"],
    ["ada@northwind.com", "email"],
    ["https://ada.dev", "url"],
  ])("refuses %j as %s", (raw, problem) => {
    expect(checkPersonName(raw)).toMatchObject({ ok: false, problem });
  });

  it("refuses a name over the server's limit and says how long it was", () => {
    expect(checkPersonName("a".repeat(PERSON_NAME_MAX))).toMatchObject({ ok: true });
    expect(checkPersonName("a".repeat(PERSON_NAME_MAX + 1))).toEqual({
      ok: false,
      problem: "long",
      length: PERSON_NAME_MAX + 1,
    });
  });
});

describe("offeredRoles", () => {
  it("offers each role only to someone who may do it", () => {
    expect(offeredRoles({ build: true, administer: true })).toEqual(QUICK_ROLES);
    expect(offeredRoles({ build: true, administer: false })).toEqual(["use", "build"]);
    expect(offeredRoles({ build: false, administer: false })).toEqual(["use"]);
  });
});

describe("quickStepFrom", () => {
  it("reads only the quick steps", () => {
    expect(quickStepFrom("quick.tools")).toBe("tools");
    expect(quickStepFrom("tools")).toBeNull();
    expect(quickStepFrom(null)).toBeNull();
  });
});

describe("roleNavigation", () => {
  const allowed = ["dashboard", "chat", "agents", "workflows", "inbox"];

  it("keeps the organization's default for builders", () => {
    expect(roleNavigation("build", allowed)).toBeNull();
  });

  it("gives administrators everything offered", () => {
    expect(roleNavigation("administer", allowed)).toEqual(allowed);
  });

  it("gives people who use agents only what they use, and nothing not offered", () => {
    expect(roleNavigation("use", allowed)).toEqual(["dashboard", "chat", "inbox"]);
  });
});

describe("roleFromNavigation", () => {
  const allowed = ["dashboard", "chat", "agents", "workflows", "inbox"];

  it.each(QUICK_ROLES)("reads back the navigation %s saved", (role) => {
    expect(roleFromNavigation(roleNavigation(role, allowed), allowed)).toBe(role);
  });

  it("reads no saved navigation as the organization's default, which builders keep", () => {
    expect(roleFromNavigation(undefined, allowed)).toBe("build");
  });

  it("reads the whole list in any order as administering", () => {
    expect(roleFromNavigation([...allowed].reverse(), allowed)).toBe("administer");
  });

  it("reads a list somebody narrowed by hand as using agents", () => {
    expect(roleFromNavigation(["chat", "agents"], allowed)).toBe("use");
  });

  it("reads using agents when the organization offers nothing more than that", () => {
    const narrow = ["dashboard", "chat", "inbox"];
    expect(roleFromNavigation(roleNavigation("use", narrow), narrow)).toBe("use");
  });
});

describe("quickStepsFor", () => {
  const all = { deployment: true, organization: true, invite: true, personal: false };

  it("lets the deployment's owner change every chapter", () => {
    expect(quickStepsFor(all)).toEqual([
      "usage",
      "company",
      "access",
      "mfa",
      "landing",
      "ai",
      "tools",
      "team",
      "language",
      "name",
      "job",
      "work",
      "hours",
      "role",
    ]);
  });

  it("leaves an owner alone nothing a company needs", () => {
    expect(quickStepsFor({ ...all, personal: true })).toEqual([
      "usage",
      "ai",
      "tools",
      "language",
      "name",
      "job",
      "work",
      "hours",
      "role",
    ]);
  });

  it("keeps the deployment to its owner and the team to whoever may invite", () => {
    const steps = quickStepsFor({ ...all, deployment: false, invite: false });
    expect(steps.slice(0, 3)).toEqual(["ai", "tools", "language"]);
  });

  it("leaves everybody else their own answers", () => {
    expect(
      quickStepsFor({ deployment: false, organization: false, invite: false, personal: false }),
    ).toEqual(["language", "name", "job", "work", "hours", "role"]);
  });
});

describe("quickStepFrom", () => {
  it("reads a step from the address and nothing else", () => {
    expect(quickStepFrom("quick.access")).toBe("access");
    expect(quickStepFrom("quick.task")).toBeNull();
    expect(quickStepFrom("first.task")).toBeNull();
    expect(quickStepFrom(null)).toBeNull();
    expect(quickChapterOf("access")).toBe("deployment");
  });
});
