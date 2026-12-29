import { Clock } from "lucide-react";
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { LimitCard } from "./limit-card";

it("names its field by the card's title", () => {
  render(
    <LimitCard icon={Clock} title="Run time" help="Stops a long run" htmlFor="time">
      <input id="time" />
    </LimitCard>,
  );
  expect(screen.getByLabelText("Run time")).toBeInTheDocument();
});
