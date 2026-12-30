import { readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { ROUTES } from "./constants";

/** Every address that a page answers, without the page that says "Page not found". */
const PAGES = readdirSync("src/app/[locale]", { recursive: true, encoding: "utf8" })
  .filter((file) => /(^|\/)page\.tsx$/.test(file) && !file.includes("[...missing]"))
  .map((file) => {
    const segments = file
      .split("/")
      .slice(0, -1)
      .filter((segment) => !segment.startsWith("("))
      .map((segment) => (segment.startsWith("[...") ? ".+" : segment.replace(/^\[.+\]$/, "[^/]+")));
    return new RegExp(`^/${segments.join("/")}$`);
  });

/**
 * The app's own URLs.
 *
 * Every link in the product comes from here, which is what keeps a renamed page
 * from leaving dead links behind. The builders are the part worth asserting: a
 * missing slash produces `/orgsx/members`, and nothing in a click-through would
 * say so before somebody hit a 404.
 */
describe("ROUTES", () => {
  it("builds every parameterised route from its id", () => {
    expect(ROUTES.AGENT_DETAIL("a1")).toBe("/agents/a1");
    expect(ROUTES.RAG_DETAIL("kb1")).toBe("/rag/kb1");
    expect(ROUTES.ORG_MEMBERS("o1")).toBe("/orgs/o1/members");
    expect(ROUTES.ORG_ROLES("o1")).toBe("/orgs/o1/roles");
    expect(ROUTES.ORG_SETTINGS("o1")).toBe("/orgs/o1/members?tab=governance");
    expect(ROUTES.WORKFLOW_DETAIL("wf-1")).toBe("/workflows/wf-1");
    expect(ROUTES.WORKFLOW_RUNS("wf-1")).toBe("/workflows/wf-1/runs");
    expect(ROUTES.WORKFLOW_RUN_DETAIL("wf-1", "run-9")).toBe("/workflows/wf-1/runs/run-9");
    expect(ROUTES.ORG_GROUPS("o1")).toBe("/orgs/o1/groups");
    expect(ROUTES.ORG_DIRECTORY("o1")).toBe("/orgs/o1/directory");
    expect(ROUTES.SKILL_IMPROVE_FROM_RUN("s1", "run-9")).toBe(
      "/skills/s1/improve/new?from_run=run-9",
    );
  });

  it("nests each parameterised route under the listing it belongs to", () => {
    // Which is what makes the sidebar's active-route matching work: opening one
    // agent has to keep Agents highlighted.
    expect(ROUTES.AGENT_DETAIL("a1").startsWith(`${ROUTES.AGENTS}/`)).toBe(true);
    expect(ROUTES.RAG_DETAIL("kb1").startsWith(`${ROUTES.RAG}/`)).toBe(true);
    expect(ROUTES.ORG_MEMBERS("o1").startsWith(`${ROUTES.ORGS}/`)).toBe(true);
    expect(ROUTES.WORKFLOW_DETAIL("wf-1").startsWith(`${ROUTES.WORKFLOWS}/`)).toBe(true);
    expect(
      ROUTES.SKILL_IMPROVE_FROM_RUN("s1", "r").startsWith(`${ROUTES.SKILL_DETAIL("s1")}/`),
    ).toBe(true);
  });

  it("names only addresses that a page answers", () => {
    const build = (route: string | ((...ids: string[]) => string)) =>
      typeof route === "string" ? route : route("one", "two");

    const lost = Object.entries(ROUTES).filter(([, route]) => {
      const [path] = build(route).split("?");
      return !PAGES.some((page) => page.test(path!));
    });

    expect(PAGES.length).toBeGreaterThan(50);
    expect(lost.map(([name]) => name)).toEqual([]);
  });

  it("gives every static route an absolute path", () => {
    for (const [name, value] of Object.entries(ROUTES)) {
      if (typeof value !== "string") continue;
      expect(value.startsWith("/"), name).toBe(true);
    }
  });
});
