import { describe, expect, it } from "vitest";

import { gitHubAddress } from "@/lib/skill-github-api";

describe("gitHubAddress", () => {
  it("points at the exact commit, whatever the folder is called", () => {
    const sha = "a".repeat(40);
    expect(gitHubAddress("tree", "octo/skills", sha, "")).toBe(
      `https://github.com/octo/skills/tree/${sha}`,
    );
    expect(gitHubAddress("blob", "octo/skills", sha, "a b/50%#?.md")).toBe(
      `https://github.com/octo/skills/blob/${sha}/a%20b/50%25%23%3F.md`,
    );
  });
});
