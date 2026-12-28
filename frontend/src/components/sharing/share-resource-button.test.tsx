import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";

import messages from "../../../messages/en.json";
import { DropdownMenuItem } from "@/components/ui";
import { ShareResourceButton } from "./share-resource-button";

vi.mock("./sharing-panel", () => ({
  SharingPanel: (props: { resourceType: string; resourceId: string; canManage: boolean }) => (
    <p>
      panel for {props.resourceType} {props.resourceId} {props.canManage ? "managed" : "read-only"}
    </p>
  ),
}));

/** Share, on a resource that already exists - the panel the agent page opens. */
describe("ShareResourceButton", () => {
  it("opens a read-only panel from the combined phone menu", async () => {
    render(
      <ShareResourceButton
        resourceType="skill"
        resourceId="s1"
        name="checklist"
        canManage={false}
        phoneActions={<DropdownMenuItem>Open full page</DropdownMenuItem>}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "More actions for checklist" }));
    expect(screen.getByRole("menuitem", { name: "Open full page" })).toBeVisible();
    await user.click(screen.getByRole("menuitem", { name: "Share" }));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Share checklist" })).toHaveTextContent(
      "panel for skill s1 read-only",
    );
  });

  it("opens the sharing panel for the resource it names", async () => {
    render(
      <NextIntlClientProvider locale="en" messages={messages}>
        <ShareResourceButton
          resourceType="skill"
          resourceId="s1"
          name="checklist"
          canManage
          compact
        />
      </NextIntlClientProvider>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Share" }));

    expect(screen.getByRole("dialog", { name: "Share checklist" })).toBeVisible();
    expect(screen.getByText("panel for skill s1 managed")).toBeVisible();
  });
});
