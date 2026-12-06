import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { beforeEach, expect, it, vi } from "vitest";

import { qk } from "@/lib/query-keys";
import { AuthServerSwitch } from "./auth-server-switch";

const env = vi.hoisted(() => ({
  shell: { platform: "ios", window: "main" } as { platform: string; window: string } | null,
  settings: vi.fn(),
  switchServer: vi.fn(),
}));
vi.mock("@/hooks/use-shell", () => ({ useShell: () => env.shell }));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));
vi.mock("@/lib/mobile/settings", () => ({
  mobileSettings: env.settings,
  chooseMobileServer: env.switchServer,
}));

const settings = {
  active: "https://work.example/",
  servers: [{ name: "Work", url: "https://work.example/" }],
  locked_server: false,
};

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AuthServerSwitch />
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  vi.resetAllMocks();
  env.shell = { platform: "ios", window: "main" };
  env.settings.mockResolvedValue(settings);
  env.switchServer.mockResolvedValue(undefined);
});

it("uses the push-safe switch from an auth screen and shows the current connection", async () => {
  mount();
  expect(await screen.findByText("Work")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /Switch server/ }));
  expect(env.switchServer).toHaveBeenCalledExactlyOnceWith("ios");
});

it("explains why the current server must be reachable before switching", async () => {
  env.switchServer.mockRejectedValue(new Error("unregister failed"));
  mount();
  await userEvent.click(await screen.findByRole("button", { name: /Switch server/ }));
  await waitFor(() =>
    expect(toast.error).toHaveBeenCalledWith(
      expect.stringContaining("current server so its push registration can be removed"),
    ),
  );
});

it("respects deployment management", async () => {
  const managedSettings = { ...settings, locked_server: true };
  env.settings.mockResolvedValue(managedSettings);
  const client = mount();
  await waitFor(() => expect(client.getQueryData(qk.mobile.settings())).toEqual(managedSettings));
  expect(screen.queryByRole("button")).toBeNull();
  expect(env.switchServer).not.toHaveBeenCalled();
});

it("waits for the server policy before offering to switch", () => {
  env.settings.mockReturnValue(new Promise(() => {}));
  mount();
  expect(screen.queryByRole("button")).toBeNull();
  expect(env.switchServer).not.toHaveBeenCalled();
});

it("leaves ordinary web login without a shell picker", () => {
  env.shell = null;
  mount();
  expect(screen.queryByRole("button")).toBeNull();
  expect(env.settings).not.toHaveBeenCalled();
});
