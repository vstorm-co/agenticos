import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { DeploymentSettingsLayout } from "./deployment-settings-layout";

const env = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(env.search) }));
beforeEach(() => {
  env.search = "";
});
function fixture(overrides: Partial<ComponentProps<typeof DeploymentSettingsLayout>> = {}) {
  return (
    <DeploymentSettingsLayout
      dirty={false}
      pending={false}
      onSave={vi.fn()}
      onDiscard={vi.fn()}
      identity={
        <>
          <p>Identity fields</p>
          <input aria-label="Deployment name" defaultValue="Original" />
        </>
      }
      access={<p>Access fields</p>}
      files={<p>File limit fields</p>}
      notices={<p>Notice fields</p>}
      services={<p>Voice fields</p>}
      operations={<p>Maintenance fields</p>}
      {...overrides}
    />
  );
}
function view() {
  return render(fixture());
}
it.each([
  ["files", "File limit fields"],
  ["services", "Voice fields"],
  ["operations", "Maintenance fields"],
  ["notices", "Notice fields"],
])("opens the %s section from an optional setup link", (section, label) => {
  env.search = `section=${section}`;
  view();
  expect(screen.getByText(label)).toBeVisible();
  expect(screen.getByText("Identity fields")).not.toBeVisible();
});
it("makes all six sections reachable from the same tab strip without losing a draft", async () => {
  const user = userEvent.setup();
  view();
  const tabs = screen.getAllByRole("tab");
  expect(tabs).toHaveLength(6);
  const name = screen.getByRole("textbox", { name: "Deployment name" });
  await user.type(name, " draft");
  for (const tab of tabs) {
    await user.click(tab);
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByRole("tabpanel")).toHaveLength(1);
  }
  await user.click(screen.getByRole("tab", { name: "Identity" }));
  expect(name).toHaveValue("Original draft");
});

it("uses the ordinary first section for an invalid deep link", () => {
  env.search = "section=unknown";
  view();
  expect(screen.getByText("Identity fields")).toBeVisible();
});

it("updates the shareable section URL when a person changes sections", async () => {
  view();
  await userEvent.click(screen.getByRole("tab", { name: "Services & costs" }));
  expect(screen.getByText("Voice fields")).toBeVisible();
  expect(new URLSearchParams(window.location.search).get("section")).toBe("services");
});
it("keeps unsaved fields mounted while switching tabs with the keyboard", async () => {
  const user = userEvent.setup();
  view();
  const name = screen.getByRole("textbox", { name: "Deployment name" });
  await user.clear(name);
  await user.type(name, "Changed locally");
  const identity = screen.getByRole("tab", { name: "Identity" });
  identity.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Access & accounts" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(name).not.toBeVisible();
  await user.keyboard("{ArrowLeft}");
  expect(screen.getByRole("textbox", { name: "Deployment name" })).toBe(name);
  expect(name).toHaveValue("Changed locally");
});
it("follows a changed deep link without remounting or resetting a draft", () => {
  const result = view();
  env.search = "section=notices";
  result.rerender(fixture());
  expect(screen.getByText("Notice fields")).toBeVisible();
  expect(screen.getByText("Identity fields")).not.toBeVisible();
  env.search = "section=access";
  result.rerender(fixture());
  expect(screen.getByText("Access fields")).toBeVisible();
});

it("keeps the same save control disabled until a timing error is corrected", () => {
  const result = render(fixture({ dirty: true, invalid: true }));
  const save = screen.getByRole("button", { name: "Save" });
  const draft = screen.getByRole("textbox", { name: "Deployment name" });
  expect(save).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent(
    "Some changes are not valid yet. Correct them to save.",
  );
  result.rerender(fixture({ dirty: true, invalid: false }));
  expect(screen.getByRole("button", { name: "Save" })).toBe(save);
  expect(save).toBeEnabled();
  expect(screen.getByRole("textbox", { name: "Deployment name" })).toBe(draft);
});

it("says what the page changes under the tabs and saves from the bar only while dirty", async () => {
  const onSave = vi.fn();
  const onDiscard = vi.fn();
  const result = render(fixture({ onSave, onDiscard }));
  expect(screen.getByText("Changes apply to this entire deployment.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  expect(document.querySelector('[data-slot="deployment-settings-header"]')).toBeNull();
  result.rerender(fixture({ onSave, onDiscard, dirty: true }));
  const bar = screen.getByRole("region", { name: "Unsaved changes" });
  expect(bar.closest('[data-slot="settings-save-bar"]')).toHaveClass("sticky", "bottom-0");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(onSave).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Discard" }));
  expect(onDiscard).toHaveBeenCalledOnce();
  result.rerender(fixture({ onSave, onDiscard, dirty: true, failed: true }));
  expect(screen.getByRole("status")).toHaveTextContent("Your changes were not saved. Try again.");
});

it("keeps the guided header, with its own continue, instead of the save bar", () => {
  render(fixture({ guided: true, onContinue: vi.fn(), dirty: true }));
  expect(
    screen
      .getByRole("heading", { name: "Deployment settings" })
      .closest('[data-slot="deployment-settings-header"]'),
  ).toHaveClass("sticky", "top-0");
  expect(screen.queryByRole("region", { name: "Unsaved changes" })).not.toBeInTheDocument();
});

it("keeps guided navigation local and offers continue only when its draft is ready", async () => {
  const onContinue = vi.fn();
  const onSave = vi.fn();
  const onDiscard = vi.fn();
  const props = { guided: true, onContinue, onSave, onDiscard };
  const result = render(fixture(props));
  const initialUrl = window.location.href;
  await userEvent.click(screen.getByRole("tab", { name: "Services & costs" }));
  expect(screen.getByText("Voice fields")).toBeVisible();
  expect(window.location.href).toBe(initialUrl);
  const continueButton = screen.getByRole("button", { name: "Save and continue" });
  await userEvent.click(continueButton);
  expect(onContinue).toHaveBeenCalledOnce();
  expect(onSave).not.toHaveBeenCalled();
  result.rerender(fixture({ ...props, dirty: true, pending: true }));
  expect(continueButton).toBeDisabled();
  expect(continueButton.querySelector(".animate-spin")).not.toBeNull();
  expect(screen.getByRole("button", { name: "Discard changes" })).toBeDisabled();
  result.rerender(fixture({ ...props, dirty: true }));
  await userEvent.click(continueButton);
  expect(onSave).toHaveBeenCalledOnce();
  await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  expect(onDiscard).toHaveBeenCalledOnce();
});
