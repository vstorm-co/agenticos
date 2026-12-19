import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ChatRoomBar } from "./chat-room-bar";
import type { ChatPerson } from "@/types";

function person(id: string, name: string): ChatPerson {
  return { user_id: id, name, has_avatar: false, avatar_color: null };
}

const ME = person("me", "Kacper");

describe("ChatRoomBar", () => {
  it("draws nothing for a chat the reader has to themselves", () => {
    const { container } = render(<ChatRoomBar present={[ME]} meId="me" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("names the one other person here and asks nothing of them", () => {
    render(<ChatRoomBar present={[ME, person("a", "Anna")]} meId="me" />);
    expect(screen.getByText("Anna is here too")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("counts a crowd past its faces", () => {
    const crowd = ["Anna", "Ola", "Piotr", "Ewa", "Jan"].map((name) => person(name, name));
    render(<ChatRoomBar present={[ME, ...crowd]} meId="me" />);

    expect(screen.getByText("5 people are here with you")).toBeInTheDocument();
    expect(screen.getByText("+1")).toBeInTheDocument();
  });
});
