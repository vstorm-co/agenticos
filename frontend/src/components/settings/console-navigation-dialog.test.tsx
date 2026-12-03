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

beforeEach(() => {
  mutate.mockClear();
  can.mockReturnValue(true);
  presentation.mockReturnValue({
    preferences: {},
    organization_navigation: ALLOWED,
    navigation_default: ALLOWED,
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
      navigation_default: ALLOWED,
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
      navigation_default: ALLOWED,
    });
    await openDialog();
    for (const name of ["Use", "Build", "Administer"])
      expect(screen.getByRole("radio", { name })).not.toBeChecked();
  });
});

describe("the live preview", () => {
  it("sits above the list and follows a toggle before anything is saved", async () => {
    const dialog = await openDialog();
    const preview = within(dialog).getByRole("region", { name: "Navigation preview" });
    const list = screen.getByRole("checkbox", { name: "Agents" });
    // Above the list in one column: the preview comes first in reading order.
    expect(preview.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(preview).getByText("Agents")).toBeInTheDocument();

    await userEvent.click(list);

    expect(within(preview).queryByText("Agents")).not.toBeInTheDocument();
    expect(within(preview).getByText("Chat")).toBeInTheDocument();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("leaves out what the person may not open, as the sidebar does", async () => {
    can.mockImplementation((permission) => permission !== Perm.agentsView);
    const dialog = await openDialog();
    const preview = within(dialog).getByRole("region", { name: "Navigation preview" });
    expect(within(preview).queryByText("Agents")).not.toBeInTheDocument();
    expect(within(preview).getByText("Event sources")).toBeInTheDocument();
  });
});
