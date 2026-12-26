import { expect, it } from "vitest";

import { skillSteps } from "./skill-steps";

it("reads the first numbered steps as plain words, outside code and nested lists", () => {
  expect(
    skillSteps(
      "# Review\n\n```\n1. not a step\n```\n1. Check **both** parties\n   1. nested\n2) Open [the table](/t)\n3. Use `query`\n4. Four\n5. Five",
    ),
  ).toEqual(["Check both parties", "Open the table", "Use query", "Four"]);
  expect(skillSteps("Just prose.")).toEqual([]);
});
