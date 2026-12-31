import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { PlatformWorkHint } from "./platform-work-hint";
import type { Period } from "@/lib/dashboard/period";

const PERIOD: Period = { preset: "7d", from: "2026-12-14", to: "2026-12-20" };

it.each([
  [undefined, "/runs?tab=spend&by=platform&period=7d"],
  ["group-1", "/runs?group=group-1&tab=spend&by=platform&period=7d"],
])("explains platform work and leads to its kinds, for the group %s", (groupId, href) => {
  render(<PlatformWorkHint period={PERIOD} groupId={groupId} />);

  expect(screen.getByText(/^Platform work is counted apart from the cost\./)).toHaveTextContent(
    /count as platform work too\. See platform work by kind\.$/,
  );
  expect(screen.getByRole("link", { name: "See platform work by kind" })).toHaveAttribute(
    "href",
    href,
  );
});
