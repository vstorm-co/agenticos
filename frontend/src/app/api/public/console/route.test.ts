import { expect, it } from "vitest";

import { speaksTo } from "@/lib/console-contract";
import { readPublicConfig } from "@/lib/public-config";

import { GET } from "./route";

it("answers what a packaged console needs before its first screen, and is never cached", async () => {
  const response = GET();
  const start: unknown = await response.json();
  expect(response.headers.get("Cache-Control")).toBe("no-store");
  expect(speaksTo(start) && start.config).toEqual(
    JSON.parse(JSON.stringify(readPublicConfig(process.env))),
  );
});
