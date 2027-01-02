import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { TurnProducedOutputs } from "../turn-produced-outputs";

vi.mock("@/components/files/image-lightbox", () => ({
  ZoomableImage: ({ children }: { children: React.ReactNode }) => <span>{children}</span>,
}));

const drawn = (id: string, stored = true) => ({
  id,
  name: "generate_image",
  args: {},
  status: "completed" as const,
  result: JSON.stringify({
    kind: "generated_image",
    prompt: `Poster ${id}`,
    ...(stored && { filename: `${id}.png` }),
  }),
});

it("sets pictures of one turn side by side and opens the chosen one large", () => {
  render(<TurnProducedOutputs calls={[drawn("1"), drawn("2", false)]} />);
  expect(screen.queryByText("Poster 1")).toBeNull();
  const first = screen.queryByRole("button", { name: "Image 1 of 2" });
  if (first === null) throw new Error("The first picture has no address");
  fireEvent.click(first);
  expect(screen.getByText("Poster 1")).toBeVisible();
  expect(first).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("The image was generated but not saved.")).toBeVisible();
  fireEvent.click(first);
  expect(screen.queryByText("Poster 1")).toBeNull();
});
