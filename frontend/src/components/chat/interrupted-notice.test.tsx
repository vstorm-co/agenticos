import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { InterruptedNotice } from "./interrupted-notice";

it("says a lost answer is not coming, and offers to ask again", async () => {
  const onAskAgain = vi.fn();
  render(<InterruptedNotice lost onAskAgain={onAskAgain} />);
  expect(screen.getByRole("status")).toHaveTextContent(/stopped before it answered/);
  await userEvent.click(screen.getByRole("button", { name: "Ask again" }));
  expect(onAskAgain).toHaveBeenCalled();
});

it("says so without a button when there is nothing to ask again with", () => {
  render(<InterruptedNotice lost />);
  expect(screen.getByRole("status")).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says nothing while an answer is still coming", () => {
  const { container } = render(<InterruptedNotice />);
  expect(container).toBeEmptyDOMElement();
});
