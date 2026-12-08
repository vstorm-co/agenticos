import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { roleNavigation } from "@/lib/onboarding/quick-start";
import { Perm } from "@/types/permissions";
import { ConsoleNavigationDialog } from "./console-navigation-dialog";

const presentation = vi.fn<
  () => {
    preferences: { navigation?: string[] | null };
    organization_navigation: string[];
    navigation_default: string[];
  }
>();
const mutate = vi.fn();
vi.mock("@/hooks/use-console-experience", () => ({
  useConsoleExperience: () => ({
    organizationId: "org",
    userId: "me",
    data: { presentation: presentation() },
    save: { isPending: false, mutate },
  }),
}));
const can = vi.fn<(permission: string) => boolean>();
vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can }) }));

const ALLOWED = ["dashboard", "chat", "inbox", "agents", "eventSources"];
/** The organization's default for the role: narrower than everything offered. */
const DEFAULT = ["dashboard", "chat", "inbox", "agents"];

beforeEach(() => {
  mutate.mockClear();
  can.mockReturnValue(true);
  presentation.mockReturnValue({
    preferences: {},
    organization_navigation: ALLOWED,
    navigation_default: DEFAULT,
  });
});

async function openDialog() {
  render(<ConsoleNavigationDialog sidebar compact />);
  await userEvent.click(screen.getByRole("button", { name: "Customize sidebar" }));
  return screen.getByRole("dialog");
}

async function saved(): Promise<unknown> {
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  return mutate.mock.calls.at(-1)?.[0];
}

it("keeps the compact sidebar control named and opens the inherited selection", async () => {
  presentation.mockReturnValue({
    preferences: {},
    organization_navigation: ["chat", "eventSources"],
    navigation_default: ["chat", "eventSources"],
  });
  render(<ConsoleNavigationDialog sidebar compact />);
  const control = screen.getByRole("button", { name: "Customize sidebar" });
  expect(control).toHaveAttribute("title", "Customize sidebar");
  expect(control).toHaveAttribute("data-tour", "sidebar-navigation-customize");
  expect(control).toHaveClass("text-muted-foreground");
  expect(control).not.toHaveClass("mx-auto");
  await userEvent.click(control);
  expect(screen.getByRole("dialog")).toBeVisible();
  expect(screen.getByRole("checkbox", { name: "Chat" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Event sources" })).toBeChecked();
});

describe("the role presets", () => {
  it("saves the onboarding role's list for Use", async () => {
    await openDialog();
    await userEvent.click(screen.getByRole("radio", { name: "Use" }));
    expect(screen.getByRole("checkbox", { name: "Agents" })).not.toBeChecked();
    expect(await saved()).toEqual({ console: { navigation: roleNavigation("use", ALLOWED) } });
    expect(roleNavigation("use", ALLOWED)).toEqual(["dashboard", "chat", "inbox"]);
  });

  it("returns to the organization's default with Build, which is inheritance", async () => {
    presentation.mockReturnValue({
      preferences: { navigation: ["chat"] },
      organization_navigation: ALLOWED,
      navigation_default: DEFAULT,
    });
    await openDialog();
    expect(screen.getByRole("radio", { name: "Build" })).not.toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: "Build" }));
    expect(screen.getByRole("radio", { name: "Build" })).toBeChecked();
    expect(await saved()).toEqual({ console: { navigation: null } });
  });

  it("saves every offered page as an own list for Administer", async () => {
    await openDialog();
    // Nothing saved: the person inherits, which is what Build stands for.
    expect(screen.getByRole("radio", { name: "Build" })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: "Administer" }));
    expect(screen.getByRole("radio", { name: "Administer" })).toBeChecked();
    expect(await saved()).toEqual({ console: { navigation: ALLOWED } });
  });

  it("offers two roles that come out as the same pages once", async () => {
    // An owner whose organization default is every page: Build and
    // Administer were the same list under two names.
    presentation.mockReturnValue({
      preferences: {},
      organization_navigation: ALLOWED,
      navigation_default: ALLOWED,
    });
    await openDialog();
    expect(screen.getByRole("radio", { name: "Build" })).toBeChecked();
    expect(screen.queryByRole("radio", { name: "Administer" })).not.toBeInTheDocument();
  });

  it("offers Administer only to someone holding the organization's settings", async () => {
    can.mockImplementation((permission) => permission !== Perm.orgSettings);
    await openDialog();
    expect(screen.getByRole("radio", { name: "Use" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Build" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Administer" })).not.toBeInTheDocument();
  });

  it("lights no preset for a selection of the person's own", async () => {
    presentation.mockReturnValue({
      preferences: { navigation: ["chat", "agents"] },
      organization_navigation: ALLOWED,
      navigation_default: DEFAULT,
    });
    await openDialog();
    for (const name of ["Use", "Build", "Administer"])
      expect(screen.getByRole("radio", { name })).not.toBeChecked();
  });
});

it("offers the sections as checkboxes alone, without a preview of the sidebar", async () => {
  // The sidebar beside the dialog already shows the result; a second copy of
  // it above the list pushed the checkboxes down.
  const dialog = await openDialog();
  expect(within(dialog).queryByRole("region", { name: "Navigation preview" })).toBeNull();
  await userEvent.click(within(dialog).getByRole("checkbox", { name: "Agents" }));
  expect(within(dialog).getByRole("checkbox", { name: "Agents" })).not.toBeChecked();
  expect(mutate).not.toHaveBeenCalled();
});

it("says Cancel until something changes, then Discard changes", async () => {
  await openDialog();
  expect(screen.queryByRole("button", { name: "Discard changes" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("checkbox", { name: "Agents" }));
  expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(mutate).not.toHaveBeenCalled();
});
