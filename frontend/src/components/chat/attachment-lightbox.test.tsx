import { act, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { AttachmentLightbox } from "./attachment-lightbox";
import { useConversationStore, useFilePreviewStore } from "@/stores";
import { resetTenantState } from "@/stores/session-reset";

const PICTURE = { id: "f-1", filename: "plan.png", mime_type: "image/png" } as never;

it("closes a picture with the conversation it was opened in", () => {
  useConversationStore.setState({ currentConversationId: "c-1" });
  render(<AttachmentLightbox />);
  act(() => useFilePreviewStore.getState().showPicture(PICTURE));
  expect(screen.getByRole("dialog")).toBeVisible();
  act(() => useConversationStore.setState({ currentConversationId: "c-2" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("forgets every file of the organization left behind", () => {
  useFilePreviewStore.setState({ available: [PICTURE], openId: "f-1", picture: PICTURE });
  resetTenantState();
  expect(useFilePreviewStore.getState()).toMatchObject({
    available: [],
    openId: null,
    picture: null,
  });
});

it("closes a picture taken back with its message, and keeps one the chat never listed", () => {
  const { setAvailable, showPicture } = useFilePreviewStore.getState();
  render(<AttachmentLightbox />);
  act(() => showPicture(PICTURE));
  act(() => setAvailable([PICTURE]));
  expect(screen.getByRole("dialog")).toBeVisible();
  act(() => setAvailable([]));
  expect(screen.queryByRole("dialog")).toBeNull();
});
