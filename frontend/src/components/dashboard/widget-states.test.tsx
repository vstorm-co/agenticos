import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { WidgetEmptyBody, WidgetErrorBody } from "./widget-states";

it("shows an empty card's guidance without folding it away", () => {
  const { container } = render(
    <WidgetEmptyBody title="No runs yet" description="Start an agent to see its runs." />,
  );
  expect(container.querySelector("details")).toBeNull();
  expect(screen.getByText("No runs yet")).toBeVisible();
  expect(screen.getByText("Start an agent to see its runs.")).toBeVisible();
});

it("keeps failures and retry visible rather than collapsing them", () => {
  const { container } = render(<WidgetErrorBody onRetry={() => {}} />);
  expect(container.querySelector("details")).toBeNull();
  expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
});
