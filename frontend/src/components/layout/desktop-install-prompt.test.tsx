import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DesktopInstallButton } from "./desktop-install-prompt";

it("opens the public release from the footer icon and delegates dismissal to the server", () => {
  const dismiss = vi.fn();
  const storage = vi.spyOn(Storage.prototype, "setItem");
  render(<DesktopInstallButton dismiss={dismiss} />);
  fireEvent.click(screen.getByRole("button", { name: "Get the desktop app" }));
  expect(screen.getByRole("link", { name: /Get the desktop app/ })).toHaveAttribute(
    "href",
    "https://github.com/vstorm-co/agenticos/releases/latest",
  );
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 14 days" }));
  expect(dismiss).toHaveBeenCalledOnce();
  expect(storage).not.toHaveBeenCalled();
  // The panel closes with the snooze rather than staying over the navigation.
  expect(screen.queryByRole("link", { name: /Get the desktop app/ })).toBeNull();
});
it("blocks another dismissal while its server write is pending", () => {
  const dismiss = vi.fn();
  render(<DesktopInstallButton dismiss={dismiss} dismissing />);
  fireEvent.click(screen.getByRole("button", { name: "Get the desktop app" }));
  const snooze = screen.getByRole("button", { name: "Remind me in 14 days" });
  expect(snooze).toBeDisabled();
  fireEvent.click(snooze);
  expect(dismiss).not.toHaveBeenCalled();
});
