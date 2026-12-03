import { describe, expect, it } from "vitest";
import {
  checkCompanyName,
  COMPANY_MAX,
  QUICK_ROLES,
  quickStepFrom,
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
