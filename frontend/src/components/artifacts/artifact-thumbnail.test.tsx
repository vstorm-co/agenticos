import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ArtifactThumbnail } from "./artifact-thumbnail";

const thumbnail = vi.fn();
const frame = vi.fn();
vi.mock("@/hooks/use-artifacts", () => ({
  useThumbnailFrame: (...args: unknown[]) => frame(...args),
  useArtifactThumbnail: (...args: unknown[]) => thumbnail(...args),
}));
let intersect: IntersectionObserverCallback;
class Visibility {
  constructor(callback: IntersectionObserverCallback) {
    intersect = callback;
  }
  observe() {}
  disconnect() {}
}
beforeEach(() => {
  thumbnail.mockReset();
  frame.mockReset();
  vi.stubGlobal("IntersectionObserver", Visibility);
});
afterEach(() => vi.unstubAllGlobals());
function show() {
  act(() =>
    intersect([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver),
  );
}
describe("static App thumbnails", () => {
  it("loads only near the viewport and never executes an App in an iframe", () => {
    thumbnail.mockReturnValue({ isPending: true });
    const { container } = render(
      <ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />,
    );
    expect(thumbnail).toHaveBeenLastCalledWith("a", "v1", false);
    expect(container.querySelector("iframe")).toBeNull();
    show();
    expect(thumbnail).toHaveBeenLastCalledWith("a", "v1", true);
    expect(container.querySelector("[data-preview-skeleton]")).not.toBeNull();
  });
  it("shows a cached version immediately on returning to the listing", async () => {
    thumbnail.mockReturnValue({
      data: { state: "ready", image: "data:image/jpeg;base64,aGVsbG8=" },
    });
    const first = render(<ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />);
    expect(screen.getByTitle("Report")).toHaveAttribute("src", "data:image/jpeg;base64,aGVsbG8=");
    first.unmount();
    const { container } = render(
      <ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />,
    );
    fireEvent.load(screen.getByTitle("Report"));
    expect(screen.getByTitle("Report")).toBeVisible();
    await waitFor(() => expect(container.querySelector("[data-preview-skeleton]")).toBeNull());
    expect(container.querySelector("iframe")).toBeNull();
  });
  it("keeps the placeholder until the image loads and settles on a broken image", () => {
    thumbnail.mockReturnValue({ data: { state: "ready", image: "data:image/jpeg;base64,aA==" } });
    const { container } = render(<ArtifactThumbnail artifactId="a" title="Report" />);
    expect(container.querySelector("[data-preview-skeleton]")).not.toBeNull();
    fireEvent.error(screen.getByTitle("Report"));
    expect(container.querySelector("[data-preview-skeleton]")).toBeNull();
    expect(container.querySelector("[data-unavailable=true]")).not.toBeNull();
  });
  it("selects a new cache entry when the publication version changes", () => {
    thumbnail.mockReturnValue({ data: { state: "ready", image: "data:image/jpeg;base64,aA==" } });
    const { rerender } = render(<ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />);
    show();
    thumbnail.mockReturnValue({ isPending: true });
    rerender(<ArtifactThumbnail artifactId="a" title="Report" versionId="v2" />);
    expect(thumbnail).toHaveBeenLastCalledWith("a", "v2", true);
    expect(screen.queryByTitle("Report")).toBeNull();
  });
  it.each([{ isError: true }, { data: { state: "unavailable", image: null } }])(
    "does not pulse forever when a preview is unavailable",
    (result) => {
      thumbnail.mockReturnValue(result);
      const { container } = render(<ArtifactThumbnail artifactId="a" title="Report" />);
      show();
      expect(container.querySelector("[data-unavailable=true]")).not.toBeNull();
      expect(container.querySelector("[data-preview-skeleton]")).toBeNull();
    },
  );
  it("keeps a painted draft until its thumbnail or fallback frame loads", async () => {
    const settled = vi.fn();
    thumbnail.mockReturnValue({
      data: { state: "unavailable", retryable: false, version_id: "v1", image: null },
    });
    frame.mockReturnValue({ data: { url: "https://content.test/report" } });
    const { container, unmount } = render(
      <ArtifactThumbnail artifactId="a" title="Report" versionId="v1" onPreviewSettled={settled} />,
    );
    show();
    expect(container.querySelector("[data-preview-skeleton]")).toBeNull();
    expect(settled).not.toHaveBeenCalled();
    const preview = screen.getByTitle("Report");
    expect(preview).toHaveAttribute("scrolling", "no");
    fireEvent.load(preview);
    expect(settled).toHaveBeenCalledOnce();
    unmount();
    thumbnail.mockReturnValue({ data: { state: "ready", image: "data:image/jpeg;base64,aA==" } });
    render(
      <ArtifactThumbnail artifactId="a" title="Report" versionId="v2" onPreviewSettled={settled} />,
    );
    show();
    expect(settled).toHaveBeenCalledOnce();
    fireEvent.load(screen.getByTitle("Report"));
    await waitFor(() => expect(settled).toHaveBeenCalledTimes(2));
  });

  it("uses a data-free scriptless view when no screenshot renderer is configured", () => {
    thumbnail.mockReturnValue({
      data: { version_id: "v1", state: "unavailable", image: null, retryable: false },
    });
    frame.mockReturnValue({ data: undefined });
    const card = <ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />;
    const { container, rerender } = render(card);
    expect(frame).not.toHaveBeenCalled();
    show();
    expect(frame).toHaveBeenCalledWith("a", "v1");
    expect(container.querySelector("[data-preview-skeleton]")).toBeInTheDocument();
    frame.mockReturnValue({ data: { url: "https://content.test/report" } });
    rerender(<ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />);
    const preview = screen.getByTitle("Report");
    expect(preview).toHaveAttribute("src", "https://content.test/report");
    expect(preview).toHaveAttribute("sandbox", "");
    expect(preview.closest("[inert]")).toBeInTheDocument();
    fireEvent.load(preview);
    expect(container.querySelector("[data-preview-skeleton]")).toBeNull();
    frame.mockReturnValue({ isError: true });
    rerender(<ArtifactThumbnail artifactId="a" title="Report" versionId="v1" />);
    expect(container.querySelector("iframe")).toBeNull();
    expect(container.querySelector("[data-preview-skeleton]")).toBeNull();
  });
  it("shows a native deck's cover without loading the player or executing its scripts", async () => {
    const first_slide = {
      id: "page",
      background: "#331155",
      items: [
        {
          id: "title",
          kind: "text",
          x: 40,
          y: 20,
          w: 700,
          h: 100,
          text: "First slide",
          size: 48,
          bold: true,
          color: "#ffffff",
        },
      ],
    };
    const data = {
      version_id: "deck",
      state: "unavailable",
      retryable: false,
      image: null,
      first_slide,
    };
    thumbnail.mockReturnValue({ data });
    const settled = vi.fn();
    const { container, rerender } = render(
      <ArtifactThumbnail artifactId="a" title="Deck" versionId="deck" onPreviewSettled={settled} />,
    );
    expect(screen.queryByText("First slide")).toBeNull();
    show();
    expect(await screen.findByText("First slide")).toBeInTheDocument();
    expect(settled).toHaveBeenCalledOnce();
    expect(container.querySelector("[data-preview-skeleton],iframe")).toBeNull();
    expect(frame).not.toHaveBeenCalled();
    thumbnail.mockReturnValue({ data, isError: true });
    rerender(<ArtifactThumbnail artifactId="a" title="Deck" versionId="deck" />);
    expect(screen.queryByText("First slide")).toBeNull();
  });
  it("rejects untrusted slide styles and uses the sandbox", () => {
    const first_slide = { id: "page", background: "url(https://example.test/)", items: [] };
    thumbnail.mockReturnValue({
      data: {
        version_id: "deck",
        state: "unavailable",
        retryable: false,
        image: null,
        first_slide,
      },
    });
    frame.mockReturnValue({ data: { url: "https://content.test/report" } });
    const { container } = render(<ArtifactThumbnail artifactId="a" title="Deck" />);
    show();
    expect(container.querySelector("iframe")).toHaveAttribute("sandbox", "");
  });
  it("does not fetch an old version or open a frame after denied access", () => {
    const data = { version_id: "old", state: "unavailable", image: null, retryable: false };
    thumbnail.mockReturnValue({ data });
    const { rerender } = render(<ArtifactThumbnail artifactId="a" title="Report" versionId="v2" />);
    show();
    thumbnail.mockReturnValue({ data, isError: true });
    rerender(<ArtifactThumbnail artifactId="a" title="Report" versionId="old" />);
    expect(frame).not.toHaveBeenCalled();
  });
  it("defers work where visibility observation is unavailable", () => {
    vi.stubGlobal("IntersectionObserver", undefined);
    thumbnail.mockReturnValue({});
    render(<ArtifactThumbnail artifactId="a" title="Report" />);
    expect(thumbnail).toHaveBeenLastCalledWith("a", null, false);
  });
});
