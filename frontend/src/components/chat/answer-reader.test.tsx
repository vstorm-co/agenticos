import { act, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AnswerReader, type Reader } from "./answer-reader";
import { SpeechPlayer } from "./tool-results/speech-player";

class LocalUtterance {
  constructor(readonly text: string) {}
  onend?: () => void;
  onerror?: () => void;
}

afterEach(() => vi.unstubAllGlobals());

function player(local: boolean) {
  const ctl = {
    speak: vi.fn(),
    pause: vi.fn(),
    resume: vi.fn(),
    cancel: vi.fn(),
    getVoices: () => [
      { localService: false, lang: "en", default: true },
      ...(local ? [{ localService: true, lang: "en-US" }] : []),
    ],
  };
  vi.stubGlobal("speechSynthesis", ctl);
  vi.stubGlobal("SpeechSynthesisUtterance", LocalUtterance);
  const ref = createRef<Reader>();
  const result = render(<AnswerReader ref={ref} />);
  const start = (text: string) => act(() => ref.current?.read(text));
  return { ctl, start, ...result };
}
describe("in-chat playback", () => {
  it("selects only a device voice, handles stale end callbacks and cancels when leaving", () => {
    const { ctl, start, unmount } = player(true);
    start("**Today**\n\n~~~ui\n{}\n~~~");
    expect(ctl.speak).toHaveBeenCalledWith(
      expect.objectContaining({
        voice: expect.objectContaining({ localService: true }),
        text: "Today",
      }),
    );
    const previous = ctl.speak.mock.calls[0]?.[0];
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(ctl.pause).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(ctl.resume).toHaveBeenCalledOnce();
    start("Next");
    act(() => previous.onend());
    expect(screen.getByText("Next")).toBeVisible();
    expect(ctl.cancel).toHaveBeenCalledOnce();
    unmount();
    expect(ctl.cancel).toHaveBeenCalledTimes(2);
  });
  it("does not fall back to a hosted voice", () => {
    const { ctl, start } = player(false);
    start("Private");
    expect(ctl.speak).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Stop reading" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });
  it("keeps the original audio element when metadata arrives and seeking updates the transcript", () => {
    const { container } = render(
      <SpeechPlayer
        text="One two three four five six seven eight nine ten eleven twelve"
        url="/clip.mp3"
      />,
    );
    const audio = container.querySelector("audio")!;
    expect(audio.controls).toBe(true);
    Object.defineProperty(audio, "duration", { value: 12 });
    fireEvent.durationChange(audio);
    expect(audio.controls).toBe(false);
    fireEvent.change(screen.getByRole("slider"), { target: { value: "11.9" } });
    expect(audio.currentTime).toBeCloseTo(11.9);
    expect(screen.getByText("twelve")).toHaveClass("text-foreground");
    fireEvent.error(audio);
    expect(audio.controls).toBe(true);
    expect(screen.queryByRole("slider")).toBeNull();
  });
});
