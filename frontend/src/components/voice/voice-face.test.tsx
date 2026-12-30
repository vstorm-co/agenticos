import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { Agent } from "@/types/agents";
import { VoiceFace } from "./voice-face";

const agent = { id: "a", slug: "ola", has_avatar: false, avatar_color: null } as Agent;

it("says whose turn it is by its pose", () => {
  const { rerender } = render(<VoiceFace agent={agent} view="listening" />);
  const face = screen.getByTestId("voice-face");
  expect(face).not.toHaveAttribute("data-turn");
  rerender(<VoiceFace agent={agent} view="user" />);
  expect(face).toHaveAttribute("data-turn", "caller");
  rerender(<VoiceFace agent={agent} view="agent" />);
  expect(face).toHaveAttribute("data-turn", "agent");
});
