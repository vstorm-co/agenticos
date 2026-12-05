import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { AuthServerSwitch } from "./auth-server-switch";

const env = vi.hoisted(() => ({
  shell: { platform: "ios", window: "main" } as { platform: string; window: string } | null,
  settings: vi.fn(),
  picker: vi.fn(),
}));
vi.mock("@/hooks/use-shell", () => ({ useShell: () => env.shell }));
vi.mock("@/lib/mobile/settings", () => ({
  mobileSettings: env.settings,
  openMobileServerPicker: env.picker,
}));

const settings = {
  active: "https://work.example/",
  servers: [{ name: "Work", url: "https://work.example/" }],
  locked_server: false,
};

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AuthServerSwitch />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  env.shell = { platform: "ios", window: "main" };
  env.settings.mockResolvedValue(settings);
  env.picker.mockResolvedValue(undefined);
});

it("opens the native picker from a signed-out screen and shows the current connection", async () => {
  mount();
  expect(await screen.findByText("Work")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /Switch server/ }));
  expect(env.picker).toHaveBeenCalledOnce();
});

it("respects deployment management", async () => {
  env.settings.mockResolvedValue({ ...settings, locked_server: true });
  mount();
  await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
  expect(env.picker).not.toHaveBeenCalled();
});

it("leaves ordinary web login without a shell picker", () => {
  env.shell = null;
  mount();
  expect(screen.queryByRole("button")).toBeNull();
  expect(env.settings).not.toHaveBeenCalled();
});
