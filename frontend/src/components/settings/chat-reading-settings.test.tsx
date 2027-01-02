import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";

import { useChatReadingStore } from "@/stores/chat-reading-store";
import { ChatReadingSettings } from "./chat-reading-settings";

it("applies each choice as it is made", async () => {
  const user = userEvent.setup();
  render(<ChatReadingSettings />);
  expect(screen.getByRole("radio", { name: "Standard" })).toBeChecked();
  await user.click(screen.getByRole("radio", { name: "Large" }));
  await user.click(screen.getByRole("switch", { name: "Enter sends the message" }));
  await user.click(screen.getByRole("switch", { name: "Follow an answer as it is written" }));
  expect(useChatReadingStore.getState()).toMatchObject({
    textSize: "large",
    enterSends: false,
    followAnswers: false,
  });
});
