import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./select";

function open(items: string[], empty?: string) {
  render(
    <Select defaultOpen>
      <SelectTrigger aria-label="Key">
        <SelectValue placeholder="Choose a key" />
      </SelectTrigger>
      <SelectContent empty={empty}>
        {items.map((item) => (
          <SelectItem key={item} value={item}>
            {item}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>,
  );
  return screen.getByRole("listbox");
}

it("says an open list has nothing in it rather than opening as a bare panel", () => {
  const list = open([]);
  expect(within(list).queryAllByRole("option")).toHaveLength(0);
  expect(within(list).getByText("Nothing to choose from yet")).toBeInTheDocument();
});

it("says it in the caller's words when it is given them", () => {
  const list = open([], "No keys yet");
  expect(within(list).getByText("No keys yet")).toBeInTheDocument();
});

it("hides the line once there is an option, by the list's own content", () => {
  const list = open(["Production key"]);
  expect(within(list).getByRole("option", { name: "Production key" })).toBeInTheDocument();
  // jsdom applies no stylesheet, so the rule is checked where it is written:
  // the line goes once the list holds an option, however the caller built it.
  expect(within(list).getByText("Nothing to choose from yet")).toHaveClass(
    "in-[[class~='group/options']:has([role=option])]:hidden",
  );
});
