import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { CONSOLE_CONTRACT } from "@/lib/console-contract";

import { askSettings, keptSettings } from "./settings";

const server = { contract: CONSOLE_CONTRACT, config: { apiUrl: "https://api.acme.test" } };
const branding = { product_name: "Acme" };
let answers: Record<string, () => Response>;

beforeEach(() => {
  window.localStorage.clear();
  answers = {
    "/api/public/console": () => Response.json(server),
    "/api/branding": () => Response.json(branding),
  };
  vi.stubGlobal("fetch", (path: string) => Promise.resolve(answers[path]!()));
});

afterEach(() => vi.unstubAllGlobals());

it("keeps what the server sent for the next start", async () => {
  expect(keptSettings()).toBeNull();
  const asked = await askSettings();
  expect(asked).toEqual({ console: server, branding, changed: false });
  expect(keptSettings()).toEqual(asked);
});

it("says when the page was written with older settings", async () => {
  answers["/api/public/console"] = () =>
    Response.json(server, { headers: { "x-agenticos-changed": "1" } });
  expect((await askSettings()).changed).toBe(true);
});

it("does not start from settings of a server it cannot talk to", async () => {
  answers["/api/public/console"] = () => Response.json({ ...server, contract: -1 });
  expect((await askSettings()).console).toBeNull();
  expect(keptSettings()).toBeNull();
});

it("knows a server from before the packaged console", async () => {
  answers["/api/public/console"] = () => new Response(null, { status: 404 });
  expect((await askSettings()).console).toBeNull();
});

it("fails on a server error and leaves the kept settings alone", async () => {
  const kept = await askSettings();
  answers["/api/branding"] = () => new Response(null, { status: 502 });
  await expect(askSettings()).rejects.toThrow("502");
  expect(keptSettings()).toEqual(kept);
});
