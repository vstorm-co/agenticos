import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { FreshAnswer } from "../fresh-answer";
import { AgentPeek } from "./agent-peek";

vi.mock("../delegate-face", () => ({ DelegateFace: () => <i /> }));
const agent = { id: "a-1", slug: "ada", name: "Ada" };

it("looks out only from what was just made, and hides when tapped", () => {
  const { rerender } = render(
    <FreshAnswer value={{ fresh: false, agent }}>
      <AgentPeek />
    </FreshAnswer>,
  );
  expect(screen.queryByRole("button")).toBeNull();
  rerender(
    <FreshAnswer value={{ fresh: true, agent }}>
      <AgentPeek />
    </FreshAnswer>,
  );
  const face = screen.getByRole("button", { name: "Ada made this. Hide" });
  fireEvent.click(face);
  expect(face).toBeDisabled();
});
