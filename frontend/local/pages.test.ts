// @vitest-environment node
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { readFileSync } from "node:fs";

import { fontFaces } from "./fonts";
import { localPages } from "./pages";

const app = resolve(import.meta.dirname, "../src/app");

describe("the local screens", () => {
  const pages = localPages(resolve(app, "[locale]"));
  const patterns = pages.map(({ pattern }) => pattern);

  it("hold the ones a phone opens first", () => {
    expect(patterns).toEqual(expect.arrayContaining(["/chat", "/inbox", "/agents", "/settings"]));
  });

  it("leave the pages outside the dashboard to the server", () => {
    // Outside the dashboard: sign-in, setup and public pages.
    expect(patterns).not.toContain("/login");
    expect(patterns).not.toContain("/onboarding");
    expect(patterns.filter((pattern) => pattern.startsWith("/dev"))).toEqual([]);
  });

  it("name the layouts from the outside in", () => {
    const account = pages.find(({ pattern }) => pattern === "/settings/account");
    expect(account?.layouts.map(({ pattern }) => pattern)).toEqual(["/", "/settings"]);
  });

  it("put a named segment before a parameter", () => {
    expect(patterns.indexOf("/workflows/runs")).toBeLessThan(patterns.indexOf("/workflows/[id]"));
  });
});

it("reads every font the web declares", () => {
  const css = fontFaces(readFileSync(resolve(app, "layout.tsx"), "utf8"), app);
  expect(css.match(/@font-face/g)).toHaveLength(8);
  expect(css).not.toContain("undefined");
});
