import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { FramedImage, FramedVideo } from "./media-frame";

const frame = (container: HTMLElement) =>
  container.querySelector<HTMLElement>("[data-media-frame]")!;
const skeleton = (container: HTMLElement) => container.querySelector("[data-preview-skeleton]");

function measured(element: HTMLElement, sizes: Record<string, number>) {
  for (const [key, value] of Object.entries(sizes))
    Object.defineProperty(element, key, { value, configurable: true });
  return element;
}

it("holds a picture's place before there is one, then takes its shape", () => {
  const { container, rerender } = render(<FramedImage src={undefined} alt="a lamp" />);
  expect(frame(container)).toHaveAttribute("aria-busy", "true");
  expect(skeleton(container)).toBeInTheDocument();
  expect(screen.queryByRole("img")).toBeNull();

  rerender(<FramedImage src="/lamp.png" alt="a lamp" />);
  const image = screen.getByRole("img", { name: "a lamp" });
  expect(image).toHaveClass("opacity-0");
  fireEvent.load(measured(image, { naturalWidth: 800, naturalHeight: 400 }));
  expect(frame(container)).toHaveAttribute("aria-busy", "false");
  expect(frame(container).style.aspectRatio).toContain("2");
  expect(image).toHaveAttribute("data-image-settles");
});

it("says a picture could not be shown instead of shimmering for good", () => {
  const { container } = render(<FramedImage src="/gone.png" alt="gone" />);
  fireEvent.error(screen.getByRole("img", { name: "gone" }));
  expect(screen.getByText("This file could not be shown")).toBeVisible();
  expect(skeleton(container)).toBeNull();
  expect(frame(container)).toHaveAttribute("aria-busy", "false");
});

it("keeps the shape of a grid cell whatever the picture measures", () => {
  const { container } = render(<FramedImage src="/wide.png" alt="wide" tile />);
  fireEvent.load(
    measured(screen.getByRole("img", { name: "wide" }), { naturalWidth: 900, naturalHeight: 300 }),
  );
  expect(frame(container).style.width).toBe("100%");
  expect(frame(container).style.aspectRatio).toContain("1");
});

it("shows a picture from the clip under one button, and the controls once it plays", async () => {
  const draw = (src?: string) => <FramedVideo src={src} playLabel="Play" playIcon={null} />;
  const { container, rerender } = render(draw());
  expect(container.querySelector("video")).toBeNull();
  expect(skeleton(container)).toBeInTheDocument();

  rerender(draw("/clip.mp4"));
  const clip = container.querySelector("video")!;
  expect(screen.queryByRole("button")).toBeNull();
  fireEvent.loadedMetadata(measured(clip, { videoWidth: 0, videoHeight: 0, duration: 20 }));
  expect(frame(container)).toHaveAttribute("aria-busy", "false");
  // Past the black a clip often opens on, and back to the start to play.
  expect(clip.currentTime).toBe(1);

  const play = vi.spyOn(clip, "play").mockRejectedValue(new Error("refused"));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
  });
  expect(play).toHaveBeenCalledOnce();
  expect(clip.currentTime).toBe(0);
  expect(clip).toHaveAttribute("controls");
  expect(screen.queryByRole("button", { name: "Play" })).toBeNull();
});

it("gives the browser its controls when the clip starts some other way", () => {
  const { container } = render(<FramedVideo src="/clip.mp4" playLabel="Play" playIcon={null} />);
  const clip = container.querySelector("video")!;
  fireEvent.play(clip);
  expect(clip).toHaveAttribute("controls");
  fireEvent.error(clip);
  expect(container.querySelector("video")).toBeNull();
  expect(screen.getByText("This file could not be shown")).toBeVisible();
});
