import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { UnpricedMark } from "./unpriced-mark";

const WHY = "3 runs behind this amount could not be priced, so the real amount may be higher.";

/** A cost in a row that opens on a click, which is where most of the marks are. */
function Row({ onOpen }: { onOpen: () => void }) {
  return (
    <table>
      <tbody>
        <tr onClick={onOpen}>
          <td>
            $0.25
            <UnpricedMark why={WHY} />
          </td>
        </tr>
      </tbody>
    </table>
  );
}

it("tells a screen reader what the plus means without opening anything", () => {
  render(<Row onOpen={vi.fn()} />);

  expect(screen.getByRole("cell")).toHaveTextContent("$0.25 +");
  expect(screen.getByRole("button", { name: WHY })).toBeVisible();
  expect(screen.queryByText(WHY)).toBeNull();
});

it.each([
  ["a tap", () => userEvent.pointer({ keys: "[TouchA]", target: screen.getByRole("button") })],
  [
    "the keyboard",
    async () => {
      await userEvent.tab();
      await userEvent.keyboard("{Enter}");
    },
  ],
])("says it on the screen after %s, and leaves the row closed", async (_how, ask) => {
  const onOpen = vi.fn();
  render(<Row onOpen={onOpen} />);

  await ask();

  const answer = await screen.findByText(WHY);
  expect(answer).toBeVisible();
  await userEvent.click(answer);
  expect(onOpen).not.toHaveBeenCalled();
});
