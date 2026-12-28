import { render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { OrganizationConsoleNavigation } from "./org-console-navigation";
import type { ConsolePresentation } from "@/lib/console-experience-api";

const env = vi.hoisted(() => ({
  loading: false,
  error: null as Error | null,
  missing: false,
  can: true,
}));
beforeEach(() => {
  env.loading = false;
  env.error = null;
  env.missing = false;
  env.can = true;
});
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => env.can }),
  useRoleCatalog: () => ({
    catalog: env.missing
      ? undefined
      : {
          roles: [
            { name: "owner", permissions: [] },
            { name: "admin", permissions: [] },
            { name: "member", permissions: [{ permission: "agents:view", scope: "shared" }] },
            {
              name: "builder",
              permissions: [
                { permission: "agents:view", scope: "all" },
                { permission: "runs:view", scope: "all" },
                { permission: "mcp:manage", scope: "all" },
                { permission: "skills:edit", scope: "shared" },
              ],
            },
            { name: "operator", permissions: [] },
            { name: "viewer", permissions: [] },
            { name: "future-role", permissions: [] },
            { name: "Auditor", custom_role_id: "r-1", permissions: [] },
          ],
        },
    isLoading: env.loading,
    error: env.error,
  }),
}));
const presentation: ConsolePresentation = {
  simple_navigation: ["chat", "inbox"],
  navigation_available: ["chat", "inbox", "agents", "activity"],
  organization_navigation: [],
  navigation: [],
  preferences: {},
  notices_available: {},
  organization_notices: {},
  desktop_install_prompt: true,
  product_notices: true,
};
it("previews presentation through the selected role, without impersonating anyone", async () => {
  const save = vi.fn();
  render(
    <OrganizationConsoleNavigation
      defaults={{}}
      presentation={presentation}
      disabled={false}
      onSave={save}
    />,
  );
  expect(screen.queryByRole("radio", { name: /future-role|auditor/i })).toBeNull();
  const preview = screen.getByRole("complementary", { name: "Navigation preview" });
  expect(within(preview).queryByText("Activity")).toBeNull();
  expect(within(preview).getByText("Agents")).toBeVisible();
  await userEvent.click(screen.getByRole("radio", { name: "Simple" }));
  await waitFor(() => expect(screen.getByRole("radio", { name: "Builder" })).toBeDisabled());
  expect(within(preview).queryByText("Agents")).toBeNull();
  expect(save).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(save.mock.calls[0]?.[0]).toBe("member");
  expect(save.mock.calls[0]?.[1]).toEqual({ navigation: ["chat", "inbox"] });
});

it("changes the preview role while preserving the current user's permission ceiling", async () => {
  const props = { defaults: {}, presentation, disabled: false, onSave: vi.fn() };
  const view = render(<OrganizationConsoleNavigation {...props} />);
  const roles = within(screen.getByRole("group", { name: "Role" }));
  for (const name of ["Owner", "Admin", "Builder", "Operator", "Member", "Viewer"]) {
    expect(roles.getByRole("radio", { name })).toBeInTheDocument();
  }
  const member = roles.getByRole("radio", { name: "Member" });
  expect(member).toBeChecked();
  member.focus();
  await userEvent.keyboard("{ArrowDown}");
  const builder = roles.getByRole("radio", { name: "Builder" });
  expect(builder).toBeChecked();
  expect(builder).toHaveFocus();
  expect(within(screen.getByRole("complementary")).getByText("Activity")).toBeVisible();
  env.can = false;
  view.rerender(<OrganizationConsoleNavigation {...props} />);
  expect(within(screen.getByRole("complementary")).queryByText("Activity")).toBeNull();
});

it("can add Settings search to a role without adding sidebar pages", async () => {
  const save = vi.fn();
  render(
    <OrganizationConsoleNavigation
      defaults={{ member: { navigation: ["chat", "inbox"] } }}
      presentation={{
        ...presentation,
        navigation_available: [...presentation.navigation_available, "settings"],
      }}
      disabled={false}
      onSave={save}
    />,
  );
  const settings = screen.getByRole("checkbox", { name: "Settings" });
  expect(settings).not.toBeChecked();
  await userEvent.click(settings);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(save).toHaveBeenCalledWith(
    "member",
    { navigation: ["chat", "inbox", "settings"] },
    expect.any(Function),
  );
});
it.each(["loading", "error", "missing"])(
  "does not pretend the role catalog loaded when %s",
  (state) => {
    env.loading = state === "loading";
    env.error = state === "error" ? new Error("Unavailable") : null;
    env.missing = state === "missing";
    render(
      <OrganizationConsoleNavigation
        defaults={{}}
        presentation={presentation}
        disabled={false}
        onSave={vi.fn()}
      />,
    );
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  },
);

vi.mock("@/components/settings/console-catalog-controls", () => ({
  ConsoleCatalogControls: ({
    kind,
    onDirtyChange,
    onSave,
  }: {
    kind: string;
    onSave: (policy: { mode: "all"; keys: string[] }, onSaved: () => void) => void;
    onDirtyChange: (dirty: boolean) => void;
  }) => (
    <button
      type="button"
      onClick={() => {
        onDirtyChange(true);
        onSave({ mode: "all", keys: [] }, () => onDirtyChange(false));
      }}
    >
      {kind}
    </button>
  ),
}));

vi.mock("./org-console-dashboard", () => ({
  OrganizationConsoleDashboard: ({
    onSave,
  }: {
    onSave: (value: { entries: [] }, saved: () => void) => void;
  }) => (
    <button type="button" onClick={() => onSave({ entries: [] }, () => {})}>
      Save role dashboard
    </button>
  ),
}));

it("saves catalog and dashboard defaults only for the selected role", async () => {
  const save = vi.fn();
  render(
    <OrganizationConsoleNavigation
      defaults={{}}
      presentation={presentation}
      disabled={false}
      onSave={save}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "mcp_gallery" }));
  expect(save).toHaveBeenLastCalledWith(
    "member",
    { mcp_gallery: { mode: "all", keys: [] } },
    expect.any(Function),
  );
  save.mock.calls.at(-1)![2]();
  await userEvent.click(screen.getByRole("button", { name: "skill_gallery" }));
  expect(save).toHaveBeenLastCalledWith(
    "member",
    { skill_gallery: { mode: "all", keys: [] } },
    expect.any(Function),
  );
  save.mock.calls.at(-1)![2]();
  await userEvent.click(screen.getByRole("button", { name: "Save role dashboard" }));
  expect(save).toHaveBeenLastCalledWith(
    "member",
    { dashboard: { entries: [] } },
    expect.any(Function),
  );
});
