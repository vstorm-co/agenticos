import { act, fireEvent, render, screen } from "@testing-library/react";
import { Activity, createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AnswerReader, supportsReader, type Reader } from "./answer-reader";
import { SpeechPlayer } from "./tool-results/speech-player";

class LocalUtterance {
  constructor(readonly text: string) {}
  onend?: () => void;
  onerror?: () => void;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function player(local: boolean) {
  let paused = false;
  const ctl = {
    speak: vi.fn(),
    get paused() {
      return paused;
    },
    pause: vi.fn(() => {
      paused = true;
    }),
    resume: vi.fn(() => {
      paused = false;
    }),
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
  it("resets a paused engine on stop, replacement and leaving the chat", () => {
    const { ctl, start, unmount } = player(true);
    const pause = () => fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    start("Initial");
    pause();
    start("Replacement");
    expect(ctl.paused).toBe(false);
    pause();
    fireEvent.click(screen.getByRole("button", { name: "Stop reading" }));
    expect(ctl.paused).toBe(false);
    start("Final");
    pause();
    unmount();
    expect(ctl.paused).toBe(false);
    expect(ctl.resume).toHaveBeenCalledTimes(3);
  });
  it("ends or reports a device error only for the current utterance", () => {
    const { ctl, start } = player(true);
    expect(supportsReader()).toBe(true);
    start("   ");
    expect(ctl.speak).not.toHaveBeenCalled();
    start("First");
    const first = ctl.speak.mock.calls[0]?.[0];
    start("Second");
    act(() => first.onerror());
    expect(screen.getByText("Second")).toBeVisible();
    act(() => ctl.speak.mock.calls[1]?.[0].onend());
    expect(screen.queryByText("Second")).toBeNull();
    start("Third");
    act(() => ctl.speak.mock.calls[2]?.[0].onerror());
    expect(screen.getByRole("alert")).toBeVisible();
  });
  it("uses the default installed voice when no local voice matches the language", () => {
    const { ctl, start, unmount } = player(true);
    const voice = { localService: true, lang: "it-IT", default: true };
    vi.spyOn(ctl, "getVoices").mockReturnValue([voice]);
    start("Ciao");
    expect(ctl.speak).toHaveBeenCalledWith(expect.objectContaining({ voice }));
    unmount();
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
    // Its own player stands while the length is on the way; the browser's never flashes by.
    expect(audio.controls).toBe(false);
    expect(container.firstElementChild).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("slider")).toBeDisabled();
    // A clip that turns out to have no length is the browser's to play.
    fireEvent.durationChange(audio);
    expect(audio.controls).toBe(true);
    expect(screen.queryByRole("slider")).toBeNull();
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
  it("ignores delayed playback commands after the transcript is hidden", () => {
    const transcript = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <SpeechPlayer text="Audio" url="/clip.mp3" />
      </Activity>
    );
    const view = render(transcript("visible"));
    const audio = view.container.querySelector("audio")!;
    const play = vi.spyOn(audio, "play").mockResolvedValue();
    Object.defineProperty(audio, "duration", { value: 10 });
    fireEvent.durationChange(audio);
    const control = screen.getByRole("button", { name: "Play" });
    const slider = screen.getByRole("slider");
    view.rerender(transcript("hidden"));
    expect(control).not.toBeVisible();
    fireEvent.click(control);
    fireEvent.change(slider, { target: { value: "7" } });
    expect(play).not.toHaveBeenCalled();
    expect(audio.currentTime).toBe(0);
    view.rerender(transcript("visible"));
    expect(screen.getByRole("slider")).toHaveValue("0");
  });
  it("follows playback events and keeps the last word highlighted at the end", () => {
    const { container } = render(<SpeechPlayer text="One two three" url="/clip.mp3" />);
    const audio = container.querySelector("audio")!;
    Object.defineProperty(audio, "duration", { value: 9 });
    const play = vi.spyOn(audio, "play").mockResolvedValue();
    const pause = vi.spyOn(audio, "pause").mockImplementation(() => {});
    fireEvent.durationChange(audio);
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(play).toHaveBeenCalledOnce();
    vi.spyOn(audio, "paused", "get").mockReturnValue(false);
    fireEvent.play(audio);
    audio.currentTime = 9;
    fireEvent.timeUpdate(audio);
    expect(screen.getByRole("slider", { name: "Playback position" })).toHaveAttribute(
      "aria-valuetext",
      "0:09",
    );
    expect(screen.getByText("three")).toHaveClass("text-foreground");
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(pause).toHaveBeenCalledOnce();
    fireEvent.pause(audio);
    expect(screen.getByRole("button", { name: "Play" })).toBeVisible();
  });
  it.each([
    [new DOMException("Interrupted", "AbortError"), false],
    [new DOMException("Denied", "NotAllowedError"), true],
    [new Error("Unavailable"), true],
  ] as const)(
    "returns to native controls only after a playback failure (%s)",
    async (error, native) => {
      const { container } = render(<SpeechPlayer text="Audio" url="/clip.mp3" />);
      const audio = container.querySelector("audio")!;
      Object.defineProperty(audio, "duration", { value: 3 });
      fireEvent.durationChange(audio);
      vi.spyOn(audio, "play").mockRejectedValue(error);
      await act(async () => {
        fireEvent.click(screen.getByRole("button", { name: "Play" }));
      });
      expect(audio.controls).toBe(native);
      expect(screen.queryByRole("slider") === null).toBe(native);
    },
  );
});
