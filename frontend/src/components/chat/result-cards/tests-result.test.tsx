import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { TestsResult } from "./tests-result";

it("lights a square per test and names what failed", () => {
  const { container, rerender } = render(
    <TestsResult report={{ passed: 27, failed: 1, failures: ["tests/test_quote.py::test_net"] }} />,
  );
  expect(screen.getByRole("heading", { name: "27 of 28 passed" })).toBeVisible();
  expect(container.querySelectorAll("[data-test-light]")).toHaveLength(28);
  expect(screen.getByText("tests/test_quote.py::test_net")).toBeVisible();
  // Hundreds of squares say nothing the sentence does not.
  rerender(<TestsResult report={{ passed: 900, failed: 0, failures: [] }} />);
  expect(container.querySelectorAll("[data-test-light]")).toHaveLength(0);
});
