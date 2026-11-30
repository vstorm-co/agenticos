import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DesktopInstallCard } from "./desktop-install-prompt";

it("offers the existing public release and delegates dismissal to its server action", () => {
  const dismiss = vi.fn();
  const storage = vi.spyOn(Storage.prototype, "setItem");
  render(<DesktopInstallCard dismiss={dismiss} />);
  expect(screen.getByRole("link", { name: "Get the desktop app" })).toHaveAttribute(
    "href",
    "https://github.com/vstorm-co/agenticos/releases/latest",
  );
  fireEvent.click(screen.getByRole("button", { name: "Remind me in 14 days" }));
  expect(dismiss).toHaveBeenCalledOnce();
  expect(storage).not.toHaveBeenCalled();
});
it("blocks another dismissal while its server write is pending", () => {
  const dismiss = vi.fn();
  render(<DesktopInstallCard dismiss={dismiss} dismissing />);
  expect(screen.getByRole("button")).toBeDisabled();
  fireEvent.click(screen.getByRole("button"));
  expect(dismiss).not.toHaveBeenCalled();
});
