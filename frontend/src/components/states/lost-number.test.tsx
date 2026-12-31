import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import NotFound from "@/app/not-found";

vi.mock("@/components/layout/not-found-back-button", () => ({ NotFoundBackButton: () => null }));
vi.mock("@/components/layout/not-found-theme", () => ({ NotFoundTheme: () => null }));

it("says the page is missing in words, and draws the number for the eye alone", () => {
  const view = render(<NotFound />);
  expect(screen.getByRole("heading", { name: "Page not found" })).toBeVisible();
  expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/dashboard");
  const number = view.container.querySelector('[data-slot="lost-number"]');
  expect(number).toHaveAttribute("aria-hidden");
  expect(number).toHaveTextContent("44");
  expect(number?.querySelector("svg")).not.toBeNull();
});
