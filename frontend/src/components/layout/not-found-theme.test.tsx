import { render } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { useThemeStore } from "@/stores/theme-store";

import { NotFoundTheme } from "./not-found-theme";

afterEach(() => {
  document.documentElement.classList.remove("light", "dark");
  document.documentElement.style.colorScheme = "";
  useThemeStore.setState({ theme: "system" });
});

it("dresses the 404 page in the reader's saved mode, which no provider does there", () => {
  useThemeStore.setState({ theme: "dark" });
  render(<NotFoundTheme />);

  expect(document.documentElement).toHaveClass("dark");
  expect(document.documentElement).not.toHaveClass("light");
  expect(document.documentElement.style.colorScheme).toBe("dark");
});

it("follows a change of mode made while the page is open", () => {
  useThemeStore.setState({ theme: "dark" });
  const { rerender } = render(<NotFoundTheme />);
  useThemeStore.setState({ theme: "light" });
  rerender(<NotFoundTheme />);

  expect(document.documentElement).toHaveClass("light");
  expect(document.documentElement).not.toHaveClass("dark");
});
