import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ImageLightbox, ZoomableImage } from "./image-lightbox";
import { AttachmentLightbox } from "@/components/chat/attachment-lightbox";
import { useFilePreviewStore } from "@/stores";
import { wrapper } from "@/test-utils/rooms";

const PICTURES = [
  { src: "/a.png", name: "a.png" },
  { src: "/b.png", name: "b.png" },
];

afterEach(() => useFilePreviewStore.setState({ available: [], picture: null }));

describe("a picture over the whole window", () => {
  it("grows where it was clicked and goes back, by click or button", async () => {
    render(<ImageLightbox images={PICTURES} index={0} onClose={vi.fn()} />, { wrapper });
    const picture = screen.getByRole("img", { name: "a.png" });
    Object.defineProperty(picture, "naturalWidth", { value: 1600 });
    fireEvent.click(picture, { clientX: 5, clientY: 5 });
    expect(picture).toHaveStyle({ width: "1600px" });
    await userEvent.click(screen.getByRole("button", { name: "Zoom out" }));
    expect(picture).not.toHaveStyle({ width: "1600px" });
    await userEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(picture).toHaveStyle({ width: "1600px" });
  });

  it("moves between pictures and stops at either end", async () => {
    const onIndex = vi.fn();
    render(<ImageLightbox images={PICTURES} index={0} onIndex={onIndex} onClose={vi.fn()} />, {
      wrapper,
    });
    expect(screen.getByRole("button", { name: "Previous file" })).toBeDisabled();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "ArrowLeft" });
    expect(onIndex).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "ArrowRight" });
    await userEvent.click(screen.getByRole("button", { name: "Next file" }));
    expect(onIndex.mock.calls).toEqual([[1], [1]]);
  });

  it("draws nothing for a picture that is no longer there", () => {
    render(<ImageLightbox images={PICTURES} index={2} onClose={vi.fn()} />, { wrapper });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes on Escape and on the dark around it", async () => {
    const onClose = vi.fn();
    render(<ImageLightbox images={PICTURES} index={1} onClose={onClose} />, { wrapper });
    await userEvent.click(screen.getByRole("img", { name: "b.png" }).parentElement!);
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("opens from a picture on a page", async () => {
    render(
      <ZoomableImage src="/a.png" name="a.png">
        <span>small</span>
      </ZoomableImage>,
      { wrapper },
    );
    await userEvent.click(screen.getByRole("button", { name: "Open a.png full screen" }));
    expect(screen.getByRole("dialog", { name: "a.png" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

it("a chat's picture opens among the chat's other pictures, not its documents", async () => {
  const file = (id: string, mime_type: string) => ({
    id,
    filename: id,
    mime_type,
    file_type: "image",
  });
  const second = file("two.png", "image/png");
  useFilePreviewStore.setState({
    available: [file("one.png", "image/png"), file("plan.pdf", "application/pdf"), second],
  });
  render(<AttachmentLightbox />, { wrapper });
  expect(screen.queryByRole("dialog")).toBeNull();
  useFilePreviewStore.getState().showPicture(second);
  expect(await screen.findByRole("dialog", { name: "two.png" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Previous file" }));
  expect(screen.getByRole("dialog", { name: "one.png" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).toBeNull();

  useFilePreviewStore.getState().showPicture(file("elsewhere.png", "image/png"));
  expect(await screen.findByRole("dialog", { name: "elsewhere.png" })).toBeVisible();
});
