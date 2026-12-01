import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";
import type { SetupItem } from "@/hooks/use-desktop-setup";
import { ReadinessPanel } from "./readiness-panel";
import { DesktopSetupGate } from "./desktop-setup-gate";
import { useDesktopPreferencesStore } from "@/stores/desktop-preferences-store";

const setup = vi.hoisted(() => ({
  items: [{ key: "screen_capture", state: "missing" }] as SetupItem[],
  scope: "existing-user-server-one",
  revision: "connection-one",
  canManageAgents: false,
  native: {
    status: { data: { screen_capture: "denied" } },
    request: { mutate: vi.fn(), isPending: false },
  },
  link: { mutate: vi.fn(), isPending: false },
  refresh: vi.fn(),
}));
const events = vi.hoisted(() => new Map<string, (v: unknown) => void>());
const shell = vi.hoisted(() => ({ platform: "macos" }));
const router = vi.hoisted(() => ({ push: vi.fn() }));
const screenshot = vi.hoisted(() => vi.fn());
vi.mock("@/lib/desktop/readiness", async (original) => ({
  ...(await original<typeof import("@/lib/desktop/readiness")>()),
  retryDesktopScreenshot: screenshot,
}));
vi.mock("@/hooks/use-desktop-setup", () => ({ useDesktopSetup: () => setup }));
vi.mock("@/hooks/use-shell", () => ({
  useShell: () => ({ platform: shell.platform, window: "main", version: "test", vibrancy: false }),
}));
vi.mock("@/hooks/use-desktop", () => ({
  useShellEvent: (event: string, callback: (v: unknown) => void) => events.set(event, callback),
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => router }));
function mount(node: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);
}
beforeEach(async () => {
  vi.clearAllMocks();
  events.clear();
  shell.platform = "macos";
  setup.items = [{ key: "screen_capture", state: "missing" }];
  setup.native.status.data.screen_capture = "denied";
  setup.scope = "existing-user-server-one";
  setup.revision = "connection-one";
  setup.canManageAgents = false;
  useDesktopPreferencesStore.setState({ reviewed: {}, notifications: {} });
  await useDesktopPreferencesStore.persist.rehydrate();
  useDesktopPreferencesStore.setState({ reviewed: {}, notifications: {} });
});
it("offers a missing device connection, honours Later and rechecks a new connection", async () => {
  setup.items = [
    { key: "device", state: "missing" },
    { key: "screen_capture", state: "missing" },
  ];
  const user = userEvent.setup();
  const view = mount(<DesktopSetupGate />);
  expect(await screen.findByRole("dialog")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Later" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(useDesktopPreferencesStore.getState().reviewed[setup.scope]).toBe("connection-one");
  view.unmount();
  const again = mount(<DesktopSetupGate />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  setup.revision = "connection-two";
  again.rerender(
    <QueryClientProvider client={new QueryClient()}>
      <DesktopSetupGate />
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("dialog")).toBeVisible();
});
it("requests one permission only on a click and offers connection repair", async () => {
  setup.items = [
    { key: "screen_capture", state: "missing" },
    { key: "microphone", state: "ready" },
    { key: "device", state: "missing" },
  ];
  mount(<ReadinessPanel />);
  expect(setup.native.request.mutate).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Set up" }));
  expect(setup.native.request.mutate).toHaveBeenCalledWith("screen_capture");
  expect(screen.getByText("Linked computer")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Link" }));
  expect(setup.link.mutate).toHaveBeenCalled();
});
it("names this computer, not a Mac, on Windows and Linux", () => {
  for (const platform of ["windows", "linux"]) {
    shell.platform = platform;
    const view = mount(<ReadinessPanel />);
    expect(screen.getByText(/What is ready on this computer/)).toBeVisible();
    expect(view.container).not.toHaveTextContent(/\bMac\b|macOS/);
    expect(screen.getByText(/has not granted screen access/)).toBeVisible();
    view.unmount();
  }
});
it("keeps the macOS screen-recording advice on macOS", () => {
  const view = mount(<ReadinessPanel />);
  expect(view.container).toHaveTextContent("macOS may require restarting the app");
  expect(view.container).toHaveTextContent("macOS has not granted screen access");
});
it("does not offer administrator controls to an existing member", () => {
  setup.items = [
    { key: "model", state: "missing" },
    { key: "agent", state: "missing", href: "/agents" },
  ];
  mount(<ReadinessPanel />);
  expect(screen.getByText(/Ask an organization admin to configure/)).toBeVisible();
  expect(screen.getByText(/Ask an organization admin to publish/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Configure" })).not.toBeInTheDocument();
});
it("reports failed probes instead of pretending they are unconfigured", async () => {
  setup.items = [{ key: "notifications", state: "error" }];
  mount(<ReadinessPanel />);
  expect(screen.getByText("Could not check — retry")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(setup.refresh).toHaveBeenCalled();
});

it("opens targeted repairs once and retries a screenshot only after permission was granted", async () => {
  setup.items = [{ key: "screen_capture", state: "ready" }];
  setup.native.status.data.screen_capture = "granted";
  screenshot.mockRejectedValueOnce(new Error("capture failed"));
  const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  mount(<DesktopSetupGate />);
  await waitFor(() =>
    expect(useDesktopPreferencesStore.getState().reviewed[setup.scope]).toBe(setup.revision),
  );
  act(() => events.get("desktop:repair-needed")?.("screen_capture"));
  expect(await screen.findByRole("dialog")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Try the screenshot again" }));
  await waitFor(() => expect(warning).toHaveBeenCalled());
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  const refreshes = setup.refresh.mock.calls.length;
  act(() => events.get("desktop:repair-needed")?.("screen_capture"));
  expect(setup.refresh).toHaveBeenCalledTimes(refreshes);
  warning.mockRestore();
});
it("opens the relevant configuration page and manual refresh", async () => {
  setup.canManageAgents = true;
  setup.items = [
    { key: "model", state: "missing", href: "/settings/assistant" },
    { key: "agent", state: "missing", href: "/agents" },
    { key: "shortcuts", state: "missing", href: "/settings/shortcuts" },
  ];
  mount(<ReadinessPanel />);
  await userEvent.click(screen.getByRole("button", { name: "View agents" }));
  expect(router.push).toHaveBeenCalledWith("/agents");
  for (const button of screen.getAllByRole("button", { name: "Configure" }))
    await userEvent.click(button);
  expect(router.push).toHaveBeenCalledWith("/settings/assistant");
  expect(router.push).toHaveBeenCalledWith("/settings/shortcuts");
  await userEvent.click(screen.getByRole("button", { name: "Check again" }));
  expect(setup.refresh).toHaveBeenCalled();
});

it("explains when an OS-enabled permission still does not reach the running copy", () => {
  mount(<ReadinessPanel />);
  expect(screen.getByText(/macOS has not granted screen access to this running app/)).toBeVisible();
});
