import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import type { Period } from "@/lib/dashboard/period";
import { useOrgStore } from "@/stores";
import { Perm } from "@/types/permissions";

import { SpendPartsHelp } from "./spend-parts-help";

const can = vi.fn();
vi.mock("@/hooks", () => ({ usePermissions: () => ({ can }) }));

const PERIOD: Period = { preset: "30d", from: "2026-12-01", to: "2026-12-28" };

async function open(groupId?: string) {
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <SpendPartsHelp period={PERIOD} groupId={groupId} />
    </NextIntlClientProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "What each part of the spend is" }));
  return within(await screen.findByRole("list")).getAllByRole("listitem");
}

beforeEach(() => {
  can.mockReset().mockReturnValue(true);
  useOrgStore.setState({ activeOrgId: "org-1" });
});

describe("what each part of the spend is", () => {
  it("explains every part and links the page that lists or limits it", async () => {
    const parts = await open();

    expect(parts.map((part) => part.textContent?.split(" ").slice(0, 2).join(" "))).toEqual([
      "Agent work",
      "Evals run",
      "Improvements are",
      "Platform work",
      "Indexing prepares",
    ]);
    const hrefs = parts.map((part) =>
      within(part)
        .getAllByRole("link")
        .map((link) => link.getAttribute("href")),
    );
    expect(hrefs[0]![0]).toContain("tab=spend");
    expect(hrefs[1]![0]).toContain("source=evaluation");
    expect(hrefs[2]![0]).toContain("source=system");
    expect(hrefs[2]![1]).toBe("/orgs/org-1/members?tab=assistant");
    expect(hrefs[3]![0]).toContain("by=platform");
    expect(hrefs[4]![0]).toContain("type=embedding");
  });

  it("names the page with the limits without a link for a reader who cannot open it", async () => {
    can.mockImplementation((perm: string) => perm === Perm.runsView);
    await open();

    expect(screen.getByText(/AI & services/)).toBeVisible();
    expect(screen.queryByRole("link", { name: "AI & services" })).toBeNull();
  });

  it("keeps the group, whose spend has no indexing", async () => {
    const parts = await open("group-1");

    expect(parts).toHaveLength(4);
    expect(within(parts[0]!).getByRole("link").getAttribute("href")).toContain("group-1");
  });
});
