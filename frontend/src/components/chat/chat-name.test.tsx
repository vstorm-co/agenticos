import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { ChatName } from "./chat-name";

it("keeps a line where the name will be while the first answer is written, then fades it in", () => {
  const { container, rerender } = render(<ChatName title={null} placeholder="New chat" naming />);
  expect(screen.getByText("New chat")).toHaveClass("sr-only");
  expect(container.querySelector("[data-naming]")).toBeInTheDocument();

  rerender(<ChatName title="Ceny Lumeny" placeholder="New chat" naming={false} />);
  expect(container).toHaveTextContent("Ceny Lumeny");
  expect(container.querySelectorAll(".stream-word")).toHaveLength(2);
});

it("draws a name it opened with at once, and says so when there is none", () => {
  const { container, rerender } = render(
    <ChatName title="Ceny Lumeny" placeholder="New chat" naming={false} />,
  );
  expect(container.querySelector(".stream-word")).toBeNull();

  rerender(<ChatName title={null} placeholder="New chat" naming={false} />);
  expect(screen.getByText("New chat")).toBeVisible();
  expect(container.querySelector("[data-naming]")).toBeNull();
});
