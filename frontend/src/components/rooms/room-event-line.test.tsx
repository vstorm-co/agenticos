import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { expect, it } from "vitest";

import messages from "../../../messages/en.json";
import { eventRun, RoomEventLine } from "./room-event-line";
import { conversationMessageToChatMessage } from "@/lib/conversation-to-chat";
import type { ChatMessage } from "@/types";

function said(event: string, name?: string): ChatMessage {
  return conversationMessageToChatMessage({
    id: `${event}-${name}`,
    conversation_id: "r-1",
    role: "system",
    content: "",
    created_at: "2026-12-22T10:00:00Z",
    parts: [{ type: "room_event", status: event }],
    sender: name ? { user_id: name, name, has_avatar: false, avatar_color: null } : null,
  });
}

function line(events: ChatMessage[]) {
  return render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <RoomEventLine messages={events} />
    </NextIntlClientProvider>,
  ).container;
}

it("names whoever joined and whoever left", () => {
  line([said("joined", "Ada")]);
  expect(screen.getByText("Ada joined")).toBeVisible();
  line([said("left")]);
  expect(screen.getByText("A former member left")).toBeVisible();
});

it("says a few by name and counts the rest", () => {
  const names = ["Ada", "Grace", "Linus", "Margaret", "Alan"];
  line(names.map((name) => said("joined", name)));
  expect(screen.getByText("Ada, Grace, Linus, and 2 more joined")).toBeVisible();
  line(names.slice(0, 2).map((name) => said("joined", name)));
  expect(screen.getByText("Ada and Grace joined")).toBeVisible();
});

it("draws nothing for a message somebody wrote, or an event it does not know", () => {
  expect(line([])).toBeEmptyDOMElement();
  expect(said("renamed", "Ada").roomEvent).toBeUndefined();
});

it("takes a run of the same events once", () => {
  const events = [said("joined", "Ada"), said("joined", "Grace"), said("left", "Ada")];
  expect(eventRun(events, 0)).toEqual(events.slice(0, 2));
  expect(eventRun(events, 1)).toBeNull();
  expect(eventRun(events, 2)).toEqual(events.slice(2));
});
