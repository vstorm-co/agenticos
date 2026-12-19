import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { Button } from "@/components/ui/button";

import { SectionCard, SettingsRow, SettingsSection } from "./settings-section";

it("keeps destructive-action warnings visible before any help is opened", () => {
  render(
    <SettingsSection
      title="Delete account"
      description="This permanently removes your data."
      danger
    >
      <button>Delete</button>
    </SettingsSection>,
  );
  expect(screen.getByText("This permanently removes your data.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "More information" })).not.toBeInTheDocument();
});

it("offers contextual guidance in organization settings without hiding fields", async () => {
  render(
    <SettingsSection title="Preferences" description="How these settings work">
      <label>
        Required name
        <input required />
      </label>
    </SettingsSection>,
  );
  expect(screen.getByLabelText("Required name")).toBeVisible();
  expect(screen.queryByText("How these settings work")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "More information" }));
  expect(await screen.findByText("How these settings work")).toBeVisible();
});

it("keeps personal settings guidance on demand with the action visible", async () => {
  render(
    <SectionCard title="Security" description="Manage your sessions">
      <button>Manage</button>
    </SectionCard>,
  );
  expect(screen.queryByText("Manage your sessions")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Manage" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "More information" }));
  expect(await screen.findByText("Manage your sessions")).toBeVisible();
});

it("keeps a destructive card warning visible", () => {
  render(
    <SectionCard title="Delete" description="Cannot be undone" danger>
      <button>Delete</button>
    </SectionCard>,
  );
  expect(screen.getByText("Cannot be undone")).toBeVisible();
  expect(screen.queryByRole("button", { name: "More information" })).toBeNull();
});

it("retains a settings draft when its section folds and excludes it from focus", async () => {
  function Fields({ open }: { open: boolean }) {
    return (
      <SettingsSection title="Preferences" collapsible open={open}>
        <input aria-label="Name" defaultValue="" />
      </SettingsSection>
    );
  }
  const view = render(<Fields open />);
  await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Draft name");
  view.rerender(<Fields open={false} />);
  expect(screen.getByRole("button", { name: "Preferences" })).toHaveFocus();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  view.rerender(<Fields open />);
  expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Draft name");
});

it("does not animate a static settings section as an opening disclosure", () => {
  const view = render(
    <SettingsSection title="Monthly spending limit">
      <input aria-label="Limit" />
    </SettingsSection>,
  );
  expect(screen.getByRole("textbox", { name: "Limit" })).toBeVisible();
  expect(view.container.querySelector(".disclosure-content")).toBeNull();
});

it("shows a settings card's title and description, with its action on the header", () => {
  render(
    <SectionCard
      framed
      title="Spending limit"
      description="Stops runs once the month's spend reaches it."
      action={<button>Reset to default</button>}
    >
      <input aria-label="Limit" />
    </SectionCard>,
  );
  const heading = screen.getByRole("heading", { name: "Spending limit", level: 2 });
  const header = heading.closest("header");
  expect(screen.getByText("Stops runs once the month's spend reaches it.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "More information" })).toBeNull();
  expect(header).toContainElement(screen.getByRole("button", { name: "Reset to default" }));
  expect(header?.querySelector("svg")).toBeNull();
  expect(heading.closest("section")).toHaveAttribute("data-slot", "settings-card");
});

it("names a row's control by its label and describes it with the row's description", () => {
  render(
    <SectionCard framed title="Notifications">
      <SettingsRow
        htmlFor="digest"
        label="Weekly digest"
        description="A summary every Monday."
        descriptionId="digest-hint"
        control={<input id="digest" type="checkbox" aria-describedby="digest-hint" />}
      >
        <p>Sent to your sign-in address.</p>
      </SettingsRow>
      <SettingsRow label="Plain row" />
    </SectionCard>,
  );
  const control = screen.getByRole("checkbox", { name: "Weekly digest" });
  expect(control).toHaveAccessibleDescription("A summary every Monday.");
  expect(screen.getByText("Sent to your sign-in address.")).toBeVisible();
  const rows = document.querySelectorAll('[data-slot="settings-row"]');
  expect(rows).toHaveLength(2);
  expect(rows[1]).toHaveClass("not-first:border-t");
});

it("puts a header's action under a full-width title on a phone, beside it from sm up", () => {
  render(
    <>
      <SectionCard
        framed
        title="Chat accounts"
        description="Sign in once."
        action={<button>Add</button>}
      />
      <SettingsSection title="Directory" action={<button>Sync</button>}>
        <p>body</p>
      </SettingsSection>
    </>,
  );
  for (const name of ["Add", "Sync"]) {
    const slot = screen.getByRole("button", { name }).parentElement;
    expect(slot).toHaveClass("max-sm:self-start");
    expect(slot?.parentElement).toHaveClass("max-sm:flex-col");
    expect(slot?.parentElement).not.toHaveClass("flex-wrap");
  }
});

it("lines a stacked ghost action's text up with the title on a phone", () => {
  render(
    <SectionCard
      framed
      title="Chat home"
      action={
        <Button variant="ghost" size="sm">
          Use workspace defaults
        </Button>
      }
    />,
  );
  const button = screen.getByRole("button", { name: "Use workspace defaults" });
  expect(button).toHaveAttribute("data-variant", "ghost");
  expect(button.parentElement).toHaveClass("max-sm:[&>[data-variant=ghost]:first-child]:-ms-3.5");
});
