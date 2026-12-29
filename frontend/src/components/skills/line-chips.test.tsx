import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { LineChips } from "./line-chips";

it("narrows the page to one line", async () => {
  const onChange = vi.fn();
  render(
    <LineChips
      agents={[]}
      forks={[{ id: "f1", name: "Returns" }] as never}
      value="all"
      onChange={onChange}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: /Returns/ }));
  expect(onChange).toHaveBeenCalledWith("fork:f1");
});
