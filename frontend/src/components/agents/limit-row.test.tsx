import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { LimitRow } from "./limit-row";

it("names its field by the row's title", () => {
  render(
    <LimitRow title="Run time" help="Stops a long run" htmlFor="time">
      <input id="time" />
    </LimitRow>,
  );
  expect(screen.getByLabelText("Run time")).toBeInTheDocument();
});
