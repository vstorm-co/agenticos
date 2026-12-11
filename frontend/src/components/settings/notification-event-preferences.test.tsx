import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { NotificationEventPreferences } from "./notification-event-preferences";

const state = vi.hoisted(() => ({ loading: true }));
vi.mock("@/hooks", () => ({
  useNotificationPreferences: () => ({
    isEnabled: () => true,
    setPreference: vi.fn(),
    applyPreset: vi.fn(),
    isLoading: state.loading,
    error: null,
    retry: vi.fn(),
  }),
}));

it("claims no preset until the stored preferences have loaded", async () => {
  const { rerender } = render(<NotificationEventPreferences />);
  for (const radio of screen.getAllByRole("radio")) expect(radio).not.toBeChecked();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  state.loading = false;
  rerender(<NotificationEventPreferences />);
  expect(screen.getByRole("radio", { name: "Everything" })).toBeChecked();
  await userEvent.click(screen.getByRole("radio", { name: "Custom" }));
  expect(screen.getAllByRole("switch").length).toBeGreaterThan(0);
});
