import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { RoomPostField } from "./room-post-field";
import { room } from "@/test-utils/rooms";
import type { Room } from "@/types/room";

let rooms: Room[] = [];
vi.mock("@/hooks/use-rooms", () => ({ useRooms: () => ({ rooms }) }));

it("offers the rooms a routine's maker is in, and none of them", async () => {
  rooms = [room(), room({ id: "r-old", name: "Old", is_archived: true })];
  const onChange = vi.fn();
  render(<RoomPostField value="" onChange={onChange} isCreator />);
  expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
    "No room",
    "Launch",
  ]);
  await userEvent.selectOptions(screen.getByRole("combobox"), "Launch");
  expect(onChange).toHaveBeenCalledWith("r-launch");
});

it("is not there for anybody else, or with no room to post in", () => {
  const { rerender, container } = render(
    <RoomPostField value="" onChange={vi.fn()} isCreator={false} />,
  );
  expect(container).toBeEmptyDOMElement();
  rooms = [];
  rerender(<RoomPostField value="" onChange={vi.fn()} isCreator />);
  expect(container).toBeEmptyDOMElement();
});
